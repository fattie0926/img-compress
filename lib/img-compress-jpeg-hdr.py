"""Retain a JPEG's original HDR auxiliary images and application metadata.

Recompress the base and scaled gain map, preserve APP metadata (including Apple
HDR curves and ICC profiles), then rebuild and validate MPF offsets.
"""
import pathlib
import struct
import sys
import subprocess
import tempfile


def segments(data):
    if data[:2] != b'\xff\xd8':
        raise ValueError('Not a JPEG')
    pos = 2
    while pos < len(data):
        start = pos
        if data[pos] != 255:
            raise ValueError('Invalid JPEG marker')
        while data[pos] == 255:
            pos += 1
        marker = data[pos]
        pos += 1
        if marker == 0xD9:
            return
        size = int.from_bytes(data[pos:pos + 2], 'big')
        if size < 2 or pos + size > len(data):
            raise ValueError('Invalid JPEG segment length')
        end = pos + size
        yield marker, start, end, pos + 2
        if marker == 0xDA:
            return
        pos = end


def mpf(data, validate=True):
    found = [(s, p) for m, s, e, p in segments(data)
             if m == 0xE2 and data[p:p + 4] == b'MPF\0']
    if len(found) != 1:
        raise ValueError('Expected one MPF directory')
    start, payload = found[0]
    tiff = payload + 4
    order = '<' if data[tiff:tiff + 2] == b'II' else '>'
    def read(fmt, offset):
        return struct.unpack_from(order + fmt, data, offset)[0]
    if read('H', tiff + 2) != 42:
        raise ValueError('Invalid MPF TIFF header')
    directory = tiff + read('I', tiff + 4)
    entries = None
    count = None
    for i in range(read('H', directory)):
        at = directory + 2 + 12 * i
        tag = read('H', at)
        if tag == 0xB001:
            count = read('I', at + 8)
        if tag == 0xB002:
            entries = tiff + read('I', at + 8)
            entry_bytes = read('I', at + 4)
    if entries is None or count is None or entry_bytes != count * 16 or count < 2:
        raise ValueError('Unsupported MPF image directory')
    images = []
    for i in range(count):
        at = entries + i * 16
        length = read('I', at + 4)
        offset = read('I', at + 8)
        absolute = 0 if i == 0 else tiff + offset
        if validate and (absolute + length > len(data) or data[absolute:absolute + 2] != b'\xff\xd8'):
            raise ValueError('Invalid MPF image bounds')
        images.append((absolute, length))
    return tiff, order, entries, images


def update_dimensions(segment, width, height):
    """Change only TIFF/EXIF dimension fields; retain opaque MakerNotes intact."""
    result = bytearray(segment)
    tiff = 10  # marker + size + Exif\0\0
    order = '<' if result[tiff:tiff + 2] == b'II' else '>'
    def read(fmt, at):
        return struct.unpack_from(order + fmt, result, at)[0]
    visited = set()
    def visit(offset):
        if not offset or offset in visited:
            return
        visited.add(offset)
        directory = tiff + offset
        for i in range(read('H', directory)):
            at = directory + 2 + i * 12
            tag, kind = read('H', at), read('H', at + 2)
            count = read('I', at + 4)
            if tag == 0x8769:
                visit(read('I', at + 8))
            if tag in {0x100, 0x101, 0xA002, 0xA003} and count == 1 and kind in {3, 4}:
                value = width if tag in {0x100, 0xA002} else height
                struct.pack_into(order + ('H' if kind == 3 else 'I'), result, at + 8, value)
    visit(read('I', tiff + 4))
    return bytes(result)


def dimensions(data):
    for marker, start, end, payload in segments(data):
        if marker in {0xC0, 0xC1, 0xC2}:
            height, width = struct.unpack_from('>HH', data, payload + 1)
            return width, height
    raise ValueError('Missing JPEG dimensions')


def merge_metadata(original, encoded):
    width, height = dimensions(encoded)
    apps = []
    for marker, start, end, payload in segments(original):
        if 0xE0 <= marker <= 0xEF:
            segment = original[start:end]
            if marker == 0xE1 and original[payload:payload + 6] == b'Exif\0\0':
                segment = update_dimensions(segment, width, height)
            apps.append(segment)
    body = []
    for marker, start, end, payload in segments(encoded):
        if not 0xE0 <= marker <= 0xEF:
            body.append(encoded[start:] if marker == 0xDA else encoded[start:end])
    return b'\xff\xd8' + b''.join(apps) + b''.join(body)


def preserve(source, output, max_size=1600, quality=72):
    original = source.read_bytes()
    has_mpf = any(m == 0xE2 and original[p:p + 4] == b'MPF\0'
                  for m, s, e, p in segments(original))
    old_images = mpf(original)[3] if has_mpf else [(0, len(original))]
    images = []
    with tempfile.TemporaryDirectory(prefix='img-compress-jpeg-') as directory:
        for i, (start, length) in enumerate(old_images):
            image = original[start:start + length]
            if i > 0 and not any(
                    m == 0xE1 and (b'hdrgainmap' in image[p:e].lower()
                                   or b'hdr-gain-map' in image[p:e].lower())
                    for m, s, e, p in segments(image)):
                # Depth/portrait data has geometry-specific metadata. Keep it
                # intact rather than resizing an unrelated auxiliary image.
                images.append(image)
                continue
            limit = max_size if i == 0 else max(1, min(max_size // 2, max(dimensions(images[0])) // 2))
            input_path = pathlib.Path(directory) / f'input-{i}.jpg'
            output_path = pathlib.Path(directory) / f'output-{i}.jpg'
            input_path.write_bytes(image)
            # Decode only this JPEG codestream, without applying its HDR look.
            # No profile conversion, rotation, or metadata stripping is applied
            # to the retained source APP segments.
            subprocess.run(['magick', str(input_path), '-resize', f'{limit}x{limit}>',
                            '-sampling-factor', '4:2:0', '-interlace', 'JPEG',
                            '-quality', str(quality), str(output_path)], check=True)
            images.append(merge_metadata(image, output_path.read_bytes()))
    primary = bytearray(images[0])
    if has_mpf:
        tiff, order, entries, _ = mpf(primary, validate=False)
        struct.pack_into(order + 'II', primary, entries + 4, len(primary), 0)
        position = len(primary)
        for i, image in enumerate(images[1:], 1):
            struct.pack_into(order + 'II', primary, entries + i * 16 + 4,
                             len(image), position - tiff)
            position += len(image)
    result = bytes(primary) + b''.join(images[1:])
    if has_mpf:
        _, _, _, bounds = mpf(result)
        for (start, length), image in zip(bounds[1:], images[1:]):
            if result[start:start + length] != image:
                raise ValueError('MPF offset validation failed')
    # Retain the current source if another pass would increase its file size.
    output.write_bytes(result if len(result) < len(original) else original)


if __name__ == '__main__':
    preserve(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]),
             int(sys.argv[3]), int(sys.argv[4]))

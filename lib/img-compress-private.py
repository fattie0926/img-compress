"""Remove descriptive metadata; retain only color, orientation and HDR data."""
import importlib.util
import pathlib
import re
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET

spec = importlib.util.spec_from_file_location('jpeg', pathlib.Path(__file__).with_name('img-compress-jpeg-hdr.py'))
jpeg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jpeg)
XMP = b'http://ns.adobe.com/xap/1.0/\0'
HDR_NAMESPACES = {
    'http://ns.adobe.com/hdr-gain-map/1.0/',
    'http://ns.apple.com/HDRGainMap/1.0/',
    'http://ns.adobe.com/hdr-tone-map/1.0/',
}
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
APDI = 'http://ns.apple.com/pixeldatainfo/1.0/'


def segment(marker, payload):
    return bytes([255, marker]) + struct.pack('>H', len(payload) + 2) + payload


def hdr_xmp(payload):
    root = ET.fromstring(payload[len(XMP):].rstrip(b'\0'))
    result = ET.Element('{adobe:ns:meta/}xmpmeta')
    rdf = ET.SubElement(result, '{' + RDF + '}RDF')
    desc = ET.SubElement(rdf, '{' + RDF + '}Description')
    # A strict numeric allowlist excludes dates, names, IDs, comments and tools.
    for element in root.iter():
        for key, value in list(element.attrib.items()) + [(element.tag, element.text or '')]:
            namespace = key[1:].split('}')[0] if key.startswith('{') else ''
            if namespace in HDR_NAMESPACES and re.fullmatch(r'[\s+\-0-9.eE]+|True|False|true|false', value):
                ET.SubElement(desc, key).text = value
            elif namespace == APDI:
                local = key.split('}')[-1]
                if (local in {'NativeFormat', 'StoredFormat', 'IntMinValue', 'IntMaxValue'}
                        and re.fullmatch(r'[0-9]+', value)) or (
                        local == 'AuxiliaryImageType' and value in {
                            'urn:com:apple:photo:2020:aux:hdrgainmap',
                            'urn:iso:std:iso:ts:21496:-1'}):
                    ET.SubElement(desc, key).text = value
    if not len(desc):
        return None
    return XMP + ET.tostring(result, encoding='utf-8')


def minimal_orientation(payload):
    tiff = payload[6:]
    order = '<' if tiff[:2] == b'II' else '>'
    directory = struct.unpack_from(order + 'I', tiff, 4)[0]
    for i in range(struct.unpack_from(order + 'H', tiff, directory)[0]):
        at = directory + 2 + i * 12
        tag, kind, count = struct.unpack_from(order + 'HHI', tiff, at)
        if tag == 0x112 and kind == 3 and count == 1:
            orientation = struct.unpack_from(order + 'H', tiff, at + 8)[0]
            if orientation in range(2, 9):
                return b'Exif\0\0MM\0*\0\0\0\x08' + struct.pack('>HHHIH', 1, 0x112, 3, 1, orientation) + b'\0' * 6
    return None


def codestream_segments(data):
    """Include metadata between progressive scans, and discard trailing data."""
    position = 2
    while position < len(data):
        start = position
        if data[position] != 255:
            raise ValueError('Invalid JPEG marker')
        while data[position] == 255:
            position += 1
        marker = data[position]
        position += 1
        if marker == 0xD9:
            yield marker, start, position, position
            return
        length = int.from_bytes(data[position:position + 2], 'big')
        end = position + length
        if length < 2 or end > len(data):
            raise ValueError('Invalid JPEG segment length')
        yield marker, start, end, position + 2
        position = end
        if marker == 0xDA:
            scan_start = position
            while True:
                at = data.find(b'\xff', position)
                if at < 0 or at + 1 >= len(data):
                    raise ValueError('Truncated JPEG scan')
                following = at + 1
                while data[following] == 255:
                    following += 1
                if data[following] == 0 or 0xD0 <= data[following] <= 0xD7:
                    position = following + 1
                    continue
                yield None, scan_start, at, scan_start
                position = at
                break
    raise ValueError('Missing JPEG end marker')


def clean_image(data):
    pieces = [b'\xff\xd8']
    for marker, start, end, payload_at in codestream_segments(data):
        if marker is None:
            pieces.append(data[start:end])
            continue
        payload = data[payload_at:end]
        if marker == 0xE1:
            cleaned = None
            if payload.startswith(b'Exif\0\0'):
                cleaned = minimal_orientation(payload)
            elif payload.startswith(XMP):
                cleaned = hdr_xmp(payload)
            if cleaned:
                pieces.append(segment(marker, cleaned))
        elif marker == 0xE0 and payload.startswith(b'JFIF\0'):
            # Exclude embedded thumbnails. AMPF is Apple's format marker.
            basic = payload[:12] + b'\0\0'
            if payload.endswith(b'AMPF'):
                basic += b'AMPF'
            pieces.append(segment(marker, basic))
        elif marker == 0xE2 and payload.startswith((b'ICC_PROFILE\0', b'MPF\0', b'urn:iso:std:iso:ts:21496')):
            pieces.append(data[start:end])
        elif marker == 0xEA and payload.startswith(b'AROT'):
            pieces.append(data[start:end])
        elif 0xE0 <= marker <= 0xEF or marker == 0xFE:
            continue
        else:
            pieces.append(data[start:end])
    return b''.join(pieces)


def clean_jpeg(data):
    has_mpf = any(m == 0xE2 and data[p:p + 4] == b'MPF\0' for m, s, e, p in jpeg.segments(data))
    bounds = jpeg.mpf(data)[3] if has_mpf else [(0, len(data))]
    images = [clean_image(data[start:start + length]) for start, length in bounds]
    primary = bytearray(images[0])
    if has_mpf:
        tiff, order, entries, _ = jpeg.mpf(primary, validate=False)
        position = 0
        for i, image in enumerate(images):
            struct.pack_into(order + 'II', primary, entries + i * 16 + 4,
                             len(image), 0 if i == 0 else position - tiff)
            position += len(image)
    result = bytes(primary) + b''.join(images[1:])
    if has_mpf:
        jpeg.mpf(result)
    return result


def clean(path):
    data = path.read_bytes()
    if data.startswith(b'\xff\xd8'):
        result = clean_jpeg(data)
        path.write_bytes(result)
    else:
        # HEIF/PNG: remove descriptive containers without touching image pixels
        # or color profiles. ImageIO validates the HDR gain map afterwards.
        subprocess.run(['exiftool', '-overwrite_original', '-EXIF:all=',
                        '-XMP:all=', '-IPTC:all=', '-PNG:all=', '-Comment=',
                        '-Photoshop:all=', '-tagsfromfile', '@', '-ICC_Profile', '-Orientation',
                        str(path)], check=True, stdout=subprocess.DEVNULL)


if __name__ == '__main__':
    for argument in sys.argv[1:]:
        clean(pathlib.Path(argument))

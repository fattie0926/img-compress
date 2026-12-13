"""Regression checks for metadata privacy without changing image pixels."""
import importlib.util
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('privacy', ROOT / 'lib/img-compress-private.py')
privacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(privacy)


@unittest.skipUnless(shutil.which('magick') and shutil.which('exiftool'), 'needs magick/exiftool')
class MetadataPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.photo = pathlib.Path(self.directory.name) / 'photo.jpg'
        self.run_tool('magick', '-size', '80x60', 'gradient:', str(self.photo))
        self.run_tool('exiftool', '-overwrite_original', '-Make=PrivateCamera',
                      '-Model=PrivateModel', '-Artist=PrivateAuthor',
                      '-DateTimeOriginal=2025:01:02 03:04:05', '-GPSLatitude=25',
                      '-GPSLongitude=121', '-Comment=PrivateComment', str(self.photo))

    def run_tool(self, *args):
        return subprocess.check_output(args, stderr=subprocess.STDOUT)

    def assert_private_fields_removed(self):
        data = self.photo.read_bytes()
        self.assertNotIn(b'Private', data)
        self.assertNotIn(b'2025:01:02', data)
        fields = self.run_tool('exiftool', '-s3', '-Make', '-Model', '-Artist',
                               '-DateTimeOriginal', '-GPSLatitude', '-GPSLongitude',
                               '-Comment', str(self.photo))
        self.assertEqual(fields, b'')

    def test_metadata_only_preserves_pixels(self):
        pixels = self.run_tool('magick', str(self.photo), 'rgba:-')
        privacy.clean(self.photo)
        self.assert_private_fields_removed()
        self.assertEqual(pixels, self.run_tool('magick', str(self.photo), 'rgba:-'))

    def test_orientation_is_only_retained_exif_field(self):
        self.run_tool('exiftool', '-overwrite_original', '-Orientation#=6', str(self.photo))
        privacy.clean(self.photo)
        self.assert_private_fields_removed()
        self.assertEqual(self.run_tool('exiftool', '-s3', '-Orientation#', str(self.photo)).strip(), b'6')

    def test_comments_after_scan_and_trailing_data_are_removed(self):
        pixels = self.run_tool('magick', str(self.photo), 'rgba:-')
        data = self.photo.read_bytes()
        end = data.rfind(b'\xff\xd9')
        comment = privacy.segment(0xFE, b'PrivateComment')
        self.photo.write_bytes(data[:end] + comment + data[end:] + b'PrivateTrailer')
        privacy.clean(self.photo)
        self.assert_private_fields_removed()
        self.assertEqual(pixels, self.run_tool('magick', str(self.photo), 'rgba:-'))

    def test_full_compression_cannot_restore_source_metadata(self):
        self.run_tool(str(ROOT / 'img-compress'), '-f', str(self.photo))
        self.assert_private_fields_removed()

    def test_hdr_xmp_removes_author_while_retaining_gain_parameters(self):
        xml = b'''<x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:h="http://ns.adobe.com/hdr-gain-map/1.0/" xmlns:d="http://purl.org/dc/elements/1.1/"><h:Gamma>0.8</h:Gamma><d:creator>PrivateAuthor</d:creator></x:xmpmeta>'''
        cleaned = privacy.hdr_xmp(privacy.XMP + xml)
        self.assertIn(b'0.8', cleaned)
        self.assertNotIn(b'PrivateAuthor', cleaned)
        self.assertNotIn(b'creator', cleaned)


if __name__ == '__main__':
    unittest.main()

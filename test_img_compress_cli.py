"""Exercise img-compress on disposable images and Markdown only."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parent / 'img-compress'


@unittest.skipUnless(shutil.which('magick') and shutil.which('exiftool'), 'needs magick/exiftool')
class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / '圖片 01.png'
        subprocess.run(['magick', '-size', '2000x1000', 'xc:none', str(self.source)], check=True)

    def compress(self, *args, check=True):
        return subprocess.run([str(CLI), *args], cwd=self.root, check=check,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def test_batch_updates_nested_links_but_skips_nested_images(self):
        sub = self.root / 'notes'
        sub.mkdir()
        nested = sub / self.source.name
        shutil.copy(self.source, nested)
        post = sub / 'index.mdx'
        original = ('![](../圖片%2001.png?v=1#top)\n![[../圖片 01.png|300]]\n'
                    '![](圖片%2001.png)\n![](https://example.org/圖片%2001.png)\n')
        post.write_text(original, encoding='utf-8')
        self.compress('-a')
        self.assertTrue(nested.exists())
        self.assertFalse(self.source.exists())
        output = self.source.with_suffix('.jpg')
        info = subprocess.check_output(['magick', 'identify', '-format', '%wx%h', str(output)])
        self.assertEqual(info, b'1600x800')
        self.assertEqual(post.read_text(encoding='utf-8'), original.replace('.png', '.jpg', 2))
        backups = list(sub.glob('index.mdx.bak-*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), original.encode())

    def test_collision_leaves_both_files_intact(self):
        output = self.source.with_suffix('.jpg')
        output.write_bytes(b'existing')
        before = self.source.read_bytes()
        result = self.compress('-f', self.source.name, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(output.read_bytes(), b'existing')

    def test_keep_png(self):
        self.compress('-o', '-f', self.source.name)
        self.assertTrue(self.source.is_file())
        self.assertFalse(self.source.with_suffix('.jpg').exists())
        info = subprocess.check_output(['magick', 'identify', '-format', '%m %wx%h %[opaque]', str(self.source)])
        self.assertEqual(info.lower(), b'png 1600x800 false')


if __name__ == '__main__':
    unittest.main()

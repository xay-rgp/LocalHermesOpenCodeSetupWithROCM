import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import provision_models as models


def sha(data):
    return hashlib.sha256(data).hexdigest()


def header(index, count):
    def field(key, value):
        return (len(key).to_bytes(8, 'little') + key + (2).to_bytes(4, 'little')
                + value.to_bytes(2, 'little'))
    return b'GGUF' + field(b'split.no', index) + field(b'split.count', count)


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'model.gguf'
        self.part = self.path.with_suffix('.gguf.part')
        self.raw = header(0, 1)
        self.final = header(1, 2)
        self.asset = ('repo', 'pin', 'file', len(self.raw), sha(self.raw))

    @patch('provision_models.subprocess.run')
    def test_resume_prepare_and_reuse(self, run):
        self.part.write_bytes(self.raw[:4])

        def resume(args, check):
            self.assertTrue(check)
            self.assertIn('-C', args)
            self.assertEqual(args[-1], 'https://huggingface.co/repo/resolve/pin/file')
            with self.part.open('ab') as f:
                f.write(self.raw[4:])

        run.side_effect = resume
        for _ in range(2):
            models.install(self.asset, self.path, sha(self.final))
            self.assertEqual(self.path.read_bytes(), self.final)
            self.assertFalse(self.part.exists())
        run.assert_called_once()

    def test_corrupt_download_is_never_published_or_patched(self):
        bad = b'X' + self.raw[1:]
        self.part.write_bytes(bad)
        with self.assertRaisesRegex(SystemExit, 'Checksum'):
            models.install(self.asset, self.path, sha(self.final))
        self.assertEqual(self.part.read_bytes(), bad)
        self.assertFalse(self.path.exists())

    def test_existing_symlink_is_preserved(self):
        target = self.path.with_suffix('.original')
        target.write_bytes(self.raw)
        self.path.symlink_to(target)
        with self.assertRaisesRegex(SystemExit, 'Unexpected model'):
            models.install(self.asset, self.path, sha(self.final))
        self.assertEqual(target.read_bytes(), self.raw)
        self.assertTrue(self.path.is_symlink())

    @patch('provision_models.install')
    def test_destinations(self, install):
        models.main('/models/a-00001-of-00002.gguf', 'muse', 'draft')
        self.assertEqual([c.args[1].name for c in install.call_args_list],
                         ['a-00001-of-00002.gguf', 'a-00002-of-00002.gguf', 'muse', 'draft'])

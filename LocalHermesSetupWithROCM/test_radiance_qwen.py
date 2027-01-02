"""Check Qwen setup without loading a model or contacting a service."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import yaml

from configure import QWEN_RAD, set_radiance
from radiance import qwen


class QwenRadianceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / 'AI/radiance-test'
        self.root.mkdir(parents=True)
        self.base = (qwen.HERE / 'opencode.yaml').read_text()
        for name in ('opencode.yaml', 'radiance.yaml'):
            (self.root / name).write_text(self.base)
        self.cli = self.home / '.config/opencode/opencode.json'
        self.cli.parent.mkdir(parents=True)
        self.cfg = {'provider': {'other': {'name': 'preserve'}}}
        set_radiance(self.cfg, self.home)
        self.cli.write_text(json.dumps(self.cfg))

    def test_fix_only_known_count(self):
        path = self.root/'copy.gguf'
        tag = b'GGUF' + struct.pack('<Q', 19) + b'split.tensors.count' + struct.pack('<I', 5)
        path.write_bytes(tag + struct.pack('<i', 882) + b'rest')
        qwen.correct_copy(path)
        self.assertEqual(path.read_bytes(), tag + struct.pack('<i', 912) + b'rest')
        with self.assertRaises(ValueError):
            qwen.correct_copy(path)

    def test_dual_fleet_and_repeat_install(self):
        self.assertNotIn('qwen4', self.cfg['provider']['radiance']['models'])
        with patch.object(qwen.subprocess, 'run'):
            qwen.deploy(self.home)
            old = set(self.home.rglob('*.backup-*'))
            qwen.deploy(self.home)
            self.assertEqual(old, set(self.home.rglob('*.backup-*')))
        data = yaml.safe_load((self.root/'opencode.yaml').read_text())
        self.assertEqual(data['models']['muse15'], yaml.safe_load(self.base)['models']['muse15'])
        self.assertFalse(data['scheduler']['warm-up'])
        self.assertEqual(data['scheduler']['max-in-flight'], 1)
        self.assertEqual(data['memory']['host-floor-mib'], 4096)
        self.assertFalse(data['memory']['keep-sweep-buffers'])
        model = data['models']['qwen4']
        self.assertEqual(model['model'], QWEN_RAD)
        self.assertEqual(model['ngram-placement'], 'disk')
        self.assertEqual(model['host-pool-mib'], 8192)
        self.assertEqual(model['gpu-memory-mib'], 12800)
        self.assertNotIn('gpu-headroom-mib', model)
        self.assertFalse(model['preload'])
        self.assertEqual(model['ttl'], '60s')
        self.assertEqual(model['park'], 'unload')
        self.assertEqual(model['max-num-seqs'], 1)
        (self.root/QWEN_RAD).touch()
        set_radiance(self.cfg, self.home)
        self.assertEqual(json.loads(self.cli.read_text()), self.cfg)
        self.assertEqual(self.cfg['provider']['radiance']['models']['qwen4']['limit']['context'],
                         model['max-model-len'])
        self.assertEqual(self.cfg['model'], 'radiance/muse15')

    def test_failed_fleet_validation_preserves_originals(self):
        with patch.object(qwen.subprocess, 'run', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                qwen.deploy(self.home)
        self.assertEqual((self.root/'opencode.yaml').read_text(), self.base)
        self.assertEqual(json.loads(self.cli.read_text()), self.cfg)

    def test_first_install_and_reuse(self):
        source = self.home/'models/qwen4-sc117-iq3xxs'
        target = self.root/QWEN_RAD
        for name in ('opencode.yaml', 'radiance.yaml'):
            (self.root/name).unlink()
        self.cli.unlink()
        with patch.object(qwen, 'provision_qwen') as fetch, \
             patch.object(qwen, 'convert', side_effect=lambda *_: target.write_bytes(b'converted')) as convert, \
             patch.object(qwen, 'verify_container'), patch.object(qwen.subprocess, 'run'):
            qwen.ensure_model(self.root, source)
            qwen.deploy(self.home, fleet_only=True)
            qwen.ensure_model(self.root, source)
            fetch.assert_called_once_with(source/qwen.QWEN[2])
            convert.assert_called_once_with(self.root, source)
            self.assertFalse(self.cli.exists())
            for name in ('opencode.yaml', 'radiance.yaml'):
                self.assertEqual(set(yaml.safe_load((self.root/name).read_text())['models']),
                                 {'muse15', 'qwen4'})
            target.write_bytes(b'wrong model')
            with self.assertRaises(ValueError):
                qwen.ensure_model(self.root, source)

    def test_remove_only_the_managed_llama_entry(self):
        self.cfg['provider']['llama-cpp'] = {'models': {
            'qwen4-35b-a3b-abliterated': {}, 'other': {'name': 'keep'}}}
        qwen.add_radiance_qwen(self.cfg)
        self.assertEqual(self.cfg['provider']['llama-cpp']['models'], {'other': {'name': 'keep'}})

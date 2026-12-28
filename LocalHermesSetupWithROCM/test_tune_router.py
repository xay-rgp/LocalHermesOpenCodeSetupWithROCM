import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from tune_router import tune, choose, MODELS


def measurements(fresh=4, shared=3, first=.6, replay=516):
    def phase(wall, delta, count, cache):
        row = dict(wall_s=wall, first_delta_s=delta, predicted_n=256,
                   prompt_n=count, cache_n=cache)
        return dict(median=row, samples=[row.copy() for _ in range(5)])
    return dict(fresh_prompt=phase(fresh, 1, 1951, 0),
                shared_prefix=phase(shared, first, replay, 1951-replay))


class TuningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name)/'config.sh'
        self.preset = Path(tmp.name)/'preset.ini'
        self.config.write_text('LLAMA_SERVER_QWEN_UBATCH_SIZE=512\nLLAMA_SERVER_MUSE_UBATCH_SIZE=256\n')
        self.preset.write_text('version = 1\n' + ''.join(
            f'[{model}]\nubatch-size = {batch}\nparallel = 1\n'
            for model, batch in zip(MODELS.values(), [512, 256])))
        self.before = self.preset.read_text(), self.config.read_text()

    def reload(self):
        return {m: int(self.preset.read_text().split(f'[{m}]\nubatch-size = ')[1].splitlines()[0])
                for m in MODELS.values()}

    def test_independent_winners_and_preservation(self):
        run = Mock(side_effect=[measurements(), measurements(fresh=5, shared=2, first=.3, replay=260),
                                measurements(), measurements(shared=2.7, first=.35, replay=133)])
        tune(self.preset, self.config, self.reload, run)
        self.assertEqual(self.reload(), {MODELS['qwen']: 512, MODELS['muse']: 128})
        self.assertEqual(self.config.read_text(), self.before[1].replace('=256', '=128'))
        self.assertEqual(self.preset.read_text(), self.before[0].replace('= 256', '= 128'))
        self.assertTrue(list(self.config.parent.glob('config.sh.backup-*')))
        self.assertTrue(list(self.preset.parent.glob('preset.ini.backup-*')))

    def test_interrupt_during_trial_restores_previous(self):
        run = Mock(side_effect=[measurements(), KeyboardInterrupt])
        with self.assertRaises(KeyboardInterrupt):
            tune(self.preset, self.config, self.reload, run)
        self.assertEqual((self.preset.read_text(), self.config.read_text()), self.before)

    def test_no_mutation_if_router_does_not_match(self):
        with self.assertRaises(ValueError):
            tune(self.preset, self.config, lambda: {}, Mock())
        self.assertEqual(list(self.preset.parent.glob('*.backup-*')), [])

    def test_missing_reuse_and_short_generation_rejected(self):
        for field in ('cache_n', 'predicted_n'):
            result = measurements()
            result['shared_prefix']['samples'][0][field] = 0
            with self.assertRaises(ValueError):
                choose(measurements(), result)

    def test_noise_and_wall_regression_rejected(self):
        self.assertFalse(choose(measurements(), measurements(first=.59, replay=260)))
        self.assertFalse(choose(measurements(), measurements(first=.4, shared=3.2, replay=260)))

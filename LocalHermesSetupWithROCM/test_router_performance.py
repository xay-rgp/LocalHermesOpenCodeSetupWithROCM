"""Offline checks only. Never load a model in the test suite."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch

import benchmark_router
from configure import configure


class RouterTests(unittest.TestCase):
    def test_stream_timing_ignores_role_and_counts_reasoning(self):
        conn = Mock()
        response = conn.getresponse.return_value
        response.status = 200
        lines = [b'data: {"choices":[{"delta":{"role":"assistant"}}]}',
                 b'data: {"choices":[{"delta":{"reasoning_content":"text"}}]}',
                 b'data: {"choices":[],"timings":{"predicted_n":8,"predicted_per_second":12,'
                 b'"draft_n":10,"draft_n_accepted":7,"cache_n":90}}', b'data: [DONE]']
        response.__iter__ = Mock(return_value=iter(lines))
        data = benchmark_router.sample('test', True, 1, 8, Mock(return_value=conn),
                                       Mock(side_effect=[10, 12, 15]))
        self.assertEqual(data['first_delta_s'], 2)
        self.assertEqual(data['wall_s'], 5)
        self.assertEqual(data['acceptance'], .7)
        self.assertEqual(data['cache_n'], 90)
        self.assertTrue(json.loads(conn.request.call_args.args[2])['cache_prompt'])
        self.assertNotIn('text', json.dumps(data))
        conn.close.assert_called_once()
        response.__iter__ = Mock(return_value=iter(lines[:-1]))
        with self.assertRaises(ValueError):
            benchmark_router.sample('test', False, 1, 8, Mock(return_value=conn))

    def test_separate_first_request_and_cache_priming(self):
        request = Mock(side_effect=[{'wall_s': n} for n in (90, 3, 5, 10, 70, 1, 2, 4)])
        data = benchmark_router.measure('test', 3, 256, request)
        self.assertEqual(data['fresh_prompt']['median']['wall_s'], 5)
        self.assertEqual(data['shared_prefix']['median']['wall_s'], 2)
        self.assertEqual([call.args[1] for call in request.call_args_list], [False]*4 + [True]*4)

    def test_trial_reload_and_matching_length_comparison(self):
        conn = Mock()
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({'data': [
            {'id': benchmark_router.MODELS['muse'], 'status': {
                'preset': '[muse]\nubatch-size = 256\n', 'args': ['private']}}]})
        batches = benchmark_router.reload_presets(Mock(return_value=conn))
        self.assertEqual(batches, {benchmark_router.MODELS['muse']: 256})
        conn.request.assert_called_once_with('GET', '/models?reload=1')
        def sample(*args):
            return {'predicted_n': 256, 'first_delta_s': 0.7072115, 'wall_s': 6.954611}
        result = benchmark_router.measure('test', 3, 256, sample)
        delta = benchmark_router.compare('muse', result)
        self.assertEqual(delta['shared_prefix'], {'first_delta': -50.0, 'wall': 0.0})
        result['fresh_prompt']['samples'][1]['predicted_n'] = 100
        with self.assertRaises(ValueError):
            benchmark_router.compare('muse', result)

    def test_router_requires_observed_idle_before_unload(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            configure(home, [], '', llama_server={'is_default': True, 'model': 'test', 'model_path': '/test',
                      'base_url': 'http://localhost', 'api_key': '', 'idle_seconds': 15})
            watcher = runpy.run_path(str(home/'.local/bin/qwen4-llama-router'))['idle_watcher']
        idle = [{'id': 0, 'is_processing': False}]
        polls = iter([idle, idle, None, [], [{'is_processing': True}], idle, idle, idle])
        unloads = []
        def http(path, payload=None, timeout=None):
            if path == '/models':
                return {'data': [{'id': 'test', 'status': {'value': 'loaded'}}]}
            if path == '/models/unload':
                unloads.append(clock.call_count)
                return {}
            self.assertIn('autoload=false', path)
            slots = next(polls)
            if slots is None:
                raise TimeoutError
            return slots
        event = Mock()
        event.wait.side_effect = [False]*8 + [True]
        clock = Mock(side_effect=range(0, 80, 10))
        with patch.dict(watcher.__globals__, http_json=http, time=Mock(monotonic=clock)):
            watcher(event)
        self.assertEqual(unloads, [8])

import io
import json
import unittest
from unittest.mock import patch

from radiance.benchmark_qwen import benchmark


class BenchmarkTests(unittest.TestCase):
    def test_rust_measurements(self):
        stream = (b'data: {"choices":[{"delta":{"reasoning_content":"x"}}]}\n'
                  b'data: {"choices":[{"delta":{"content":"y"},"finish_reason":"length"}],"usage":{"completion_tokens":256}}\n'
                  b'data: [DONE]\n')
        with patch('radiance.benchmark.build_opener') as opener, patch(
                'radiance.benchmark.perf_counter', side_effect=[0, 1, 4]*7):
            send = opener.return_value.open
            send.side_effect = lambda *a, **kw: io.BytesIO(stream)
            rows = list(benchmark())
            payloads = [json.loads(call.args[0].data) for call in send.call_args_list]
        self.assertEqual(len(payloads), 7)
        self.assertTrue(all(p['model'] == 'qwen4' for p in payloads))
        prompts = [p['messages'][0]['content'] for p in payloads]
        self.assertEqual(len(set(prompts)), 7)
        self.assertEqual(len({p[:100] for p in prompts[:4]}), 4)
        self.assertEqual(len({p[:100] for p in prompts[3:]}), 1)
        self.assertEqual(rows[-1]['median']['end_to_end_tps'], 64)
        self.assertEqual(rows[-1]['median']['estimated_stream_tps'], 85)

    def test_incomplete(self):
        with patch('radiance.benchmark.build_opener') as opener:
            opener.return_value.open.return_value = io.BytesIO(b'data: [DONE]\n')
            with self.assertRaises(RuntimeError):
                next(benchmark())

"""Measure Qwen4 via the local Radiance API with synthetic Rust prompts."""
import argparse
import json
from pathlib import Path
from statistics import median
import sys
import time
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmark_router import PREFIX, TASK
from radiance.benchmark import measure
from radiance.qwen import request


def benchmark(run=measure):
    for phase, count in [('first_request', 1), ('fresh', 3), ('shared_prefix', 3)]:
        rows = []
        for i in range(count):
            # Vary the beginning for fresh prompts. Reuse the last fresh module for follow-ups.
            key = 0 if phase == 'first_request' else i + 1 if phase == 'fresh' else 3
            prompt = f'Module {key}.\n' + PREFIX + f'\nFocus on scale_{i + (4 if phase == "shared_prefix" else 0)}.' + TASK
            result = run(phase, prompt, 256, model='qwen4')
            row = dict(tokens=result['tokens'], first_delta_s=result['ttft'],
                       wall_s=result['seconds'], end_to_end_tps=result['tokens']/result['seconds'],
                       estimated_stream_tps=result['tps'])
            rows.append(row)
            yield dict(phase=phase, sample=i+1, finish=result['finish'], **row)
        if count > 1:
            yield dict(phase=phase, median={k: median(r[k] for r in rows) for k in rows[0]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wait', action='store_true', help='Allow 60 seconds for service startup')
    args = parser.parse_args()
    for _ in range(61 if args.wait else 1):
        try:
            models = request('/v1/models')['data']
            break
        except OSError:
            if args.wait:
                time.sleep(1)
    else:
        sys.exit('Cannot reach Radiance on 127.0.0.1:18893. Check systemctl --user status radiance-muse')
    if 'qwen4' not in {m['id'] for m in models}:
        sys.exit('Radiance has no qwen4. Run bash setup.sh --radiance-qwen first.')
    print('Radiance qwen4, 256-token cap per sample, including reasoning', flush=True)
    try:
        for row in benchmark():
            print(json.dumps(row), flush=True)
    except (URLError, RuntimeError, OSError, ValueError) as exc:
        sys.exit(f'Benchmark stopped ({type(exc).__name__}). Check journalctl --user -u radiance-muse -n 40')


if __name__ == '__main__':
    main()

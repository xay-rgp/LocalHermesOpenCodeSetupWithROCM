#!/usr/bin/env python3
"""Serial Rust prompt benchmark for the existing loopback llama.cpp router."""
import argparse
import http.client
import json
import math
import re
import statistics
import time

MODELS = {'qwen': 'qwen4-35b-a3b-abliterated', 'muse': 'muse-glimmer-1.5-30b-abliterated'}
# Synthetic shared prefix. No workspace data or credentials enter the request.
PREFIX = 'Review this Rust module.\n' + ''.join(
    f'pub fn scale_{i}(x: u32) -> u32 {{ x * {i + 2} }}\n' for i in range(80))
TASK = '\nImplement a checked alternative and unit tests. Explain overflow cases in detail.'


def sample(model, cache, index, tokens, connect=http.client.HTTPConnection, clock=time.monotonic):
    prompt = PREFIX + f'\nFocus on scale_{index % 80}.' + TASK
    payload = {'model': model, 'stream': True, 'cache_prompt': cache,
               'messages': [{'role': 'user', 'content': prompt}],
               'temperature': 0, 'seed': 42, 'max_tokens': tokens}
    conn = connect('127.0.0.1', 8080, timeout=300)
    first = timings = None
    done = False
    try:
        start = clock()
        conn.request('POST', '/v1/chat/completions', json.dumps(payload),
                     {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f'Router HTTP {response.status}')
        for line in response:
            if not line.startswith(b'data:'):
                continue
            data = line[5:].strip()
            if data == b'[DONE]':
                done = True
                break
            event = json.loads(data)
            if 'error' in event:
                raise ValueError('Router reported an inference error')
            for choice in event.get('choices', []):
                delta = choice.get('delta', {})
                if first is None and any(delta.get(k) for k in ('content', 'reasoning_content', 'reasoning')):
                    first = clock() - start
            if event.get('timings'):
                timings = event['timings']
        wall = clock() - start
    finally:
        conn.close()
    if not done or first is None or not timings:
        raise ValueError('Missing generated output, final timings or stream terminator')
    result = {'first_delta_s': first, 'wall_s': wall}
    for key in ('prompt_n', 'cache_n', 'prompt_ms', 'prompt_per_second', 'predicted_n',
                'predicted_per_second', 'draft_n', 'draft_n_accepted'):
        value = timings.get(key)
        if isinstance(value, (int, float)) and math.isfinite(value):
            result[key] = value
    if result.get('predicted_n', 0) <= 0 or result.get('predicted_per_second', 0) <= 0:
        raise ValueError('Invalid generation timings')
    if result.get('draft_n', 0) and 'draft_n_accepted' in result:
        result['acceptance'] = result['draft_n_accepted'] / result['draft_n']
    return result


def measure(model, runs, tokens, request=sample):
    # First request can include loading. Prime the prefix separately for reuse.
    result = {'model': model, 'token_cap': tokens, 'first_request': request(model, False, 0, tokens)}
    for mode, cache in [('fresh_prompt', False), ('shared_prefix', True)]:
        if cache:
            request(model, True, 0, 8)
        samples = [request(model, cache, i + 1, tokens) for i in range(runs)]
        result[mode] = {'samples': samples, 'median': {
            k: statistics.median(s[k] for s in samples) for k in samples[0]
            if all(k in s for s in samples)}}
    return result


# Host medians, 2026-12-27, three runs per phase, 256 generated tokens.
# Each pair is (first streamed delta, total wall time), in seconds.
BASELINE = {
    'qwen': {'fresh_prompt': (1.320973, 3.648297), 'shared_prefix': (0.654240, 3.011015)},
    'muse': {'fresh_prompt': (4.328296, 10.433877), 'shared_prefix': (1.414423, 6.954611)},
}


def reload_presets(connect=http.client.HTTPConnection):
    # Explicit opt-in only. Changes to a running model's preset evict that model.
    conn = connect('127.0.0.1', 8080, timeout=120)
    try:
        conn.request('GET', '/models?reload=1')
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f'Preset reload HTTP {response.status}')
        rows = json.load(response)['data']
    finally:
        conn.close()
    batches = {}
    for row in rows:
        if row.get('id') in MODELS.values():
            preset = row.get('status', {}).get('preset', '')
            match = re.search(r'(?m)^ubatch-size[ ]*=[ ]*(\d+)[ ]*$', preset)
            if match:
                batches[row['id']] = int(match[1])
    return batches


def compare(name, result):
    change = {}
    for phase, (first, wall) in BASELINE[name].items():
        samples = result[phase]['samples']
        if any(s['predicted_n'] != 256 for s in samples):
            raise ValueError('Short generation. Cannot compare against 256-token baseline.')
        median = result[phase]['median']
        change[phase] = {
            'first_delta': round(100 * (median['first_delta_s'] / first - 1), 2),
            'wall': round(100 * (median['wall_s'] / wall - 1), 2),
        }
    return change


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', choices=['both', *MODELS], default='both')
    parser.add_argument('--runs', type=int, default=3)
    parser.add_argument('--tokens', type=int, default=256)
    parser.add_argument('--trial', action='store_true',
                        help='Reload router presets (evicts changed models) and compare to host baseline. Use only when idle.')
    args = parser.parse_args()
    if args.trial and args.tokens != 256:
        parser.error('--trial requires --tokens 256')
    if args.trial:
        try:
            batches = reload_presets()
        except (OSError, http.client.HTTPException, ValueError, KeyError) as exc:
            parser.exit(1, f'Could not reload presets: {exc}\n')
    if args.runs < 1 or args.tokens < 2:
        parser.error('Use at least one run and two tokens')
    for name, model in MODELS.items():
        if args.model in ('both', name):
            try:
                if args.trial and batches.get(model) not in {'qwen': (512, 256), 'muse': (256, 128)}[name]:
                    raise ValueError('Router did not report the trial microbatch size')
                result = measure(model, args.runs, args.tokens)
                if args.trial:
                    result['ubatch_size'] = batches[model]
                    result['latency_change_pct'] = compare(name, result)
                print(json.dumps(result), flush=True)
            except (OSError, http.client.HTTPException, ValueError) as exc:
                parser.exit(1, f'{name} benchmark failed: {exc}\n')


if __name__ == '__main__':
    main()

"""Compare microbatches on the host router, retaining only measured improvements."""
import fcntl
import http.client
from pathlib import Path
import re
import sys

from benchmark_router import MODELS, measure, reload_presets
from configure import save


SIZES = {'qwen': (512, 256), 'muse': (256, 128)}
PHASES = ('fresh_prompt', 'shared_prefix')


def choose(current, candidate):
    """Prefer faster repeat requests while bounding fresh prompt regressions."""
    for result in (current, candidate):
        for phase in PHASES:
            for sample in result[phase]['samples']:
                if (sample['predicted_n'] != 256 or sample.get('prompt_n', 0) <= 0
                        or sample.get('cache_n', -1) < 0
                        or (sample['cache_n'] > 0) != (phase == 'shared_prefix')):
                    raise ValueError('Incomplete generation or unexpected prompt reuse')
    fresh, shared = (current[p]['median'] for p in PHASES)
    new_fresh, new_shared = (candidate[p]['median'] for p in PHASES)
    if any(a['prompt_n'] + a['cache_n'] != b['prompt_n'] + b['cache_n']
           for phase in PHASES for a, b in zip(current[phase]['samples'],
                                                candidate[phase]['samples'], strict=True)):
        raise ValueError('Prompt lengths changed between runs')
    return (new_shared['prompt_n'] < shared['prompt_n']
            and new_shared['first_delta_s'] <= .90 * shared['first_delta_s']
            and new_shared['wall_s'] <= shared['wall_s']
            and new_fresh['wall_s'] <= 1.05 * fresh['wall_s']
            and new_fresh['wall_s'] + 3 * new_shared['wall_s']
            < fresh['wall_s'] + 3 * shared['wall_s'])


def replace_batch(text, name, old, new, shell=False):
    if shell:
        prefix = rf'^LLAMA_SERVER_{name.upper()}_UBATCH_SIZE='
    else:
        prefix = rf'^\[{re.escape(MODELS[name])}\]\n(?:[^\[\n][^\n]*\n|\n)*?ubatch-size = '
    updated, count = re.subn(f'({prefix}){old}$', lambda m: m[1] + str(new), text, flags=re.M)
    if count != 1:
        raise ValueError(f'{name}: expected a single matching microbatch setting')
    return updated


def tune(preset, config, reload=reload_presets, run=measure):
    if preset.is_symlink() or config.is_symlink():
        raise ValueError('Refusing symlinked tuning files')
    active = reload()
    for name, model in MODELS.items():
        previous, smaller = SIZES[name]
        old_ini, old_shell = preset.read_text(), config.read_text()
        batch = active.get(model)
        if batch not in (previous, smaller):
            raise ValueError(f'{name}: unexpected current router batch')
        # Allow reruns after either model has already been tuned.
        trial = smaller if batch == previous else previous
        trial_ini = replace_batch(old_ini, name, batch, trial)
        trial_shell = replace_batch(old_shell, name, batch, trial, shell=True)

        def verify(expected):
            if reload().get(model) != expected:
                raise ValueError(f'{name}: router did not acknowledge microbatch {expected}')

        def bench(size):
            print(f'{name} microbatch {size}: measuring five fresh and five shared prompts...', flush=True)
            result = run(model, 5, 256)
            for phase in PHASES:
                m = result[phase]['median']
                print(f"  {phase}: first {m['first_delta_s']:.3f}s, total {m['wall_s']:.3f}s, "
                      f"processed {m.get('prompt_n')} tokens", flush=True)
            return result

        baseline = bench(batch)
        if preset.read_text() != old_ini or config.read_text() != old_shell:
            raise ValueError('Configuration changed while measuring')
        committed = False
        try:
            save(preset, trial_ini)
            verify(trial)
            candidate = bench(trial)
            if preset.read_text() != trial_ini or config.read_text() != old_shell:
                raise ValueError('Configuration changed during trial')
            # Compare in size order even if the smaller preset was measured first.
            large, small = (baseline, candidate) if batch == previous else (candidate, baseline)
            winner = smaller if choose(large, small) else previous
            if trial == winner:
                save(config, trial_shell)
                committed = True
        finally:
            if not committed and config.read_text() == trial_shell and preset.read_text() == trial_ini:
                committed = True  # Both atomic writes finished before an interrupt.
            if not committed and preset.read_text() == trial_ini:
                save(preset, old_ini)
                verify(batch)
        print(f'{name}: retained {trial if committed else batch}', flush=True)


def main():
    preset = Path.home()/'.config/llama-server/qwen4-preset.ini'
    config = Path(__file__).resolve().with_name('config.sh')
    with preset.with_suffix('.tuning.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        tune(preset, config)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, http.client.HTTPException) as exc:
        sys.exit(f'Tuning stopped: {exc}')

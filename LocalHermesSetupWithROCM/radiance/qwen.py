"""Add the local SC117 Qwen4 split to the existing Radiance Muse service."""
import argparse
import http.client
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from configure import QWEN_RAD, add_radiance_qwen, read_json, save
from provision_models import QWEN, PREPARED, digest, main as provision_qwen

REVISION = '9de96b5faed138c869a36611e8f269d229454c4c'


def correct_copy(path):
    """Only run on a private copy of the pinned prepared engram."""
    with path.open('r+b') as stream:
        header = stream.read(128)
        tag = struct.pack('<Q', 19) + b'split.tensors.count' + struct.pack('<I', 5)
        if not header.startswith(b'GGUF') or header.count(tag) != 1:
            raise ValueError('Missing split tensor count')
        offset = header.index(tag) + len(tag)
        if struct.unpack_from('<i', header, offset)[0] != 882:
            raise ValueError('Unexpected split tensor count')
        stream.seek(offset)
        stream.write(struct.pack('<i', 912))


def build(engine):
    def git(*args, **kw):
        return subprocess.run(['git', *args], cwd=engine, **kw)
    rev = git('rev-parse', 'HEAD', capture_output=True, text=True, check=True)
    if rev.stdout.strip() != REVISION:
        raise ValueError('Expected the pinned Radiance 2.14.0 source')
    patch = HERE / 'qwen-iq3.patch'
    if git('apply', '--reverse', '--check', patch, capture_output=True).returncode:
        git('apply', patch, check=True)
    subprocess.run(['nice', '-n', '10', 'ninja', '-C', engine/'build', '-j4',
                    'qwen4exp_fp8', 'rad-convert', 'rad-info'], check=True)


def convert(root, source):
    engine = root / 'engine'
    target = root / QWEN_RAD
    if target.exists() or target.is_symlink():
        raise ValueError('Refusing to overwrite a Radiance model')
    first = source / QWEN[2]
    second = source / QWEN[2].replace('00001-of-', '00002-of-')
    if digest(first) != QWEN[4] or digest(second) != PREPARED:
        raise ValueError('Expected the pinned SC117 and prepared IQ4_NL files')
    if shutil.disk_usage(root).free < 56 * 1024**3:
        raise ValueError('Need 56 GiB free for the output and a private engram copy')
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp)
        (stage/first.name).symlink_to(first)
        correct_copy(Path(shutil.copyfile(second, stage/second.name)))
        output = stage / 'converted.rad'
        subprocess.run(['nice', '-n', '10', engine/'build/bin/rad-convert', stage/first.name,
                        '--kernels', 'libr4d:libavx:libgeneric:libref',
                        '--recipe', engine/'data/recipes/qwen4-35b-a3b-gguf.recipe',
                        '--cpu', '--max-ctx', '32768', '--max-tok', '512', '--max-spec', '2',
                        '--kv-cache-dtype', 'i8', '-o', output], check=True,
                       env=dict(os.environ, OMP_NUM_THREADS='5', OPENBLAS_NUM_THREADS='1',
                                RADIANCE_HOME=str(engine/'build/radiance_home')))
        verify_container(engine, output)
        os.link(output, target)


def verify_container(engine, path):
    if path.stat().st_size < 37 * 1024**3:
        raise ValueError('Qwen container is incomplete')
    info = subprocess.check_output([engine/'build/bin/rad-info', path], text=True)
    if not all(value in info for value in ('qwen4exp', 'gguf_ftype_23', QWEN[2])):
        raise ValueError('Unexpected Qwen architecture')


def fleet_config(base):
    cfg = yaml.safe_load(base)
    if 'muse15' not in cfg['models']:
        raise ValueError('Existing Radiance Muse config required')
    cfg.setdefault('scheduler', {}).update({'warm-up': False, 'max-in-flight': 1,
                                             'load-timeout': '300s'})
    # A second model turns memory.host-floor-mib on. The 8192 default plus Muse's
    # ~6.8 GiB host pin (vision tower, embeddings, prefix cache) does not fit the
    # 32 GiB desktop this setup targets. 4096 is above the engine minimum (2048)
    # and still leaves reclaimable RAM while a model is resident. Reload cannot
    # change this key; the service has to restart.
    memory = cfg.setdefault('memory', {})
    memory['keep-sweep-buffers'] = False
    memory['host-floor-mib'] = 4096
    cfg['models']['qwen4'] = yaml.safe_load((HERE/'qwen.yaml').read_text())
    return yaml.safe_dump(cfg, sort_keys=False)


def deploy(home, fleet_only=False):
    root = home/'AI/radiance-test'
    cli = home/'.config/opencode/opencode.json'
    if not fleet_only:
        config = read_json(cli)
        add_radiance_qwen(config)
    launcher = home/'.local/bin/opencode-qwen'
    paths = [root/'opencode.yaml', root/'radiance.yaml', cli, launcher]
    if any(p.is_symlink() for p in paths):
        raise ValueError('Refusing to replace a symlink')
    base = (HERE/'opencode.yaml').read_text()
    fleets = {p: fleet_config(p.read_text() if p.exists() else base) for p in paths[:2]}
    for text in set(fleets.values()):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', dir=root) as tmp:
            tmp.write(text)
            tmp.flush()
            subprocess.run([root/'run.sh', '--check'], cwd=root, check=True,
                           env=dict(os.environ, RAD_CONFIG=tmp.name))
    for path, text in fleets.items():
        save(path, text)
    if fleet_only:
        return
    save(launcher, (HERE.parent/'opencode/opencode-qwen').read_text(), default_mode=0o755)
    save(cli, json.dumps(config, indent=2) + '\n')


def request(path, payload=None):
    conn = http.client.HTTPConnection('127.0.0.1', 18893, timeout=360)
    try:
        conn.request('GET' if payload is None else 'POST', path,
                     None if payload is None else json.dumps(payload),
                     {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f'Radiance HTTP {response.status} at {path}')
        return json.load(response)
    finally:
        conn.close()


def activate():
    subprocess.run(['systemctl', '--user', 'restart', 'radiance-muse.service'], check=True)
    for _ in range(60):
        try:
            ids = {m['id'] for m in request('/v1/models')['data']}
            if {'muse15', 'qwen4'} <= ids:
                break
        except (OSError, ValueError, http.client.HTTPException):
            pass
        time.sleep(1)
    else:
        raise SystemExit('Radiance did not list both models. Check journalctl --user -u radiance-muse -n 40')
    result = request('/v1/chat/completions', dict(model='qwen4', temperature=0,
                     max_tokens=512, messages=[dict(role='user', content='What is 6 times 7? Reply with just the number.')]))
    if (result['choices'][0]['message'].get('content') or '').strip() != '42':
        raise SystemExit('Qwen did not return the expected answer. Check the Radiance service logs.')
    print('Radiance listed both models and Qwen returned 42. Start ~/.local/bin/opencode-qwen')


# This first installation predates the per-conversion checksum file. Its input
# shards were verified against QWEN and PREPARED before the model was deployed.
INITIAL_SHA256 = '794a826f70f90b7d7760306353d27f069e0718bee2a1d51f30660095ba82af20'


def ensure_model(root, source):
    target = root/QWEN_RAD
    receipt = root/(QWEN_RAD + '.sha256')
    if target.is_symlink() or receipt.is_symlink():
        raise ValueError('Refusing symlinked Qwen container or checksum')
    if not target.exists():
        provision_qwen(source/QWEN[2])
        convert(root, source)
        expected = digest(target)
    else:
        expected = receipt.read_text().split()[0] if receipt.exists() else INITIAL_SHA256
        if digest(target) != expected:
            raise ValueError('Unverified Qwen container. Move it aside to rebuild from SC117.')
    verify_container(root/'engine', target)
    save(receipt, f'{expected}  {QWEN_RAD}\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-only', action='store_true', help='Skip service restart and inference')
    parser.add_argument('--fleet-only', action='store_true', help='Refresh existing server files during reinstall')
    args = parser.parse_args()
    home = Path.home()
    root = home/'AI/radiance-test'
    engine = root/'engine'
    os.environ['PATH'] = '/opt/rocm/bin:' + os.environ['PATH']
    build(engine)
    ensure_model(root, home/'models/qwen4-sc117-iq3xxs')
    deploy(home, args.fleet_only)
    if not args.prepare_only and not args.fleet_only:
        activate()


if __name__ == '__main__':
    main()

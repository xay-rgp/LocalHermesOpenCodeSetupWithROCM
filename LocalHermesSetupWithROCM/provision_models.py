"""Install pinned llama.cpp weights without modifying existing model files."""
import hashlib
from pathlib import Path
import subprocess
import sys

# Repository, revision, remote path, byte count, upstream SHA-256.
QWEN = (
    'SC117/Qwen4-35B-A3B-abliterated-GSQ-RCO-GGUF',
    '6e9fe5b00021fe8b28d062e8467598b855819dc0',
    'Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00001-of-00002.gguf',
    15537914144, '8c10000e08a4c97def0fdddf0aeda3bb9c801c832eb256d56aee03c0b5e4b4f3')
ENGRAM = (
    'unsloth/Qwen4-35B-A3B-GGUF',
    'e1bd2361e113c6445bcacb4f1f9c8b99e46a2dda',
    'engram/Qwen4-35B-A3B-engram-IQ4_NL.gguf_file',
    11520258240, 'da740466adc6ca45106b7bb1612a6f47be3c0079364be382c299aa001287ba2b')
PREPARED = 'ba7b81e4ee53e260f81c2d85a48acc4ee0c27c92d7cdd7df4e256eca2598f691'
MUSE = (
    'mradermacher/Muse-Glimmer-1.5-30B-abliterated-i1-GGUF',
    'e11a8079928205338322804da1191694e3b45ec0',
    'Muse-Glimmer-1.5-30B-abliterated.i1-Q3_K_M.gguf',
    13680542944, 'e5aa59e87d2975ec24a0a119144ee41fd19c23f0a3d22e1f75b4fc97c1e34034')
DRAFT = (
    'meta-models/Muse-Glimmer-1.5-30B-GGUF',
    '916bf4e6737f6e99751310a7d4c569f21da516aa',
    'dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf',
    1883980192, 'f60ab6dee1087d830cea161e8b9aa0190fe4e1dd857a78caa892aa2664f461d2')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def prepare_engram(path):
    # Only called on the checksum-verified, pinned Unsloth download.
    with path.open('r+b') as stream:
        for key, value in ((b'split.no', 1), (b'split.count', 2)):
            stream.seek(0)
            tag = len(key).to_bytes(8, 'little') + key + (2).to_bytes(4, 'little')
            offset = stream.read(128).index(tag) + len(tag)
            stream.seek(offset)
            stream.write(value.to_bytes(2, 'little'))


def install(asset, path, prepared=None):
    repo, revision, name, size, expected = asset
    final = prepared or expected
    print(f'Checking {path}', flush=True)
    if path.exists() or path.is_symlink():
        if path.is_file() and path.stat().st_size == size and digest(path) == final:
            return
        raise SystemExit(f'Unexpected model at {path}. Move it aside before retrying.')
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    if part.is_symlink() or (part.exists() and
                             (not part.is_file() or part.stat().st_nlink != 1)):
        raise SystemExit(f'Unsafe download target: {part}')
    if not part.exists() or part.stat().st_size < size:
        subprocess.run(['curl', '-fL', '--retry', '4', '--connect-timeout', '30',
                        '-C', '-', '-o', str(part),
                        f'https://huggingface.co/{repo}/resolve/{revision}/{name}'],
                       check=True)
    actual = digest(part)
    if prepared and actual == expected:
        prepare_engram(part)
        actual = digest(part)
    if actual != final:
        raise SystemExit(f'Checksum mismatch. Move {part} aside and retry.')
    part.rename(path)


def main(qwen, muse='', draft=''):
    first = Path(qwen)
    if not first.name.endswith('-00001-of-00002.gguf'):
        raise SystemExit('Expected a Qwen filename ending in -00001-of-00002.gguf')
    install(QWEN, first)
    install(ENGRAM, first.with_name(first.name.removesuffix('00001-of-00002.gguf')
                                    + '00002-of-00002.gguf'), PREPARED)
    if muse:
        install(MUSE, Path(muse))
        install(DRAFT, Path(draft))


if __name__ == '__main__':
    main(*sys.argv[1:])

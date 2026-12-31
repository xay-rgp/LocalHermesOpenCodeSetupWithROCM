"""Exercise shell modes with temporary homes and simulated system commands."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml


class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        for name in ('setup.sh', 'config.sh', 'configure.py'):
            shutil.copy2(Path(__file__).parent / name, self.repo / name)
        shutil.copytree(Path(__file__).parent / 'skins', self.repo / 'skins')
        shutil.copytree(Path(__file__).parent / 'opencode', self.repo / 'opencode')
        (self.repo / 'radiance').mkdir()
        (self.repo / 'radiance/install.sh').write_text(
            'mkdir -p "$HOME/.config/systemd/user"\n'
            'touch "$HOME/.config/systemd/user/radiance-muse.service"\n'
            'cd "$HOME" && mkdir -p AI/radiance-test && cd AI/radiance-test\n'
            'touch Qwen4-35B-A3B-SC117-Abliterated.rad\n'
            'echo "models: {qwen4: {model: Qwen4-35B-A3B-SC117-Abliterated.rad}}" > opencode.yaml\n')
        (self.repo / 'verify.py').write_text(
            'import os, sys\nfrom pathlib import Path\n'
            'with open(os.environ["AUDIT_LOG"], "a") as f: f.write("verify\\n")\n'
            'sys.exit(int(os.environ.get("VERIFY_FAIL", "0")))\n')
        self.home = self.root / 'home'
        self.home.mkdir()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.log = self.root / 'calls'
        self.env = dict(os.environ, HOME=str(self.home),
                        HERMES_HOME=str(self.home / '.hermes'),
                        PATH=f'{self.bin}:/usr/bin:/bin', AUDIT_LOG=str(self.log))
        self.env['PERFORMANCE_PROFILE'] = 'custom'
        self.stub('sudo', '''printf 'sudo %s\\n' "$*" >> "$AUDIT_LOG"
if [[ "$1" == install && "$2" == -m && "$3" == 0644 ]]; then cat "$4" >> "$AUDIT_LOG"; fi
if [[ "$1" == test ]]; then exit 1; fi
if [[ "$1" == pacman && "${PACMAN_FAIL:-0}" == 1 ]]; then exit 1; fi
''')
        with (self.repo / 'config.sh').open('a') as config:
            config.write('\nROCM_GPU_UUID="GPU-4f3288ca66e47853"\n')
        self.stub('systemctl', 'echo "systemctl $*" >> "$AUDIT_LOG"')
        (self.repo / 'install_llama.sh').write_text("""set -eu
mkdir -p "$HOME/.local/bin"
printf '%s\\n' '#!/bin/bash' 'echo "  Vulkan1: AMD Radeon RX 9060 XT"' > "$HOME/.local/bin/llama-server"
chmod +x "$HOME/.local/bin/llama-server"
""")
        (self.repo / 'provision_models.py').write_text(
            'import os, sys\nwith open(os.environ["AUDIT_LOG"], "a") as log:\n'
            '    print("weights", *sys.argv[1:], file=log)\n')
        self.stub('ollama', 'echo "ollama $*" >> "$AUDIT_LOG"\n')
        self.stub('hermes', 'echo "hermes $*" >> "$AUDIT_LOG"\n')
        self.stub('opencode', 'echo "opencode $*" >> "$AUDIT_LOG"\n')
        self.stub('npx', 'echo "npx $*" >> "$AUDIT_LOG"\n')
        self.stub('curl', '''echo "curl $*" >> "$AUDIT_LOG"
if [[ "$*" == */v1/models* ]]; then
  echo '{"data":[{"id":"qwen4-35b-a3b-abliterated"},{"id":"muse-glimmer-1.5-30b-abliterated"}]}'
  exit 0
fi
if [[ "$*" == *api/version* ]]; then exit 0; fi
if [[ "${DOWNLOAD_FAIL:-0}" == 1 ]]; then exit 22; fi
while (($#)); do
  if [[ "$1" == --output ]]; then
    printf '%s\\n' '#!/bin/bash' 'echo "installer $*" >> "$AUDIT_LOG"' 'exit "${INSTALL_FAIL:-0}"' > "$2"
    exit 0
  fi
  shift
done
exit 1
''')

    def assert_radiance(self):
        directory = self.home / '.config/opencode'
        cfg = json.loads((directory / 'opencode.json').read_text())
        for model in [cfg['model'], cfg['small_model'], cfg['agents']['compaction']['model']]:
            self.assertEqual(model, 'radiance/muse15')
        self.assertIn('model: radiance/muse15', (directory / 'agents/local-ai.md').read_text())
        provider = cfg['provider']['radiance']
        self.assertEqual(provider['options']['baseURL'], 'http://127.0.0.1:18893/v1')
        self.assertEqual(provider['models']['muse15']['limit']['context'], 65536)
        self.assertIn('Abliterated IQ3S GPTQ', provider['models']['muse15']['name'])
        self.assertIn('Abliterated SC117', provider['models']['qwen4']['name'])
        self.assertNotIn('qwen4-35b-a3b-abliterated', cfg['provider'].get('llama-cpp', {}).get('models', {}))
        self.assertTrue(os.access(self.home/'.local/bin/opencode-qwen', os.X_OK))

    def test_radiance_manifest_matches_service_model(self):
        src = Path(__file__).parent / 'radiance'
        model = yaml.safe_load((src / 'opencode.yaml').read_text())['models']['muse15']
        digest, filename = (src / 'model.sha256').read_text().split()
        self.assertEqual(model['model'], filename)
        self.assertEqual(filename, 'Muse-Glimmer-1.5-Unc-IQ3S-GPTQ-DFlash2.rad')
        self.assertEqual(digest, 'f5b894f5d179887a7d284a9c7299bfa6eb559bb2352203361988ad63c48f256d')
        self.assertEqual(model['num-speculative-tokens'], 7)

    def test_radiance_upgrade_and_reconfigure(self):
        directory = self.home / '.config/opencode'
        directory.mkdir(parents=True)
        path = directory / 'opencode.json'
        path.write_text('{"provider":{"other":{"name":"keep"}}}')
        for option in ['--radiance-only', '--configure-only', '--agent-only']:
            result = self.run_setup(option)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assert_radiance()
            self.assertEqual(json.loads(path.read_text())['provider']['other']['name'], 'keep')
        self.assertIn('llama-cpp', json.loads(path.read_text())['provider'])

    def stub(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/bash\nset -eu\n' + body)
        path.chmod(0o755)

    def run_setup(self, *args):
        return subprocess.run(['bash', str(self.repo / 'setup.sh'), *args],
                              env=self.env, text=True, capture_output=True, timeout=20)

    def calls(self):
        return self.log.read_text() if self.log.exists() else ''

    def test_dry_run_is_read_only(self):
        result = self.run_setup('--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('power profile', result.stdout.lower())
        self.assertIn('local-ai.md', result.stdout)
        self.assertFalse(list(self.home.iterdir()))
        self.assertEqual(self.calls(), '')

    def test_agent_only_is_scoped_and_repeatable(self):
        directory = self.home / '.config/opencode/agents'
        directory.mkdir(parents=True)
        agent = directory / 'local-ai.md'
        agent.write_text('old')
        config = directory.parent / 'opencode.json'
        config.write_text('{}')
        (self.repo / 'opencode/agents/reviewer.md').write_text('unmanaged')
        for _ in range(2):
            result = self.run_setup('--agent-only')
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Verified local-ai', result.stdout)
        self.assertEqual((self.home / '.config/opencode/agents/local-ai.md').read_bytes(),
                         (self.repo / 'opencode/agents/local-ai.md').read_bytes())
        self.assertEqual(agent.read_bytes(), (self.repo / 'opencode/agents/local-ai.md').read_bytes())
        backups = list(directory.glob('local-ai.md.backup-*'))
        self.assertEqual([b.read_text() for b in backups], ['old'])
        self.assertEqual(config.read_text(), '{}')
        self.assertEqual({p for p in self.home.rglob('*') if p.is_file()}, {agent, config, *backups})
        self.assertEqual(self.calls(), '')

    def test_agent_only_rejects_invalid_bundle_before_writing(self):
        source = self.repo / 'opencode/agents/local-ai.md'
        original = source.read_text()
        for bad in ('---\nmode: primary', original.replace('permissions:', 'permission:'),
                    original.replace('action: "*"', 'action: task'), original.replace('llama-cpp/', 'other/')):
            source.write_text(bad)
            self.assertNotEqual(self.run_setup('--agent-only').returncode, 0)
            self.assertFalse(list(self.home.iterdir()))

    def test_agent_only_rejects_symlink_directory(self):
        directory = self.home / '.config/opencode'
        directory.mkdir(parents=True)
        (directory / 'agents').symlink_to(self.root)
        self.assertNotEqual(self.run_setup('--agent-only').returncode, 0)
        self.assertFalse((self.root / 'local-ai.md').exists())

    def test_qwen_session_routes_helpers_without_changing_muse(self):
        result = self.run_setup('--configure-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.home / '.config/opencode/opencode.json'
        original = path.read_bytes()
        self.assertEqual(json.loads(original)['tool_output'], {'max_bytes': 16384, 'max_lines': 500})
        self.stub('opencode', 'test "$1" = --standalone\nprintf "%s" "$OPENCODE_CONFIG_CONTENT"')
        launcher = self.home / '.local/bin/opencode-qwen'
        env = dict(self.env, OPENCODE_CONFIG_CONTENT='')
        run = subprocess.run([launcher], env=env, text=True, capture_output=True, check=True)
        cfg = json.loads(run.stdout)
        self.assertEqual(cfg['default_agent'], 'local-qwen')
        self.assertEqual(cfg['model'], 'llama-cpp/qwen4-35b-a3b-abliterated')
        for name in ('local-qwen', 'title', 'compaction'):
            self.assertEqual(cfg['agents'][name]['model'], cfg['model'])
        agent = cfg['agents']['local-qwen']
        self.assertNotIn('Muse', agent['system'])
        source = (self.home / '.config/opencode/agents/local-ai.md').read_text()
        self.assertEqual(agent['permissions'], [{'action': '*', 'resource': '*', 'effect': 'allow'}])
        self.assertEqual(agent['permissions'], yaml.safe_load(source.split('---', 2)[1])['permissions'])
        self.assertEqual(path.read_bytes(), original)

    def test_radiance_qwen_inherits_agent_and_rejects_old_override(self):
        self.assertEqual(self.run_setup('--configure-only').returncode, 0)
        directory = self.home / '.config/opencode'
        path = directory / 'opencode.json'
        cfg = json.loads(path.read_text())
        cfg['provider']['radiance'] = {'models': {'qwen4': {}}}
        path.write_text(json.dumps(cfg))
        original = path.read_bytes()
        self.stub('opencode', 'test "$1" = --standalone\nprintf "%s" "$OPENCODE_CONFIG_CONTENT"')
        launcher = self.home / '.local/bin/opencode-qwen'
        env = dict(self.env, OPENCODE_CONFIG_CONTENT='')
        old = subprocess.run([launcher, '--llama'], env=env, text=True, capture_output=True)
        self.assertNotEqual(old.returncode, 0)
        self.assertIn('retired', old.stderr)
        run = subprocess.run([launcher], env=env, text=True, capture_output=True, check=True)
        overlay = json.loads(run.stdout)
        self.assertEqual(overlay['model'], 'radiance/qwen4')
        self.assertEqual(overlay['small_model'], 'radiance/qwen4')
        for name in ('title', 'compaction', 'local-qwen'):
            self.assertEqual(overlay['agents'][name]['model'], 'radiance/qwen4')
        self.assertEqual(overlay['agents']['local-qwen']['permissions'],
                         [{'action': '*', 'resource': '*', 'effect': 'allow'}])
        self.assertEqual(path.read_bytes(), original)

    def test_speed_profile_reduces_context_and_remains_local(self):
        self.env['PERFORMANCE_PROFILE'] = 'speed'
        result = self.run_setup('--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('context=32768', result.stdout)
        self.assertIn('keep-alive=30m', result.stdout)
        self.assertFalse(list(self.home.iterdir()))
        result = self.run_setup('--configure-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        config = yaml.safe_load((self.home / '.hermes/config.yaml').read_text())
        self.assertEqual(config['model']['context_length'], 32768)
        self.assertIn(config['model']['base_url'], ('http://127.0.0.1:11434/v1', 'http://127.0.0.1:8080/v1'))

    def test_unknown_performance_profile_fails_without_changes(self):
        self.env['PERFORMANCE_PROFILE'] = 'typo'
        result = self.run_setup('--dry-run')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('PERFORMANCE_PROFILE', result.stderr)
        self.assertFalse(list(self.home.iterdir()))
        self.assertEqual(self.calls(), '')

    def test_invalid_muse_draft_tuning_is_rejected_without_changes(self):
        with (self.repo / 'config.sh').open('a') as config:
            config.write('\nLLAMA_SERVER_MUSE_SPEC_DRAFT_N_MAX=0\n')
        result = self.run_setup('--dry-run')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('LLAMA_SERVER_MUSE_SPEC_DRAFT_N_MAX must be a positive integer', result.stderr)
        self.assertFalse(list(self.home.iterdir()))

    def test_router_tuning_dispatch_is_isolated(self):
        (self.repo / 'tune_router.py').write_text("print('tuner invoked')\n")
        result = self.run_setup('--optimize-router')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'tuner invoked')
        self.assertFalse(list(self.home.iterdir()))
        self.assertEqual(self.calls(), '')

    def test_router_loads_only_on_demand(self):
        result = self.run_setup('--configure-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.home / '.config'
        preset = (config / 'llama-server/qwen4-preset.ini').read_text()
        self.assertEqual(preset.count('load-on-startup = false'), 2)
        self.assertNotIn('load-on-startup = true', preset)
        self.assertIs(json.loads((config / 'opencode/opencode.json').read_text())['warming'], False)
        service = (config / 'systemd/user/qwen4-llama.service').read_text()
        self.assertIn('LLAMA_IDLE_SECONDS=60"', service)
        router = (self.home / '.local/bin/qwen4-llama-router').read_text()
        self.assertIn('"--models-autoload"', router)
        self.assertIn('autoload=false', router)
        self.assertNotIn('/models/load', router)

    def test_prompt_replay_presets(self):
        result = self.run_setup('--configure-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        text = (self.home / '.config/llama-server/qwen4-preset.ini').read_text()
        qwen, muse = text.split('[muse-glimmer-1.5-30b-abliterated]')
        sizes = dict(line.split('=', 1) for line in (self.repo / 'config.sh').read_text().splitlines()
                     if '_UBATCH_SIZE=' in line)
        for preset, batch, depth, context in (
                (qwen, sizes['LLAMA_SERVER_QWEN_UBATCH_SIZE'], 2, 32768),
                (muse, sizes['LLAMA_SERVER_MUSE_UBATCH_SIZE'], 3, 65536)):
            self.assertIn(f'ubatch-size = {batch}\n', preset)
            self.assertIn(f'spec-draft-n-max = {depth}\n', preset)
            self.assertIn(f'ctx-size = {context}\n', preset)
            self.assertIn('parallel = 1\n', preset)
        with (self.repo / 'config.sh').open('a') as config:
            config.write('\nLLAMA_SERVER_QWEN_UBATCH_SIZE=0\n')
        self.assertNotEqual(self.run_setup('--dry-run').returncode, 0)

    def test_configure_only_and_repeat(self):
        # Exercise a known context independently of the user's editable config.
        with (self.repo / 'config.sh').open('a') as config:
            config.write('\nCONTEXT_LENGTH=65536\n')
            config.write('LLAMA_SERVER_MUSE_SPEC_DRAFT_N_MAX=4\n')
            config.write('LLAMA_SERVER_QWEN_UBATCH_SIZE=1024\nLLAMA_SERVER_MUSE_UBATCH_SIZE=512\n')
        for _ in range(2):
            result = self.run_setup('--configure-only')
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Verified local-ai', result.stdout)
        self.assertEqual((self.home / '.config/opencode/agents/local-ai.md').read_bytes(),
                         (self.repo / 'opencode/agents/local-ai.md').read_bytes())
        self.assertEqual(self.calls(), '')
        self.assertFalse(list(self.home.rglob('*.backup-*')))
        model = yaml.safe_load((self.home / '.hermes/config.yaml').read_text())['model']
        self.assertEqual(model['provider'], 'custom')
        self.assertEqual(model['api_mode'], 'chat_completions')
        self.assertEqual(model['context_length'], 65536)
        self.assertIn('session_search', (self.home / '.hermes/SOUL.md').read_text())
        self.assertTrue((self.home / '.hermes/memories/USER.md').is_file())
        opencode = json.loads((self.home / '.config/opencode/opencode.json').read_text())
        self.assertEqual(opencode['model'], 'llama-cpp/muse-glimmer-1.5-30b-abliterated')
        self.assertEqual(
            opencode['provider']['llama-cpp']['models']['muse-glimmer-1.5-30b-abliterated']['name'],
            'Muse Glimmer 1.5 30B Abliterated (i1-Q3_K_M + DFlash)',
        )
        preset = (self.home / '.config/llama-server/qwen4-preset.ini').read_text()
        self.assertIn('[qwen4-35b-a3b-abliterated]', preset)
        self.assertIn('[muse-glimmer-1.5-30b-abliterated]', preset)
        self.assertIn('spec-type = draft-dflash', preset)
        self.assertIn('spec-draft-n-max = 4', preset)
        self.assertIn('ubatch-size = 512', preset)
        self.assertIn('ubatch-size = 1024', preset)
        subprocess.run(['bash', '-n', str(self.home / '.config/local-model-setup/path.sh')], check=True)
        if shutil.which('fish'):
            subprocess.run(['fish', '-n', str(self.home / '.config/fish/conf.d/local-model-setup.fish')], check=True)

    @unittest.skipUnless(Path('/etc/arch-release').exists() and os.geteuid() != 0,
                         'shell install simulation requires non-root Arch host')
    def test_install_flow(self):
        result = self.run_setup()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Verified local-ai', result.stdout)
        self.assert_radiance()
        calls = self.calls()
        self.assertIn('pacman -Syu --needed', calls)
        self.assertIn('vulkan-radeon', calls)
        self.assertIn('dflash-Muse-Glimmer', calls)
        self.assertIn('systemctl --user restart qwen4-llama.service', calls)
        self.assertIn('/v1/models', calls)
        preset = self.home / '.config/llama-server/qwen4-preset.ini'
        self.assertEqual(preset.read_text().count('device = Vulkan1'), 2)
        self.assertIn('opencode', calls)
        self.assertIn('installer --channel stable --non-interactive', calls)
        self.assertEqual(calls.count('ollama pull '), 0)
        self.assertIn('Environment="OLLAMA_KV_CACHE_TYPE=q4_0"', calls)
        self.assertIn('Environment="OLLAMA_CONTEXT_LENGTH=32768"', calls)
        self.assertIn('Environment="OLLAMA_KEEP_ALIVE=30m"', calls)
        self.assertIn('hermes --version', calls)
        self.assertIn('opencode --version', calls)
        self.assertIn('npx --yes skills add obra/superpowers -g -y -a opencode', calls)
        self.assertIn('--skill brainstorming', calls)
        self.assertIn('--skill frontend-design', calls)
        self.assertNotIn('subagent-driven-development', calls)
        self.assertNotIn('stop-slop', calls)
        self.assertIn('Environment="ROCR_VISIBLE_DEVICES=GPU-4f3288ca66e47853"', calls)
        self.assertTrue((self.home / '.config/opencode/opencode.json').is_file())
        self.assertTrue((self.home / '.config/opencode/cli.json').is_file())
        self.assertTrue((self.home / '.config/opencode/skills/python-development/SKILL.md').is_file())
        self.assertFalse((self.home / '.config/opencode/skills/systematic-debugging').exists())
        self.assertNotIn('cline', calls)

    @unittest.skipUnless(Path('/etc/arch-release').exists() and os.geteuid() != 0,
                         'shell install simulation requires non-root Arch host')
    def test_router_missing_models_stops_install(self):
        self.stub('curl', (self.bin / 'curl').read_text().replace(
            'qwen4-35b-a3b-abliterated', 'wrong-model'))
        result = self.run_setup()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Missing router models', result.stderr)
        self.assertNotIn('Setup complete.', result.stdout)

    @unittest.skipUnless(Path('/etc/arch-release').exists() and os.geteuid() != 0,
                         'shell tuning simulation requires non-root Arch host')
    def test_tune_only_and_verification_failure(self):
        with (self.repo / 'config.sh').open('a') as f:
            f.write('\nMODELS=("qwen3-coder:30b")\nDEFAULT_MODEL="qwen3-coder:30b"\n')
        self.env['VERIFY_FAIL'] = '1'
        result = self.run_setup('--tune-only')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.home / '.hermes').exists())
        self.env['VERIFY_FAIL'] = '0'
        result = self.run_setup('--tune-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Verified local-ai', result.stdout)
        self.assertEqual((self.home / '.config/opencode/agents/local-ai.md').read_bytes(),
                         (self.repo / 'opencode/agents/local-ai.md').read_bytes())
        self.assertNotIn('pacman', self.calls())
        self.assertNotIn('ollama pull', self.calls())
        self.assertNotIn('installer', self.calls())

    @unittest.skipUnless(Path('/etc/arch-release').exists() and os.geteuid() != 0,
                         'shell install simulation requires non-root Arch host')
    def test_failed_install_verification_preserves_existing_agent_config(self):
        with (self.repo / 'config.sh').open('a') as f:
            f.write('\nMODELS=("qwen3-coder:30b")\nDEFAULT_MODEL="qwen3-coder:30b"\n')
        path = self.home / '.hermes/config.yaml'
        path.parent.mkdir()
        original = 'model: previous:model\n'
        path.write_text(original)
        self.env['VERIFY_FAIL'] = '1'
        result = self.run_setup()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('verify', self.calls())
        self.assertEqual(path.read_text(), original)
        self.assertFalse((self.home / '.ollama/config.json').exists())

    def test_custom_context_and_home_through_shell(self):
        custom = self.home / 'custom hermes profile'
        self.env['HERMES_HOME'] = str(custom)
        with (self.repo / 'config.sh').open('a') as f:
            f.write('\nCONTEXT_LENGTH=32768\n')
        result = self.run_setup('--configure-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        config = yaml.safe_load((custom / 'config.yaml').read_text())
        self.assertEqual(config['model']['context_length'], 32768)
        self.assertFalse((self.home / '.hermes').exists())
        self.assertEqual(self.calls(), '')

    @unittest.skipUnless(Path('/etc/arch-release').exists() and os.geteuid() != 0,
                         'shell install simulation requires non-root Arch host')
    def test_service_and_model_download_failures_stop_install(self):
        with (self.repo / 'config.sh').open('a') as f:
            f.write('\nMODELS=("qwen3-coder:30b")\nDEFAULT_MODEL="qwen3-coder:30b"\n')
        for command, body in (
            ('sudo', 'if [[ "$*" == "systemctl restart ollama.service" ]]; then exit 1; fi\n'
                     'if [[ "$1" == test ]]; then exit 1; fi\n'),
            ('ollama', 'exit 1\n'),
        ):
            with self.subTest(command=command):
                path = self.bin / command
                original = path.read_text()
                self.stub(command, body)
                self.log.unlink(missing_ok=True)
                try:
                    result = self.run_setup()
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn('installer', self.calls())
                    self.assertNotIn('verify', self.calls())
                    self.assertFalse((self.home / '.hermes').exists())
                    self.assertNotIn('Setup complete.', result.stdout)
                finally:
                    path.write_text(original)

    def test_invalid_gpu_uuid_is_rejected_before_changes(self):
        config = self.repo / 'config.sh'
        original = config.read_text()
        for value in ('', '0', 'GPU-XX', 'GPU-1234', 'GPU-4f3288ca66e47853%'):
            with self.subTest(value=value):
                config.write_text(original + f'\nROCM_GPU_UUID="{value}"\n')
                result = self.run_setup('--dry-run')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('ROCM_GPU_UUID', result.stderr)
                self.assertEqual(self.calls(), '')

    def test_zero_keep_alive_is_rejected_before_changes(self):
        with (self.repo / 'config.sh').open('a') as f:
            f.write('\nKEEP_ALIVE="0s"\n')
        result = self.run_setup('--dry-run')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('KEEP_ALIVE', result.stderr)
        self.assertEqual(self.calls(), '')
        self.assertFalse(list(self.home.iterdir()))

    def test_invalid_arguments_and_duplicate_models(self):
        for args in [('--unknown',), ('--dry-run', 'extra')]:
            self.assertNotEqual(self.run_setup(*args).returncode, 0)
        with (self.repo / 'config.sh').open('a') as f:
            f.write('\nMODELS=("qwen3-coder:30b" "qwen3-coder:30b")\nDEFAULT_MODEL="qwen3-coder:30b"\n')
        result = self.run_setup('--dry-run')
        self.assertIn('Duplicate model', result.stderr)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), '')

    @unittest.skipUnless(Path('/etc/arch-release').exists() and os.geteuid() != 0,
                         'shell install simulation requires non-root Arch host')
    def test_download_and_installer_failures_stop_setup(self):
        for flag in ('DOWNLOAD_FAIL', 'INSTALL_FAIL', 'PACMAN_FAIL'):
            with self.subTest(flag=flag):
                self.env[flag] = '1'
                self.log.unlink(missing_ok=True)
                result = self.run_setup()
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('hermes --version', self.calls())
                self.assertNotIn('verify', self.calls())
                self.assertFalse((self.home / '.hermes').exists())
                del self.env[flag]

    @unittest.skipUnless(Path('/etc/arch-release').exists() and os.geteuid() != 0,
                         'shell tuning simulation requires non-root Arch host')
    def test_invalid_config_fails_before_service_changes(self):
        (self.home / '.hermes').mkdir()
        (self.home / '.hermes/config.yaml').write_text('model: [bad')
        result = self.run_setup('--tune-only')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), '')

    @unittest.skipUnless(Path('/etc/arch-release').exists() and os.geteuid() != 0,
                         'shell tuning simulation requires non-root Arch host')
    def test_sampling_parameters_are_baked_into_default_model(self):
        with (self.repo / 'config.sh').open('a') as f:
            f.write('\nMODELS=("qwen3-coder:30b")\nDEFAULT_MODEL="qwen3-coder:30b"\n')
        self.stub('ollama', '''echo "ollama $*" >> "$AUDIT_LOG"
if [[ "$1" == create && "$3" == -f ]]; then cat "$4" >> "$AUDIT_LOG"; fi
''')
        result = self.run_setup('--tune-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()
        self.assertIn('ollama cp qwen3-coder:30b qwen3-coder:30b-setup-backup', calls)
        self.assertIn('PARAMETER temperature 1.0', calls)
        self.assertIn('PARAMETER top_k 64', calls)
        self.assertIn('PARAMETER top_p 0.95', calls)
        self.assertIn('PARAMETER repeat_penalty 1.12', calls)
        self.assertIn('PARAMETER repeat_last_n 256', calls)
        self.assertIn('PARAMETER num_ctx 32768', calls)
        self.assertIn('ollama rm qwen3-coder:30b-setup-backup', calls)
        self.assertIn('ollama stop qwen3-coder:30b', calls)

    def test_invalid_sampling_parameters_are_rejected(self):
        config = self.repo / 'config.sh'
        original = config.read_text()
        for line, expected in (
            ('MODEL_TEMPERATURE="-1"', 'MODEL_TEMPERATURE'),
            ('MODEL_TOP_K="0"', 'MODEL_TOP_K'),
            ('MODEL_TOP_P="1.5"', 'MODEL_TOP_P'),
            ('MODEL_REPEAT_PENALTY="abc"', 'MODEL_REPEAT_PENALTY'),
            ('MODEL_REPEAT_LAST_N="-5"', 'MODEL_REPEAT_LAST_N'),
        ):
            with self.subTest(line=line):
                config.write_text(original + f'\n{line}\n')
                result = self.run_setup('--dry-run')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
                self.assertEqual(self.calls(), '')

    @unittest.skipUnless(Path('/etc/arch-release').exists() and os.geteuid() != 0,
                         'shell install simulation requires non-root Arch host')
    def test_local_gguf_model_is_imported_and_configured(self):
        config = self.repo / 'config.sh'
        config.write_text(
            config.read_text()
            + '\nLOCAL_GGUF_MODELS=("custom-local-q4|$HOME/AI/models/custom/custom-local.Q4_K_M.gguf|gemma4")\n'
            + 'DEFAULT_MODEL="custom-local-q4"\n'
        )
        gguf = self.home / 'AI/models/custom/custom-local.Q4_K_M.gguf'
        gguf.parent.mkdir(parents=True)
        gguf.write_text('dummy-gguf')
        self.stub('ollama', '''echo "ollama $*" >> "$AUDIT_LOG"
if [[ "$1" == create && "$3" == -f ]]; then cat "$4" >> "$AUDIT_LOG"; fi
''')
        result = self.run_setup()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()
        self.assertNotIn('ollama pull custom-local-q4', calls)
        self.assertIn('ollama create custom-local-q4 -f ', calls)
        self.assertIn(f'FROM {gguf}', calls)
        self.assertIn('RENDERER gemma4', calls)
        self.assertIn('PARSER gemma4', calls)
        hermes_cfg = yaml.safe_load((self.home / '.hermes/config.yaml').read_text())
        self.assertIn('custom-local-q4', hermes_cfg['custom_providers'][0]['models'])
        oc_cfg = (self.home / '.config/opencode/opencode.json').read_text()
        self.assertIn('"custom-local-q4"', oc_cfg)

    def test_openuncensored_api_key_prompt(self):
        env = self.env.copy()
        env['OPENUNCENSORED_API_KEY_PROMPT'] = '1'
        declined = subprocess.run(
            ['bash', str(self.repo / 'setup.sh'), '--configure-only'],
            env=env, input='n\n', capture_output=True, text=True, check=False)
        self.assertEqual(declined.returncode, 0, declined.stderr)
        self.assertFalse((self.home / '.config/local-model-setup/secrets.sh').exists())

        accepted = subprocess.run(
            ['bash', str(self.repo / 'setup.sh'), '--configure-only'],
            env=env, input='y\nou-demo-key-123\n', capture_output=True, text=True, check=False)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        bash_secrets = self.home / '.config/local-model-setup/secrets.sh'
        fish_secrets = self.home / '.config/fish/conf.d/local-model-setup-secrets.fish'
        self.assertTrue(bash_secrets.is_file())
        self.assertTrue(fish_secrets.is_file())
        self.assertEqual(bash_secrets.stat().st_mode & 0o777, 0o600)
        self.assertEqual(fish_secrets.stat().st_mode & 0o777, 0o600)
        self.assertIn('ou-demo-key-123', bash_secrets.read_text())
        self.assertIn('ou-demo-key-123', fish_secrets.read_text())


if __name__ == '__main__':
    unittest.main()

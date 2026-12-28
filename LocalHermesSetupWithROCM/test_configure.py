"""Offline tests: configuration preservation, reruns and model changes."""
import contextlib
import io
import json
import subprocess
from pathlib import Path
import tempfile
import unittest

import yaml

from configure import configure


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name)
        self.models = [
            'qwen3-coder:30b',
            'huihui_ai/Qwen3.8-abliterated:27b',
            'qwen4:35b-a3b',
        ]

    def write(self, name, data):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def read(self, name):
        return yaml.safe_load((self.home / name).read_text())

    def run_configuration(self, models=None):
        models = self.models if models is None else models
        with contextlib.redirect_stdout(io.StringIO()):
            configure(self.home, models, models[0])

    def test_pi_configuration_is_not_created(self):
        self.run_configuration()
        self.assertFalse((self.home / '.pi').exists())

    def test_memory_setup_preserves_notes_history_and_personality(self):
        self.write('.hermes/config.yaml', {'memory': {
            'memory_enabled': False, 'user_profile_enabled': False,
            'memory_char_limit': 8000, 'write_approval': True}})
        root = self.home / '.hermes'
        (root / 'memories').mkdir()
        (root / 'memories/MEMORY.md').write_text('Existing project notes\n')
        (root / 'memories/USER.md').write_text('Existing preferences\n')
        (root / 'state.db').write_bytes(b'existing conversation database')
        (root / 'SOUL.md').write_text('My custom personality.\n')
        self.run_configuration()
        self.assertEqual(self.read('.hermes/config.yaml')['memory'], {
            'memory_enabled': True, 'user_profile_enabled': True,
            'memory_char_limit': 8000, 'write_approval': True})
        self.assertEqual((root / 'memories/MEMORY.md').read_text(), 'Existing project notes\n')
        self.assertEqual((root / 'memories/USER.md').read_text(), 'Existing preferences\n')
        self.assertEqual((root / 'state.db').read_bytes(), b'existing conversation database')
        self.assertTrue((root / 'SOUL.md').read_text().startswith('My custom personality.\n'))
        self.assertEqual(next(root.glob('SOUL.md.backup-*')).read_text(), 'My custom personality.\n')
        self.run_configuration()
        self.assertEqual((root / 'SOUL.md').read_text().count('Conversation continuity:'), 1)

    def test_memory_initialization_uses_custom_home(self):
        custom = self.home / 'custom-hermes'
        with contextlib.redirect_stdout(io.StringIO()):
            configure(self.home, self.models, self.models[0], hermes_home=custom)
        self.assertIn(str(custom), (custom / 'memories/MEMORY.md').read_text())
        self.assertIn('previous conversations', (custom / 'memories/USER.md').read_text())
        self.assertIn('session_search', (custom / 'SOUL.md').read_text())
        self.assertEqual((custom / 'memories/USER.md').stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.home / '.hermes').exists())

    def test_existing_pi_configuration_is_untouched(self):
        path = self.home / '.pi/agent/settings.json'
        path.parent.mkdir(parents=True)
        path.write_text('{not valid json')
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        existing = {'models': ['previous:model'], 'custom': True}
        self.write('.ollama/config.json', {'integrations': {'pi': existing}})
        self.run_configuration()
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        self.assertEqual(list(path.parent.iterdir()), [path])
        self.assertEqual(self.read('.ollama/config.json')['integrations']['pi'], existing)

    def test_claude_configuration_is_not_created(self):
        self.run_configuration()
        self.assertFalse((self.home / '.claude').exists())
        self.assertEqual(self.read('.ollama/config.json')['integrations'], {
            'hermes': {'models': self.models},
        })

    def test_existing_claude_configuration_is_untouched(self):
        path = self.home / '.claude/settings.json'
        path.parent.mkdir()
        # Even invalid Claude JSON must not prevent configuring Hermes.
        path.write_text('{not valid json')
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        existing = {'models': ['previous:model'], 'custom': True}
        self.write('.ollama/config.json', {'integrations': {'claude': existing}})
        self.run_configuration()
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        self.assertEqual(list(path.parent.iterdir()), [path])
        self.assertEqual(self.read('.ollama/config.json')['integrations']['claude'], existing)
        self.assertEqual(self.read('.ollama/config.json')['integrations']['hermes']['models'], self.models)

    def test_hermes_configuration_preserves_settings_and_backs_up(self):
        original = {'model': {'default': 'old', 'provider': 'openrouter',
                              'api_key': 'old-secret', 'api_mode': 'anthropic_messages', 'custom': True},
                    'terminal': {'backend': 'docker'},
                    'providers': {'other': {'api_key': 'keep-me'}}}
        path = self.home / '.hermes/config.yaml'
        path.parent.mkdir()
        path.write_text(yaml.safe_dump(original))
        self.run_configuration()
        hermes = self.read('.hermes/config.yaml')
        self.assertEqual(hermes['terminal'], original['terminal'])
        self.assertEqual(hermes['providers'], original['providers'])
        self.assertEqual(hermes['model'], {
            'default': self.models[0], 'provider': 'custom', 'custom': True,
            'base_url': 'http://127.0.0.1:11434/v1', 'api_key': 'ollama',
            'api_mode': 'chat_completions', 'context_length': 32768})
        backups = list(path.parent.glob('config.yaml.backup-*'))
        self.assertEqual(yaml.safe_load(backups[0].read_text()), original)
        self.run_configuration(['example/new:latest'])
        self.assertEqual(self.read('.hermes/config.yaml')['model']['default'],
                         'example/new:latest')

    def test_yaml_alias_does_not_change_auxiliary_provider(self):
        path = self.home / '.hermes/config.yaml'
        path.parent.mkdir()
        path.write_text('model: &shared\n  default: old-model\n  provider: openrouter\n'
                        'auxiliary:\n  compression: *shared\n')
        original = yaml.safe_load(path.read_text())
        self.run_configuration()
        result = self.read('.hermes/config.yaml')
        self.assertEqual(result['auxiliary'], original['auxiliary'])
        self.assertEqual(result['model']['provider'], 'custom')
        self.assertEqual(result['model']['context_length'], 32768)
        self.run_configuration()
        self.assertEqual(self.read('.hermes/config.yaml'), result)

    def test_stale_context_is_replaced_without_changing_compression(self):
        compression = {'enabled': True, 'threshold': 0.5, 'protect_last_n': 20}
        self.write('.hermes/config.yaml', {
            'model': {'context_length': 262144}, 'compression': compression})
        for context in (65536, 32768):
            with self.subTest(context=context), contextlib.redirect_stdout(io.StringIO()):
                configure(self.home, self.models, self.models[0], context)
                config = self.read('.hermes/config.yaml')
                self.assertEqual(config['model']['context_length'], context)
                self.assertEqual(config['compression'], compression)

    def test_bad_hermes_yaml_fails_before_any_writes(self):
        path = self.home / '.hermes/config.yaml'
        path.parent.mkdir()
        path.write_text('model: [broken')
        with self.assertRaises(yaml.YAMLError):
            self.run_configuration()
        self.assertFalse((self.home / '.ollama').exists())
        self.assertFalse((self.home / '.bashrc').exists())
        self.assertFalse(list(self.home.rglob('*.backup-*')))

    def test_cline_configuration_is_untouched(self):
        path = self.home / '.cline/data/settings/providers.json'
        path.parent.mkdir(parents=True)
        path.write_text('{invalid json')
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        self.write('.ollama/config.json', {'integrations': {'cline': {'custom': True}}})
        self.run_configuration()
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        self.assertEqual(self.read('.ollama/config.json')['integrations']['cline'],
                         {'custom': True})

    def test_custom_home_context_and_legacy_model(self):
        custom = self.home / 'custom-hermes'
        custom.mkdir()
        (custom / 'config.yaml').write_text('model: old-model\n')
        with contextlib.redirect_stdout(io.StringIO()):
            configure(self.home, self.models, self.models[0], 131072, custom)
        model = self.read('custom-hermes/config.yaml')['model']
        self.assertEqual(model['context_length'], 131072)
        self.assertEqual(model['default'], self.models[0])
        self.assertFalse((self.home / '.hermes').exists())

    def test_preflight_makes_no_writes(self):
        configure(self.home, self.models, self.models[0], check_only=True)
        self.assertFalse(list(self.home.iterdir()))

    def test_white_theme_install_preserves_display_and_backs_up_skin(self):
        custom = self.home / 'custom-hermes'
        self.write('custom-hermes/config.yaml', {
            'display': {'skin': 'default', 'compact': True}})
        self.write('custom-hermes/skins/white.yaml', {'name': 'previous'})
        with contextlib.redirect_stdout(io.StringIO()):
            configure(self.home, self.models, self.models[0], hermes_home=custom)
        self.assertEqual(self.read('custom-hermes/config.yaml')['display'],
                         {'skin': 'white', 'compact': True})
        skin = self.read('custom-hermes/skins/white.yaml')
        self.assertEqual(skin['name'], 'white')
        for key in ('banner_logo', 'banner_hero'):
            self.assertIn('#FFFFFF', skin[key])
            self.assertNotRegex(skin[key], r'#(?!FFFFFF)[0-9A-Fa-f]{6}')
        backup = next((custom / 'skins').glob('white.yaml.backup-*'))
        self.assertEqual(yaml.safe_load(backup.read_text()), {'name': 'previous'})
        self.assertFalse((self.home / '.hermes').exists())

    def test_late_symlink_fails_without_partial_writes(self):
        target = self.home / 'original'
        target.write_text('# original\n')
        (self.home / '.bashrc').symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.run_configuration()
        self.assertFalse((self.home / '.ollama').exists())
        self.assertFalse((self.home / '.hermes').exists())
        self.assertEqual(target.read_text(), '# original\n')

    def test_invalid_nested_structures(self):
        for bad in ({'integrations': []}, {'integrations': {'hermes': None}}):
            self.write('.ollama/config.json', bad)
            with self.assertRaisesRegex(ValueError, 'must be an object'):
                self.run_configuration()
            self.assertFalse((self.home / '.hermes').exists())
        (self.home / '.ollama/config.json').unlink()
        for bad in ([], {'model': []}, {'display': []}, {'memory': []}):
            self.write('.hermes/config.yaml', bad)
            with self.assertRaises(ValueError):
                self.run_configuration()
            self.assertFalse((self.home / '.ollama/config.json').exists())

    def test_file_modes_are_preserved(self):
        self.run_configuration()
        path = self.home / '.hermes/config.yaml'
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.chmod(0o640)
        self.run_configuration(['changed:model'])
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.assertEqual(next(path.parent.glob('*.backup-*')).stat().st_mode & 0o777, 0o640)

    def test_second_run_changes_nothing(self):
        self.run_configuration()
        before = {str(p): (p.read_bytes(), p.stat().st_mtime_ns)
                  for p in self.home.rglob('*') if p.is_file()}
        self.run_configuration()
        after = {str(p): (p.read_bytes(), p.stat().st_mtime_ns)
                 for p in self.home.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_invalid_model_lists_are_rejected(self):
        for models, default in [(['a', 'a'], 'a'), ([], 'a'), (['a'], 'b')]:
            with self.assertRaises(ValueError):
                configure(self.home, models, default)
        self.assertFalse(list(self.home.iterdir()))

    def test_default_model_is_first_in_launcher(self):
        with contextlib.redirect_stdout(io.StringIO()):
            configure(self.home, self.models, self.models[1])
        self.assertEqual(self.read('.ollama/config.json')['integrations']['hermes']['models'],
                         [self.models[1], self.models[0], self.models[2]])
        self.assertEqual(self.read('.hermes/config.yaml')['model']['default'], self.models[1])

    def test_new_login_profile_preserves_bash_login_precedence(self):
        (self.home / '.bash_login').write_text('export LOGIN_MARKER=bash_login\n')
        (self.home / '.profile').write_text('export LOGIN_MARKER=profile\n')
        self.run_configuration()
        result = subprocess.run(
            ['bash', '--noprofile', '--norc', '-c',
             '. "$HOME/.bash_profile"; printf "%s" "$LOGIN_MARKER"'],
            env={'HOME': str(self.home), 'PATH': '/usr/bin:/bin'},
            capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout, 'bash_login')

    def test_opencode_configuration_and_skills_deployed(self):
        self.write('.config/opencode/opencode.json', {
            'custom_flag': True,
            'agents': {
                'build': {'mode': 'primary'},
                'compaction': {'temperature': 0.2},
            },
        })
        self.write('.config/opencode/cli.json', {'plugins': ['custom-plugin'], 'extra': 1})
        self.run_configuration()
        oc = json.loads((self.home / '.config/opencode/opencode.json').read_text())
        self.assertTrue(oc['custom_flag'])
        self.assertEqual(oc['default_agent'], 'local-ai')
        self.assertEqual(oc['model'], 'llama-cpp/muse-glimmer-1.5-30b-abliterated')
        self.assertEqual(oc['small_model'], 'llama-cpp/muse-glimmer-1.5-30b-abliterated')
        self.assertEqual(oc['compaction'], {'auto': True, 'buffer': 8192, 'keep': {'tokens': 10000}, 'background': True})
        self.assertEqual(oc['agents'], {
            'build': {'mode': 'primary'},
            'compaction': {
                'temperature': 0.2,
                'model': 'llama-cpp/muse-glimmer-1.5-30b-abliterated',
            },
        })
        self.assertEqual(set(oc['mcp']['servers']), set())
        self.assertIn('openuncensored', oc['provider'])
        for m in self.models:
            self.assertTrue(oc['provider']['ollama']['models'][m]['tool_call'])
            self.assertEqual(oc['provider']['ollama']['models'][m]['limit'], {'context': 32768, 'output': 16384})
        cli = json.loads((self.home / '.config/opencode/cli.json').read_text())
        self.assertEqual(cli['theme'], {'name': 'system'})
        self.assertTrue(cli['animations'])
        self.assertEqual(cli['session'], {'sidebar': 'hide'})
        self.assertEqual(cli['extra'], 1)
        self.assertEqual(cli['plugins'], ['custom-plugin', '@rashidrazak/opencode-status-line'])
        self.assertTrue((self.home / '.config/opencode/skills/python-development/SKILL.md').is_file())
        self.assertFalse((self.home / '.config/opencode/service.json').exists())
        self.assertFalse((self.home / '.config/opencode/AGENTS.md').exists())
        self.assertTrue(list((self.home / '.config/opencode').glob('opencode.json.backup-*')))

    def test_local_ai_agent_deployed_from_bundle_and_idempotent(self):
        source = Path(__file__).parent / 'opencode/agents/local-ai.md'
        destination = self.home / '.config/opencode/agents/local-ai.md'
        self.assertTrue(source.is_file(), 'the setup bundle must include its OpenCode agent')
        unrelated = self.home / '.config/opencode/agents/reviewer.md'
        unrelated.parent.mkdir(parents=True)
        unrelated.write_text('User-owned reviewer agent\n')

        self.run_configuration()

        self.assertEqual(unrelated.read_text(), 'User-owned reviewer agent\n')
        self.assertEqual(destination.read_text(), source.read_text())
        frontmatter = destination.read_text().split('---', 2)[1]
        agent = yaml.safe_load(frontmatter)
        self.assertEqual(agent['mode'], 'primary')
        self.assertEqual(agent['model'], 'llama-cpp/muse-glimmer-1.5-30b-abliterated')
        self.assertTrue(any(
            rule.get('action') == 'subagent' and rule.get('effect') == 'deny'
            for rule in agent['permissions']))
        self.assertIn('Rust', destination.read_text())
        first_backups = sorted(str(p) for p in destination.parent.glob('local-ai.md.backup-*'))

        self.run_configuration()

        self.assertEqual(destination.read_text(), source.read_text())
        self.assertEqual(sorted(str(p) for p in destination.parent.glob('local-ai.md.backup-*')),
                         first_backups)

    def test_local_ai_ordered_permissions(self):
        self.run_configuration()
        text = (self.home / '.config/opencode/agents/local-ai.md').read_text()
        rules = yaml.safe_load(text.split('---', 2)[1])['permissions']
        # Exercise the subset of V2 wildcard syntax used in this bundle.
        import re
        def effect(action, value):
            for rule in reversed(rules):
                pattern = re.escape(rule['resource']).replace(r'\*', '.*')
                if rule['action'] == action and re.fullmatch(pattern, value):
                    return rule['effect']
        for cmd in ('git status --short', 'cargo check -j 4', 'cargo test -p core'):
            self.assertEqual(effect('shell', cmd), 'allow')
        for cmd in ('rm file', 'git reset --hard', 'cargo clean', 'python script.py', 'mv a b'):
            self.assertEqual(effect('shell', cmd), 'ask')
        self.assertEqual(effect('external_directory', '/tmp/*'), 'ask')
        self.assertEqual(effect('edit', 'src/main.rs'), 'allow')
        for path in ('/tmp/file', '../other/lib.rs'):
            self.assertEqual(effect('edit', path), 'deny')
        self.assertEqual(effect('subagent', 'explore'), 'deny')

    def test_user_configuration_survives_setup(self):
        self.write('.config/opencode/opencode.json', {
            'mcp': {'servers': {'local': {'enabled': False}}},
            'compaction': {'background': False, 'keep': {'custom': 1}},
        })
        self.write('.config/opencode/cli.json', {'session': {'permissions': 'prompt'}})
        self.run_configuration()
        cfg = self.read('.config/opencode/opencode.json')
        self.assertIn('local', cfg['mcp']['servers'])
        self.assertFalse(cfg['compaction']['background'])
        self.assertEqual(cfg['compaction']['keep']['custom'], 1)
        self.assertEqual(self.read('.config/opencode/cli.json')['session']['permissions'], 'prompt')

    def test_llama_server_sc117_configuration(self):
        llama_server = {
            'model': 'qwen4-35b-a3b-abliterated',
            'model_name': 'Qwen4-35B-A3B Abliterated (SC117 IQ3_XXS)',
            'model_path': str(self.home / 'models/qwen4-sc117-iq3xxs/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00001-of-00002.gguf'),
            'base_url': 'http://127.0.0.1:8080/v1',
            'port': 8080,
            'api_key': 'local-llama',
            'idle_seconds': 300,
            'ubatch_size': 1024,
            'fit_target_mib': 1024,
            'kv_cache_type': 'q4_0',
            'device': 'Vulkan0',
            'gpu_uuid': 'GPU-4f3288ca66e47853',
            'is_default': True,
            'opencode_default': 'muse-glimmer-1.5-30b-abliterated',
            'extra_models': [{
                'model': 'muse-glimmer-1.5-30b-abliterated',
                'model_name': 'Muse Glimmer 1.5 30B Abliterated (i1-Q3_K_M + DFlash)',
                'model_path': str(self.home / 'models/muse-glimmer-1.5-30b-abliterated/Muse-Glimmer-1.5-30B-abliterated.i1-Q3_K_M.gguf'),
                'model_draft_path': str(self.home / 'models/muse-glimmer-1.5-30b-abliterated/dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf'),
                'spec_draft_n_max': 3,
                'ubatch_size': 512,
                'context': 65536,
            }],
        }
        configure(self.home, [], '', context=65536, llama_server=llama_server)
        oc = json.loads((self.home / '.config/opencode/opencode.json').read_text())
        self.assertEqual(oc['model'], 'llama-cpp/muse-glimmer-1.5-30b-abliterated')
        self.assertEqual(oc['small_model'], 'llama-cpp/muse-glimmer-1.5-30b-abliterated')
        self.assertEqual(
            oc['provider']['llama-cpp']['models']['qwen4-35b-a3b-abliterated']['name'],
            'Qwen4-35B-A3B Abliterated (SC117 IQ3_XXS)',
        )
        self.assertEqual(
            oc['provider']['llama-cpp']['models']['muse-glimmer-1.5-30b-abliterated']['name'],
            'Muse Glimmer 1.5 30B Abliterated (i1-Q3_K_M + DFlash)',
        )
        self.assertEqual(
            oc['provider']['llama-cpp']['models']['muse-glimmer-1.5-30b-abliterated']['limit'],
            {'context': 65536, 'output': 16384},
        )
        self.assertNotIn('gemma-4-26b-a4b-abliterated', oc['provider']['llama-cpp']['models'])
        hermes = self.read('.hermes/config.yaml')
        self.assertEqual(hermes['model']['default'], 'qwen4-35b-a3b-abliterated')
        self.assertEqual(hermes['model']['base_url'], 'http://127.0.0.1:8080/v1')
        preset_text = (self.home / '.config/llama-server/qwen4-preset.ini').read_text()
        self.assertIn('[qwen4-35b-a3b-abliterated]', preset_text)
        self.assertNotIn('[gemma-4-26b-a4b-abliterated]', preset_text)
        self.assertIn('device = Vulkan0', preset_text)
        self.assertIn('fit-target = 1024', preset_text)
        self.assertIn('threads = 8', preset_text)
        self.assertIn('ctx-size = 65536', preset_text.split('[muse-glimmer-1.5-30b-abliterated]', 1)[1])
        self.assertIn('reasoning-budget = 1536', preset_text)
        self.assertIn('reasoning-preserve = false', preset_text)
        self.assertIn('cache-type-k = q4_0', preset_text)
        self.assertIn('cache-type-v = q4_0', preset_text)
        self.assertIn('ubatch-size = 512', preset_text)
        self.assertIn('cache-ram = 8192', preset_text)
        self.assertIn('[muse-glimmer-1.5-30b-abliterated]', preset_text)
        self.assertIn('model-draft = ' + str(self.home / 'models/muse-glimmer-1.5-30b-abliterated/dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf'), preset_text)
        self.assertIn('spec-type = draft-dflash', preset_text)
        self.assertIn('spec-draft-n-max = 3', preset_text)
        self.assertIn('cache-type-k = q8_0', preset_text)
        self.assertIn('cache-type-v = q8_0', preset_text)
        self.assertIn('ubatch-size = 1024', preset_text)
        self.assertIn('reasoning-effort = high', preset_text)
        self.assertIn('reasoning-budget = 4096', preset_text)
        self.assertIn('top-k = 64', preset_text)
        service_text = (self.home / '.config/systemd/user/qwen4-llama.service').read_text()
        self.assertIn('SC117 Qwen4-35B-A3B Abliterated', service_text)
        self.assertIn('Unloading idle model', (self.home / '.local/bin/qwen4-llama-router').read_text())
        self.assertIn('SC117 Qwen4-35B-A3B Abliterated', (self.home / '.config/systemd/user/qwen4-llama.service').read_text())
        self.assertIn('function qwen4', (self.home / '.config/fish/functions/qwen4.fish').read_text())

    def test_unknown_opencode_llama_default_is_rejected(self):
        llama_server = {
            'model': 'qwen4-35b-a3b-abliterated',
            'model_name': 'Qwen4-35B-A3B Abliterated (SC117 IQ3_XXS)',
            'model_path': str(self.home / 'qwen4.gguf'),
            'base_url': 'http://127.0.0.1:8080/v1',
            'port': 8080,
            'api_key': 'local-llama',
            'idle_seconds': 900,
            'fit_target_mib': 1024,
            'kv_cache_type': 'q4_0',
            'device': 'Vulkan0',
            'gpu_uuid': '',
            'is_default': True,
            'opencode_default': 'missing-model',
        }
        with self.assertRaises(ValueError):
            configure(self.home, [], '', context=32768, llama_server=llama_server)
        self.assertFalse((self.home / '.hermes').exists())

    def test_openuncensored_api_key_saved_with_0600_mode(self):
        self.run_configuration()
        self.assertFalse((self.home / '.config/local-model-setup/secrets.sh').exists())
        self.assertFalse((self.home / '.config/fish/conf.d/local-model-setup-secrets.fish').exists())
        self.assertIn('secrets.sh', (self.home / '.config/local-model-setup/path.sh').read_text())

        configure(self.home, self.models, self.models[0], context=65536, openuncensored_api_key="sk-test'key")
        bash_secrets = self.home / '.config/local-model-setup/secrets.sh'
        fish_secrets = self.home / '.config/fish/conf.d/local-model-setup-secrets.fish'
        self.assertTrue(bash_secrets.is_file())
        self.assertTrue(fish_secrets.is_file())
        self.assertEqual(bash_secrets.stat().st_mode & 0o777, 0o600)
        self.assertEqual(fish_secrets.stat().st_mode & 0o777, 0o600)
        self.assertIn('export OPENUNCENSORED_API_KEY=', bash_secrets.read_text())
        self.assertIn("set -gx OPENUNCENSORED_API_KEY 'sk-test\\'key'", fish_secrets.read_text())

    def test_bad_opencode_json_fails_before_any_writes(self):
        path = self.home / '.config/opencode/opencode.json'
        path.parent.mkdir(parents=True)
        path.write_text('{broken json')
        with self.assertRaises(json.JSONDecodeError):
            self.run_configuration()
        self.assertFalse((self.home / '.hermes').exists())
        self.assertFalse((self.home / '.ollama').exists())

    def test_new_login_profile_preserves_profile_loading(self):
        (self.home / '.profile').write_text('# existing profile\n')
        self.run_configuration()
        profile = (self.home / '.bash_profile').read_text()
        self.assertIn('. "$HOME/.profile"', profile)
        self.assertIn('. "$HOME/.bashrc"', profile)
        self.assertIn('fish_add_path', (self.home / '.config/fish/conf.d/local-model-setup.fish').read_text())



if __name__ == '__main__':
    unittest.main()

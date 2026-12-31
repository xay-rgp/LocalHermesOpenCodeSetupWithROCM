#!/usr/bin/env python3
"""Merge local-model configuration into Hermes and OpenCode; preserve unrelated settings."""
import argparse
import datetime
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import tempfile
import urllib.request
import urllib.error

try:
    import yaml
except ImportError:
    raise SystemExit('PyYAML is required. Install python-yaml on Arch before configuring.')


def read_json(path):
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError(f'{path} must contain a JSON object')
    return data


def save(path, text, default_mode=0o600):
    """Back up changed files, then replace atomically; unchanged files stay alone."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError(f'Refusing to replace symlink {path}; edit its target manually')
    if path.exists() and path.read_text() == text:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else default_mode
    if path.exists():
        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        shutil.copy2(path, path.with_name(path.name + '.backup-' + stamp))
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as output:
            output.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print(f'Updated {path}')


CONTINUITY_INSTRUCTIONS = '''Conversation continuity:
- Proactively use the memory tool to save durable user preferences, project facts, decisions, and useful outcomes. Save concise entries as they become clear; do not wait for the user to say "remember". Never save passwords, tokens, or other secrets.
- When the user refers to earlier conversations or ongoing work, use session_search to retrieve relevant past messages before answering. If the topic is unclear, browse recent sessions first. Do not claim you cannot remember until you have checked saved memory and session history.
- Only say a fact was saved after the memory tool confirms success. Keep memories compact and current, and distinguish retrieved facts from guesses.
'''


def memory_files(hermes_home):
    """Prepare continuity instructions and empty stores without replacing memories."""
    soul = hermes_home / 'SOUL.md'
    existing = soul.read_text() if soul.exists() else ''
    pending = {}
    if CONTINUITY_INSTRUCTIONS.strip() not in existing:
        pending[soul] = existing.rstrip() + ('\n\n' if existing.strip() else '') + CONTINUITY_INSTRUCTIONS
    for name in ('USER.md', 'MEMORY.md'):
        path = hermes_home / 'memories' / name
        if path.is_symlink():
            raise ValueError(f'Refusing to replace symlink {path}; edit its target manually')
        if path.exists() and not path.is_file():
            raise ValueError(f'{path} must be a regular file')
        if not path.exists():
            pending[path] = ''
    return pending


RADIANCE_MODEL = 'radiance/muse15'


def radiance_enabled(home):
    if not (home / '.config/systemd/user/radiance-muse.service').is_file():
        return False
    if 'RADIANCE_DEFAULT' in os.environ:
        return os.environ['RADIANCE_DEFAULT'] == '1'
    # Agent-only deployment follows the installed profile without sourcing config.sh.
    return read_json(home / '.config/opencode/opencode.json').get('model') == RADIANCE_MODEL


QWEN_RAD = 'Qwen4-35B-A3B-SC117-Abliterated.rad'


def add_radiance_qwen(cfg):
    # Hermes still needs the original GGUF pair and router preset.
    legacy = cfg['provider'].get('llama-cpp', {}).get('models', {})
    legacy.pop('qwen4-35b-a3b-abliterated', None)
    models = cfg['provider']['radiance']['models']
    models['qwen4'] = {
        **models.get('qwen4', {}),
        'name': 'Qwen4 35B-A3B Abliterated SC117 (Radiance)',
        'tool_call': True, 'attachment': False,
        'modalities': {'input': ['text'], 'output': ['text']},
        'limit': {'context': 32768, 'output': 16384},
    }


def set_radiance(cfg, home):
    cfg['model'] = cfg['small_model'] = RADIANCE_MODEL
    cfg['default_agent'] = 'local-ai'
    cfg.setdefault('agents', {}).setdefault('compaction', {})['model'] = RADIANCE_MODEL
    provider = cfg.setdefault('provider', {}).setdefault('radiance', {})
    provider.update(npm='@ai-sdk/openai-compatible', name='Radiance (local AMD)')
    provider.setdefault('options', {}).update(baseURL='http://127.0.0.1:18893/v1', apiKey='local')
    provider.setdefault('models', {})['muse15'] = {
        'name': 'Muse Glimmer 1.5 30B Abliterated IQ3S GPTQ + DFlash2',
        'tool_call': True, 'attachment': False,
        'modalities': {'input': ['text'], 'output': ['text']},
        'limit': {'context': 65536, 'output': 16384},
    }
    root = home / 'AI/radiance-test'
    if (root / QWEN_RAD).is_file() and (root / 'opencode.yaml').is_file():
        fleet = yaml.safe_load((root / 'opencode.yaml').read_text())
        if fleet.get('models', {}).get('qwen4', {}).get('model') == QWEN_RAD:
            add_radiance_qwen(cfg)


def local_ai_agent(home):
    """Validate only the managed V2 profile. Never install neighboring files."""
    source = Path(__file__).resolve().parent / 'opencode/agents/local-ai.md'
    destination = home / '.config/opencode/agents/local-ai.md'
    for path in (source, source.parent, destination, destination.parent, destination.parent.parent):
        if path.is_symlink():
            raise ValueError(f'Refusing symlink in OpenCode agent path {path}')
    text = source.read_text(encoding='utf-8')
    header, marker, prompt = text.removeprefix('---\n').partition('\n---\n')
    if not text.startswith('---\n') or not marker or not prompt.strip():
        raise ValueError(f'{source}: expected YAML frontmatter and a prompt')
    agent = yaml.safe_load(header)
    if (not isinstance(agent, dict) or agent.get('mode') != 'primary'
            or agent.get('model') != 'llama-cpp/muse-glimmer-1.5-30b-abliterated'
            or agent.get('name', 'local-ai') != 'local-ai'):
        raise ValueError(f'{source}: expected the local-ai Muse primary agent')
    rules = agent.get('permissions')
    actions = {'*', 'read', 'glob', 'grep', 'edit', 'shell', 'skill', 'websearch',
               'webfetch', 'external_directory', 'subagent'}
    if not isinstance(rules, list) or not rules or any(
        not isinstance(rule, dict) or rule.get('action') not in actions
        or not isinstance(rule.get('resource'), str) or not rule['resource'].strip()
        or rule.get('effect') not in ('allow', 'deny', 'ask') for rule in rules
    ):
        raise ValueError(f'{source}: invalid local-ai permission rules')
    if radiance_enabled(home):
        text = text.replace('model: ' + agent['model'], 'model: ' + RADIANCE_MODEL, 1)
    return destination, text


def merge_defaults(config, defaults):
    for key, value in defaults.items():
        if key not in config:
            config[key] = value
        elif isinstance(value, dict) and isinstance(config[key], dict):
            merge_defaults(config[key], value)


def opencode_files(home, ordered_models, context, llama_server=None):
    """Prepare OpenCode config, agents, CLI theme/plugins, and skills without touching secrets or memories."""
    template_dir = Path(__file__).resolve().parent / 'opencode'
    opencode_dir = home / '.config/opencode'
    pending = {}

    oc_path = opencode_dir / 'opencode.json'
    oc_template = read_json(template_dir / 'opencode.json')
    oc_cfg = read_json(oc_path)
    merge_defaults(oc_cfg, {k: oc_template[k] for k in ('compaction', 'mcp', 'tool_output') if k in oc_template})
    for key in ('$schema', 'model', 'small_model', 'default_agent', 'warming'):
        if key in oc_template:
            oc_cfg[key] = oc_template[key]
    template_agents = oc_template.get('agents', {})
    if not isinstance(template_agents, dict):
        raise ValueError(f'{template_dir / "opencode.json"}: agents must be an object')
    if template_agents:
        agents = oc_cfg.get('agents', {})
        if not isinstance(agents, dict):
            raise ValueError(f'{oc_path}: agents must be an object')
        agents = dict(agents)
        for name, agent_cfg in template_agents.items():
            if not isinstance(agent_cfg, dict):
                raise ValueError(f'{template_dir / "opencode.json"}: agents.{name} must be an object')
            existing_agent = agents.get(name, {})
            if not isinstance(existing_agent, dict):
                raise ValueError(f'{oc_path}: agents.{name} must be an object')
            agents[name] = {**existing_agent, **agent_cfg}
        oc_cfg['agents'] = agents
    provider = oc_cfg.get('provider', {})
    if not isinstance(provider, dict):
        raise ValueError(f'{oc_path}: provider must be an object')
    provider = dict(provider)
    template_providers = oc_template.get('provider', {})
    if isinstance(template_providers, dict):
        for p_name, p_cfg in template_providers.items():
            if p_name not in ('ollama', 'llama-cpp') and p_name not in provider:
                provider[p_name] = p_cfg
    ollama_provider = provider.get('ollama', {})
    if not isinstance(ollama_provider, dict):
        raise ValueError(f'{oc_path}: provider.ollama must be an object')
    ollama_provider = dict(ollama_provider)
    ollama_models = ollama_provider.get('models', {})
    if not isinstance(ollama_models, dict):
        raise ValueError(f'{oc_path}: provider.ollama.models must be an object')
    ollama_models = dict(ollama_models)
    default_output = min(16384, context)
    for name in ordered_models:
        existing_entry = ollama_models.get(name, {})
        if not isinstance(existing_entry, dict):
            existing_entry = {}
        existing_limit = existing_entry.get('limit', {})
        if not isinstance(existing_limit, dict):
            existing_limit = {}
        ollama_models[name] = {
            **existing_entry,
            'tool_call': True,
            'limit': {
                **existing_limit,
                'context': context,
                'output': existing_limit.get('output', default_output),
            },
        }
    ollama_provider['models'] = ollama_models
    provider['ollama'] = ollama_provider
    if llama_server and llama_server.get('model'):
        llama_model = llama_server['model']
        llama_provider = provider.get('llama-cpp', {})
        if not isinstance(llama_provider, dict):
            raise ValueError(f'{oc_path}: provider.llama-cpp must be an object')
        llama_provider = dict(llama_provider)
        llama_models = llama_provider.get('models', {})
        if not isinstance(llama_models, dict):
            raise ValueError(f'{oc_path}: provider.llama-cpp.models must be an object')
        llama_models = dict(llama_models)
        existing_llama = llama_models.get(llama_model, {})
        if not isinstance(existing_llama, dict):
            existing_llama = {}
        default_llama_name = llama_server.get('model_name') or existing_llama.get('name') or f'{llama_model} (local llama.cpp)'
        llama_models[llama_model] = {
            **existing_llama,
            'name': default_llama_name,
            'tool_call': True,
            'attachment': False,
            'modalities': {'input': ['text'], 'output': ['text']},
            'limit': {
                'context': context,
                'output': default_output,
            },
        }
        for extra in llama_server.get('extra_models', []):
            if not isinstance(extra, dict) or not extra.get('model'):
                continue
            extra_model = extra['model']
            existing_extra = llama_models.get(extra_model, {})
            if not isinstance(existing_extra, dict):
                existing_extra = {}
            extra_name = extra.get('model_name') or existing_extra.get('name') or f'{extra_model} (local llama.cpp)'
            llama_models[extra_model] = {
                **existing_extra,
                'name': extra_name,
                'tool_call': True,
                'attachment': False,
                'modalities': {'input': ['text'], 'output': ['text']},
                'limit': {
                    'context': int(extra.get('context', context)),
                    'output': min(16384, int(extra.get('context', context))),
                },
            }
        llama_provider.update({
            'npm': '@ai-sdk/openai-compatible',
            'name': llama_provider.get('name', 'llama.cpp (local)'),
            'options': {
                **(llama_provider.get('options') if isinstance(llama_provider.get('options'), dict) else {}),
                'baseURL': llama_server['base_url'],
                'apiKey': llama_server['api_key'],
            },
            'models': llama_models,
        })
        provider['llama-cpp'] = llama_provider
        if llama_server.get('is_default'):
            opencode_default = llama_server.get('opencode_default') or llama_model
            if opencode_default not in llama_models:
                raise ValueError(
                    f'OpenCode default llama-server model {opencode_default!r} is not configured')
            oc_cfg['model'] = f'llama-cpp/{opencode_default}'
            # Use the same model for small tasks: the one-model router would
            # otherwise evict and reload between the two presets on every call.
            oc_cfg['small_model'] = oc_cfg['model']
    oc_cfg['provider'] = provider
    if radiance_enabled(home):
        set_radiance(oc_cfg, home)
    pending[oc_path] = json.dumps(oc_cfg, indent=2) + '\n'

    cli_path = opencode_dir / 'cli.json'
    cli_template = read_json(template_dir / 'cli.json')
    cli_cfg = read_json(cli_path)
    merge_defaults(cli_cfg, {'session': cli_template.get('session', {})})
    for key in ('$schema', 'theme', 'animations'):
        if key in cli_template:
            cli_cfg[key] = cli_template[key]
    existing_plugins = cli_cfg.get('plugins', [])
    if not isinstance(existing_plugins, list):
        raise ValueError(f'{cli_path}: plugins must be a list')
    template_plugins = cli_template.get('plugins', [])
    cli_cfg['plugins'] = list(dict.fromkeys(list(existing_plugins) + list(template_plugins)))
    pending[cli_path] = json.dumps(cli_cfg, indent=2) + '\n'

    skills_src = template_dir / 'skills'
    if skills_src.is_dir():
        for src in sorted(skills_src.rglob('*')):
            if src.is_file():
                rel = src.relative_to(skills_src)
                pending[opencode_dir / 'skills' / rel] = src.read_text(encoding='utf-8')

    path, text = local_ai_agent(home)
    pending[path] = text
    return pending


def configure(home, models, default, context=32768, hermes_home=None, check_only=False, llama_server=None, openuncensored_api_key=None):
    llama_is_default = bool(llama_server and llama_server.get('model') and llama_server.get('is_default'))
    if len(set(models)) != len(models):
        raise ValueError('Models must be unique and include the default')
    if models:
        if default and default not in models:
            raise ValueError('Models must be unique and include the default')
        if not default and not llama_is_default:
            raise ValueError('Models must be unique and include the default')
    elif default or not llama_is_default:
        raise ValueError('Models must be unique and include the default')
    if context <= 0:
        raise ValueError('Context length must be positive')
    hermes_home = hermes_home if hermes_home is not None else home / '.hermes'
    ollama_path = home / '.ollama/config.json'
    hermes_path = hermes_home / 'config.yaml'
    # Parse and validate both files before making any writes.
    ollama = read_json(ollama_path)
    hermes = yaml.safe_load(hermes_path.read_text()) if hermes_path.exists() else {}
    if hermes is None:
        hermes = {}
    if not isinstance(hermes, dict):
        raise ValueError(f'{hermes_path} must contain a YAML mapping')
    model = hermes.get('model', {})
    # Hermes also accepts a bare model name in older configurations.
    if isinstance(model, str):
        model = {'default': model}
    if not isinstance(model, dict):
        raise ValueError(f'{hermes_path}: model must be a mapping or string')
    # YAML aliases can share this mapping with auxiliary/provider settings.
    model = dict(model)
    ollama_base_url = 'http://127.0.0.1:11434/v1'
    if llama_server and llama_server.get('model') and llama_server.get('is_default'):
        model.update({'default': llama_server['model'], 'provider': 'custom',
                      'base_url': llama_server['base_url'],
                      'api_key': llama_server['api_key'], 'api_mode': 'chat_completions',
                      'context_length': context})
    else:
        model.update({'default': default, 'provider': 'custom',
                      'base_url': ollama_base_url,
                      'api_key': 'ollama', 'api_mode': 'chat_completions',
                      'context_length': context})
    hermes['model'] = model
    display = hermes.get('display', {})
    if not isinstance(display, dict):
        raise ValueError(f'{hermes_path}: display must be a mapping')
    hermes['display'] = {**display, 'skin': 'white'}
    memory = hermes.get('memory', {})
    if not isinstance(memory, dict):
        raise ValueError(f'{hermes_path}: memory must be a mapping')
    hermes['memory'] = {**memory, 'memory_enabled': True, 'user_profile_enabled': True}
    white_skin = (Path(__file__).resolve().parent / 'skins/white.yaml').read_text()
    integrations = ollama.setdefault('integrations', {})
    if not isinstance(integrations, dict):
        raise ValueError(f'{ollama_path}: integrations must be an object')
    if not isinstance(integrations.get('hermes', {}), dict):
        raise ValueError(f'{ollama_path}: integrations.hermes must be an object')
    ordered = ([default] + [name for name in models if name != default]) if default else list(models)
    integrations.setdefault('hermes', {})['models'] = ordered
    providers = hermes.get('custom_providers', [])
    if not isinstance(providers, list) or any(not isinstance(p, dict) for p in providers):
        raise ValueError(f'{hermes_path}: custom_providers must be a list of mappings')
    providers = [dict(p) for p in providers]
    if ordered:
        local = next((p for p in providers if p.get('name') == 'Local Ollama'
                      and p.get('base_url', '').rstrip('/') == ollama_base_url), None)
        if local is None:
            local = {'name': 'Local Ollama'}
            providers.append(local)
        local.update({'base_url': ollama_base_url, 'api_key': 'ollama',
                      'api_mode': 'chat_completions', 'model': ordered[0],
                      'models': {name: {'context_length': context} for name in ordered}})
    if llama_server and llama_server.get('model'):
        llama_url = llama_server['base_url'].rstrip('/')
        llama_p = next((p for p in providers if p.get('name') == 'Local llama.cpp'
                        and p.get('base_url', '').rstrip('/') == llama_url), None)
        if llama_p is None:
            llama_p = {'name': 'Local llama.cpp'}
            providers.append(llama_p)
        llama_p.update({'base_url': llama_server['base_url'],
                        'api_key': llama_server['api_key'],
                        'api_mode': 'chat_completions',
                        'model': llama_server['model'],
                        'models': {llama_server['model']: {'context_length': context}}})
    hermes['custom_providers'] = providers
    pending = {hermes_home / 'skins/white.yaml': white_skin,
               ollama_path: json.dumps(ollama, indent=2) + '\n',
               hermes_path: yaml.safe_dump(hermes, sort_keys=False, allow_unicode=True)}
    pending.update(memory_files(hermes_home))
    pending.update(opencode_files(home, ordered, context, llama_server=llama_server))

    # Avoid global API environment exports; configure each agent explicitly.
    path_script = '''# Managed by LocalModelSetupScript. Bash login/interactive PATH.
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) export PATH="$HOME/.local/bin:$PATH" ;;
esac
[ ! -f "$HOME/.config/local-model-setup/secrets.sh" ] || . "$HOME/.config/local-model-setup/secrets.sh"
'''
    pending[home / '.config/local-model-setup/path.sh'] = path_script
    if openuncensored_api_key:
        fish_escaped = openuncensored_api_key.replace('\\', '\\\\').replace("'", "\\'")
        pending[home / '.config/local-model-setup/secrets.sh'] = (
            '# Managed by LocalModelSetupScript. Secrets (mode 0600).\n'
            f'export OPENUNCENSORED_API_KEY={shlex.quote(openuncensored_api_key)}\n'
        )
        pending[home / '.config/fish/conf.d/local-model-setup-secrets.fish'] = (
            '# Managed by LocalModelSetupScript. Secrets (mode 0600).\n'
            f"set -gx OPENUNCENSORED_API_KEY '{fish_escaped}'\n"
        )
    source_line = '[ ! -f "$HOME/.config/local-model-setup/path.sh" ] || . "$HOME/.config/local-model-setup/path.sh"'
    for name in ['.bashrc', '.bash_profile']:
        path = home / name
        existing = path.read_text() if path.exists() else ''
        # Preserve Bash's login-file precedence when introducing .bash_profile.
        if name == '.bash_profile' and not path.exists():
            existing = ('if [ -f "$HOME/.bash_login" ]; then\n'
                        '  . "$HOME/.bash_login"\n'
                        'elif [ -f "$HOME/.profile" ]; then\n'
                        '  . "$HOME/.profile"\n'
                        'fi\n')
            existing += '[ ! -f "$HOME/.bashrc" ] || . "$HOME/.bashrc"\n'
        if source_line not in existing.splitlines():
            pending[path] = existing.rstrip('\n') + '\n\n# Local model agents\n' + source_line + '\n'
    pending[home / '.config/fish/conf.d/local-model-setup.fish'] = (
         '# Managed by LocalModelSetupScript.\n'
         'fish_add_path --path "$HOME/.local/bin"\n')

    executable_paths = set()
    if llama_server and llama_server.get('model') and llama_server.get('model_path'):
        llama_model = llama_server['model']
        llama_port = str(llama_server.get('port', 8080))
        llama_idle = int(llama_server.get('idle_seconds', 60))
        llama_fit_target = int(llama_server.get('fit_target_mib', 1024))
        llama_kv_cache = llama_server.get('kv_cache_type', 'q4_0')
        llama_device = llama_server.get('device', '').strip()
        gpu_uuid = llama_server.get('gpu_uuid', '')
        if llama_model == 'qwen4-35b-a3b-abliterated':
            launcher = home / '.local/bin/opencode-qwen'
            pending[launcher] = (Path(__file__).resolve().parent / 'opencode/opencode-qwen').read_text()
            executable_paths.add(launcher)
        preset_path = home / '.config/llama-server/qwen4-preset.ini'
        router_path = home / '.local/bin/qwen4-llama-router'
        service_path = home / '.config/systemd/user/qwen4-llama.service'
        fish_fn_path = home / '.config/fish/functions/qwen4.fish'

        device_line = f'device = {llama_device}\n' if llama_device else ''
        qwen_ubatch = llama_server.get('ubatch_size', 512)
        if type(qwen_ubatch) is not int or qwen_ubatch < 1:
            raise ValueError('Qwen ubatch_size must be a positive integer')
        preset_blocks = [
            f'[{llama_model}]\n'
            'load-on-startup = false\n'
            f'model = {llama_server["model_path"]}\n'
            f'{device_line}'
            'fit = on\n'
            f'fit-target = {llama_fit_target}\n'
            'flash-attn = on\n'
            f'cache-type-k = {llama_kv_cache}\n'
            f'cache-type-v = {llama_kv_cache}\n'
            f'ctx-size = {context}\n'
            f'ubatch-size = {qwen_ubatch}\n'
            'cache-ram = 8192\n'
            'parallel = 1\n'
            'threads = 8\n'
            'jinja = true\n'
            'reasoning-budget = 1536\n'
            'reasoning-preserve = false\n'
            'spec-type = draft-mtp\n'
            'spec-draft-n-max = 2\n'
            'temp = 1.0\n'
            'top-p = 0.95\n'
            'top-k = 20\n'
            'min-p = 0\n'
        ]
        for extra in llama_server.get('extra_models', []):
            if not isinstance(extra, dict) or not extra.get('model') or not extra.get('model_path'):
                continue
            extra_model = extra['model']
            spec_draft_n_max = extra.get('spec_draft_n_max', 3)
            ubatch_size = extra.get('ubatch_size', 256)
            if not isinstance(spec_draft_n_max, int) or spec_draft_n_max < 1:
                raise ValueError(f'{extra_model}: spec_draft_n_max must be a positive integer')
            if not isinstance(ubatch_size, int) or ubatch_size < 1:
                raise ValueError(f'{extra_model}: ubatch_size must be a positive integer')
            draft_line = (f'model-draft = {extra["model_draft_path"]}\n'
                          if extra.get('model_draft_path') else '')
            preset_blocks.append(
                f'[{extra_model}]\n'
                'load-on-startup = false\n'
                f'model = {extra["model_path"]}\n'
                f'{draft_line}'
                'spec-type = draft-dflash\n'
                f'spec-draft-n-max = {spec_draft_n_max}\n'
                f'{device_line}'
                'fit = on\n'
                f'fit-target = {llama_fit_target}\n'
                'flash-attn = on\n'
                'cache-type-k = q8_0\n'
                'cache-type-v = q8_0\n'
                f'ctx-size = {int(extra.get("context", context))}\n'
                f'ubatch-size = {ubatch_size}\n'
                'cache-ram = 8192\n'
                'parallel = 1\n'
                'threads = 8\n'
                'jinja = true\n'
                'reasoning-effort = high\n'
                'reasoning-budget = 4096\n'
                'reasoning-preserve = false\n'
                'temp = 1.0\n'
                'top-p = 0.95\n'
                'top-k = 64\n'
                'min-p = 0\n'
            )
        pending[preset_path] = 'version = 1\n\n' + '\n'.join(preset_blocks)
        pending[router_path] = (
            '#!/usr/bin/env python3\n'
            '"""Run llama-server in router mode and unload idle models automatically to free VRAM."""\n'
            'import json\n'
            'import os\n'
            'import signal\n'
            'import subprocess\n'
            'import sys\n'
            'import threading\n'
            'import time\n'
            'import urllib.error\n'
            'import urllib.request\n\n'
            'HOST = os.environ.get("LLAMA_HOST", "127.0.0.1")\n'
            f'PORT = os.environ.get("LLAMA_PORT", "{llama_port}")\n'
            'PRESET = os.environ.get("LLAMA_PRESET", os.path.expanduser("~/.config/llama-server/qwen4-preset.ini"))\n'
            f'IDLE_SECONDS = int(os.environ.get("LLAMA_IDLE_SECONDS", "{llama_idle}"))\n'
            'LLAMA_BIN = os.environ.get("LLAMA_BIN", os.path.expanduser("~/.local/bin/llama-server"))\n'
            'BASE_URL = f"http://{HOST}:{PORT}"\n\n\n'
            'def http_json(path, payload=None, timeout=5):\n'
            '    data = json.dumps(payload).encode() if payload is not None else None\n'
            '    headers = {"Content-Type": "application/json"} if data is not None else {}\n'
            '    req = urllib.request.Request(f"{BASE_URL}{path}", data=data, headers=headers)\n'
            '    with urllib.request.urlopen(req, timeout=timeout) as resp:\n'
            '        return json.loads(resp.read())\n\n\n'
            'def idle_watcher(stop_event):\n'
            '    last_activity = {}\n'
            '    last_tokens = {}\n'
            '    while not stop_event.wait(10):\n'
            '        try:\n'
            '            models_resp = http_json("/models")\n'
            '        except Exception:\n'
            '            last_activity.clear()\n'
            '            last_tokens.clear()\n'
            '            continue\n'
            '        now = time.monotonic()\n'
            '        for entry in models_resp.get("data", []):\n'
            '            name = entry.get("id")\n'
            '            status = (entry.get("status") or {}).get("value")\n'
            '            if not name:\n'
            '                continue\n'
            '            if status != "loaded":\n'
            '                last_activity.pop(name, None)\n'
            '                last_tokens.pop(name, None)\n'
            '                continue\n'
            '            # Check slot activity and token counters via /slots on the loaded model\n'
            '            try:\n'
            '                slots = http_json(f"/slots?model={urllib.request.quote(name)}&autoload=false", timeout=3)\n'
            '                if not isinstance(slots, list) or not slots:\n'
            '                    last_activity[name] = now\n'
            '                    continue\n'
            '                busy = any(s.get("is_processing") is not False for s in slots)\n'
            '                token_sig = tuple((s.get("id"), s.get("id_task"), s.get("next_token")) for s in slots)\n'
            '            except Exception:\n'
            '                # Unknown activity must never trigger eviction.\n'
            '                last_activity[name] = now\n'
            '                continue\n'
            '            if name not in last_activity or busy or token_sig != last_tokens.get(name):\n'
            '                last_activity[name] = now\n'
            '                last_tokens[name] = token_sig\n'
            '            elif now - last_activity[name] >= IDLE_SECONDS:\n'
            '                try:\n'
            '                    print(f"[qwen4-llama-router] Unloading idle model \'{name}\' after {IDLE_SECONDS}s", flush=True)\n'
            '                    http_json("/models/unload", {"model": name}, timeout=15)\n'
            '                    last_activity.pop(name, None)\n'
            '                    last_tokens.pop(name, None)\n'
            '                except Exception as exc:\n'
            '                    print(f"[qwen4-llama-router] Failed to unload \'{name}\': {exc}", flush=True)\n\n\n'
            'def main():\n'
            '    cmd = [\n'
            '        LLAMA_BIN,\n'
            '        "--models-preset", PRESET,\n'
            '        "--models-max", "1",\n'
            '        "--models-autoload",\n'
            '        "--host", HOST,\n'
            '        "--port", PORT,\n'
            '    ]\n'
            '    proc = subprocess.Popen(cmd)\n'
            '    stop_event = threading.Event()\n\n'
            '    def handle_sig(signum, _frame):\n'
            '        stop_event.set()\n'
            '        if proc.poll() is None:\n'
            '            proc.terminate()\n\n'
            '    signal.signal(signal.SIGTERM, handle_sig)\n'
            '    signal.signal(signal.SIGINT, handle_sig)\n\n'
            '    watcher = threading.Thread(target=idle_watcher, args=(stop_event,), daemon=True)\n'
            '    watcher.start()\n'
            '    rc = proc.wait()\n'
            '    stop_event.set()\n'
            '    sys.exit(rc)\n\n\n'
            'if __name__ == "__main__":\n'
            '    main()\n'
        )
        executable_paths.add(router_path)
        env_gpu = f'Environment="ROCR_VISIBLE_DEVICES={gpu_uuid}"\n' if gpu_uuid else ''
        pending[service_path] = (
            '[Unit]\n'
            'Description=SC117 Qwen4-35B-A3B Abliterated (GSQ-RCO IQ3_XXS) via llama-server router (auto-unload on idle)\n'
            'After=network.target\n\n'
            '[Service]\n'
            'Type=simple\n'
            f'{env_gpu}'
            'Environment="LLAMA_HOST=127.0.0.1"\n'
            f'Environment="LLAMA_PORT={llama_port}"\n'
            f'Environment="LLAMA_PRESET={preset_path}"\n'
            f'Environment="LLAMA_IDLE_SECONDS={llama_idle}"\n'
            f'ExecStart={router_path}\n'
            'Restart=on-failure\n'
            'RestartSec=5\n\n'
            '[Install]\n'
            'WantedBy=default.target\n'
        )
        pending[fish_fn_path] = (
            'function qwen4 --description "Manage the local Qwen4 llama-server systemd user service"\n'
            '    set -l service qwen4-llama.service\n'
            '    switch "$argv[1]"\n'
            '        case start\n'
            f'            systemctl --user start $service\n            and echo "Started $service (http://127.0.0.1:{llama_port}/v1)"\n'
            '        case stop\n'
            '            systemctl --user stop $service\n            and echo "Stopped $service"\n'
            '        case restart\n'
            f'            systemctl --user restart $service\n            and echo "Restarted $service (http://127.0.0.1:{llama_port}/v1)"\n'
            '        case status\n'
            '            systemctl --user status $service --no-pager\n'
            '        case unload\n'
            f'            curl -sf -X POST http://127.0.0.1:{llama_port}/models/unload \\\n'
            '                -H \'Content-Type: application/json\' \\\n'
            f'                -d \'{{"model":"{llama_model}"}}\' >/dev/null\n'
            f'            and echo "Unloaded {llama_model} from VRAM (router still listening)"\n'
            '        case logs\n'
            '            if test (count $argv) -gt 1\n'
            '                journalctl --user -u $service $argv[2..-1]\n'
            '            else\n'
            '                journalctl --user -u $service -n 50 -f\n'
            '            end\n'
            '        case \'*\'\n'
            '            echo "Usage: qwen4 {start|stop|restart|status|unload|logs}"\n'
            '            return 1\n'
            '    end\n'
            'end\n'
        )

    # Validate the complete output set before touching any files.
    for path in pending:
        if path.is_symlink():
            raise ValueError(f'Refusing to replace symlink {path}; edit its target manually')
        if path.exists() and not path.is_file():
            raise ValueError(f'{path} must be a regular file')
        for parent in path.parents:
            if parent.exists() and not parent.is_dir():
                raise ValueError(f'{parent} must be a directory')
    if not check_only:
        for path, text in pending.items():
            save(path, text, default_mode=0o755 if path in executable_paths else 0o600)
        # Clear Hermes's cached Ollama /api/show probes so updated num_ctx takes effect immediately.
        probe_cache = hermes_home / 'cache/local_endpoint_probes.json'
        if probe_cache.is_file() and not probe_cache.is_symlink():
            probe_cache.unlink(missing_ok=True)


def installed_models():
    """Read the local server catalog; fall back to Arch's on-disk catalog."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open('http://127.0.0.1:11434/api/tags', timeout=5) as response:
            catalog = json.load(response)
        if not isinstance(catalog, dict) or not isinstance(catalog.get('models'), list):
            raise ValueError('Invalid Ollama model catalog')
        if any(not isinstance(m, dict) for m in catalog['models']):
            raise ValueError('Invalid Ollama model entry')
        return list(dict.fromkeys(
            m['name'] for m in catalog['models']
            if isinstance(m.get('name'), str) and m['name'].strip()
            and not m['name'].endswith(':cloud')
            and not m.get('remote_host') and not m.get('remote_model')))
    except (OSError, ValueError, urllib.error.URLError):
        roots = [Path(os.environ.get('OLLAMA_MODELS', '/var/lib/ollama')),
                 Path.home() / '.ollama/models']
        names = []
        for root in roots:
            manifests = root / 'manifests'
            for path in sorted(manifests.glob('*/*/*/*')):
                if not path.is_file():
                    continue
                registry, namespace, model, tag = path.relative_to(manifests).parts
                if tag == 'cloud':
                    continue
                name = ('' if namespace == 'library' else namespace + '/') + model + ':' + tag
                if registry != 'registry.ollama.ai':
                    name = registry + '/' + name
                names.append(name)
        return list(dict.fromkeys(names))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, required=True)
    parser.add_argument('--models', nargs='*', default=[])
    parser.add_argument('--default', default='')
    parser.add_argument('--context', type=int, default=32768)
    parser.add_argument('--hermes-home', type=Path)
    parser.add_argument('--discover-installed', action='store_true')
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--llama-server-model', default='')
    parser.add_argument('--llama-server-model-name', default='')
    parser.add_argument('--llama-server-model-path', default='')
    parser.add_argument('--llama-server-url', default='http://127.0.0.1:8080/v1')
    parser.add_argument('--llama-server-port', type=int, default=8080)
    parser.add_argument('--llama-server-api-key', default='local-llama')
    parser.add_argument('--llama-server-idle-seconds', type=int, default=60)
    parser.add_argument('--llama-server-fit-target', type=int, default=1024)
    parser.add_argument('--llama-server-kv-cache', default='q4_0')
    parser.add_argument('--llama-server-device', default='')
    parser.add_argument('--llama-server-muse-model', default='')
    parser.add_argument('--llama-server-muse-name', default='')
    parser.add_argument('--llama-server-muse-path', default='')
    parser.add_argument('--llama-server-muse-draft-path', default='')
    parser.add_argument('--llama-server-muse-spec-draft-n-max', type=int, default=3)
    parser.add_argument('--llama-server-qwen-ubatch-size', type=int, default=512)
    parser.add_argument('--llama-server-muse-ubatch-size', type=int, default=256)
    parser.add_argument('--llama-server-muse-context', type=int, default=65536)
    parser.add_argument('--llama-server-opencode-default', default='')
    parser.add_argument('--rocm-gpu-uuid', default='')
    parser.add_argument('--llama-server-default', action='store_true')
    parser.add_argument('--agent-only', action='store_true')
    parser.add_argument('--radiance-only', action='store_true')
    parser.add_argument('--verify-agent', action='store_true')
    args = parser.parse_args()
    if args.verify_agent:
        path, text = local_ai_agent(args.home)
        if path.read_text() != text:
            raise SystemExit('Installed local-ai agent differs from selected profile')
        return
    if args.radiance_only:
        if not radiance_enabled(args.home):
            raise SystemExit('Radiance service is missing or disabled')
        agent, text = local_ai_agent(args.home)
        path = args.home / '.config/opencode/opencode.json'
        cfg = read_json(path)
        set_radiance(cfg, args.home)
        if not args.check_only:
            save(path, json.dumps(cfg, indent=2) + '\n')
            save(agent, text)
            save(args.home / '.local/bin/opencode-qwen',
                 (Path(__file__).resolve().parent / 'opencode/opencode-qwen').read_text(),
                 default_mode=0o755)
        return
    if args.agent_only:
        path, text = local_ai_agent(args.home)
        if not args.check_only:
            save(path, text)
        return
    if args.discover_installed:
        args.models = list(dict.fromkeys(args.models + installed_models()))
    llama_server = None
    if args.llama_server_model:
        llama_server = {
            'model': args.llama_server_model,
            'model_name': args.llama_server_model_name,
            'model_path': args.llama_server_model_path,
            'base_url': args.llama_server_url,
            'port': args.llama_server_port,
            'api_key': args.llama_server_api_key,
            'idle_seconds': args.llama_server_idle_seconds,
            'ubatch_size': args.llama_server_qwen_ubatch_size,
            'fit_target_mib': args.llama_server_fit_target,
            'kv_cache_type': args.llama_server_kv_cache,
            'device': args.llama_server_device,
            'gpu_uuid': args.rocm_gpu_uuid,
            'is_default': args.llama_server_default,
            'opencode_default': args.llama_server_opencode_default,
        }
        if args.llama_server_muse_model:
            llama_server['extra_models'] = [{
                'model': args.llama_server_muse_model,
                'model_name': args.llama_server_muse_name,
                'model_path': args.llama_server_muse_path,
                'model_draft_path': args.llama_server_muse_draft_path,
                'spec_draft_n_max': args.llama_server_muse_spec_draft_n_max,
                'ubatch_size': args.llama_server_muse_ubatch_size,
                'context': args.llama_server_muse_context,
            }]
    openuncensored_key = os.environ.get('SETUP_OPENUNCENSORED_API_KEY', '').strip() or None
    configure(args.home, args.models, args.default, args.context, args.hermes_home, args.check_only,
              llama_server=llama_server, openuncensored_api_key=openuncensored_key)


if __name__ == '__main__':
    main()

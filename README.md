# Local model setup: Arch Linux + AMD ROCm

Installs and configures Ollama with ROCm, local `llama-server` (router mode with idle VRAM auto-unload), your configured local models, Hermes Agent, and OpenCode. Written for an Arch Linux x86_64 / AMD RX 9060 XT (16 GB VRAM) setup. It can also run on another Arch x86_64 machine with a supported AMD GPU; it is not an Ubuntu, NVIDIA, macOS, or Windows installer.

## Current default stack

- **Primary default model (Hermes & OpenCode):** `qwen4-35b-a3b-abliterated` — **Qwen4-35B-A3B Abliterated (SC117 GSQ-RCO IQ3_XXS)** served via local `llama-server` router (Vulkan `RADV GFX1200`, ~90–100 tok/s gen / ~1,100 tok/s prompt eval) at `http://127.0.0.1:8080/v1` (`device=Vulkan0`, `ctx-size=40960`, `ubatch-size=1024`, `cache-ram=16384`, `fit=on`, `fit-target=1024` MiB, `flash-attn=on`, `q4_0` KV cache, `spec-type=draft-mtp`, auto-unload after 300s idle).
- **Local Ollama models (`http://127.0.0.1:11434/v1`):** none by default (`MODELS=()` in `config.sh`; add Ollama models there whenever needed).
- **Ollama ROCm tuning:** `CONTEXT_LENGTH=40960`, `FLASH_ATTENTION=1`, `KV_CACHE_TYPE="q4_0"`, `KEEP_ALIVE="30m"`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `ROCM_GPU_UUID="GPU-4f3288ca66e47853"`, and discrete GPU power profile `GPU_POWER_PROFILE=5` (COMPUTE).
- **Hermes Agent:** `stable` channel, `white` skin (`skins/white.yaml`), persistent memory + `session_search` continuity instructions, `Local llama.cpp` (active default) and `Local Ollama` custom providers.
- **OpenCode:** `llama-cpp/qwen4-35b-a3b-abliterated` default model, `opencode/deepseek-v4.1-flash-free` small model, local `ollama` models, `openuncensored` provider (reads `OPENUNCENSORED_API_KEY` from environment), `compaction` (`buffer=12288`, `keep.tokens=6000`), context limit `40960`, `mcp` limited to the `playwright` server (`freefall` disabled), `cli.json` (`system` theme, `animations: true`, `session.sidebar: hide`, `@rashidrazak/opencode-status-line`), 7 core bundled `opencode/skills/`, and 8 upstream `OPENCODE_SKILLS` installed via `npx skills`.

## Run from Bash or Fish

```sh
bash /home/xay/LocalHermesOpenCodeSetupWithROCM/LocalHermesSetupWithROCM/setup.sh --dry-run
bash /home/xay/LocalHermesOpenCodeSetupWithROCM/LocalHermesSetupWithROCM/setup.sh
```

Run as your regular user, **not** `sudo bash`. The script requests sudo for system packages, the Ollama systemd drop-in, GPU power profile, and reading GPU verification logs. It performs `pacman -Syu --needed ...` (a full Arch upgrade) with pacman's usual confirmation, then enables/restarts `ollama.service` (and `qwen4-llama.service` when `llama-server` and the SC117 GGUF are present). Finish active generations first. Existing Ollama blobs are reused; internet access is required for full installs.

Open a fresh terminal afterward. Start Hermes in your project directory with `hermes` or OpenCode with `opencode`. Use `/model MODEL` inside Hermes to switch between `Local llama.cpp` and `Local Ollama` models, or `hermes config` to inspect settings. See the [official local Ollama guide](https://hermes-agent.nousresearch.com/docs/guides/local-ollama-setup).

## Local `llama-server` (SC117 Qwen4-35B-A3B Abliterated IQ3_XXS)

`config.sh` enables the local `llama-server` router by default (`LLAMA_SERVER_DEFAULT=1`):

```bash
LLAMA_SERVER_MODEL="qwen4-35b-a3b-abliterated"
LLAMA_SERVER_MODEL_NAME="Qwen4-35B-A3B Abliterated (SC117 IQ3_XXS)"
LLAMA_SERVER_MODEL_PATH="$HOME/models/qwen4-sc117/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00001-of-00002.gguf"
LLAMA_SERVER_PORT=8080
LLAMA_SERVER_API_KEY="local-llama"
LLAMA_SERVER_IDLE_SECONDS=300
LLAMA_SERVER_FIT_TARGET_MIB=1024
LLAMA_SERVER_KV_CACHE_TYPE="q4_0"
LLAMA_SERVER_DEVICE="Vulkan0"
LLAMA_SERVER_DEFAULT=1
```

`configure.py` deploys the complete router stack:
- `~/.config/llama-server/qwen4-preset.ini` — preset for `qwen4-35b-a3b-abliterated` (`fit-target = 1024`, `spec-type = draft-mtp`, `spec-draft-n-max = 2`, ~100 tok/s), using `device = Vulkan0`, `flash-attn = on`, `cache-type-k/v = q4_0`, `ctx-size = 40960`, `ubatch-size = 1024`, `cache-ram = 16384`, `threads = 8`, `parallel = 1`, `jinja = true`, `reasoning-budget = 1536`, and `reasoning-preserve = false`.
- `~/.local/bin/qwen4-llama-router` — Python wrapper running `llama-server --models-preset ... --models-max 1 --models-autoload` (automatically unloads idle models after `LLAMA_IDLE_SECONDS` = 300s idle).
- `~/.config/systemd/user/qwen4-llama.service` — user systemd service pinned to `ROCR_VISIBLE_DEVICES=$ROCM_GPU_UUID`.
- `~/.config/fish/functions/qwen4.fish` — Fish helper: `qwen4 {start|stop|restart|status|unload|logs}`.

### Fresh-machine prerequisites for `llama-server`

To clone this exact setup on a new Arch + RX 9060 XT (RDNA 4 / `gfx1200`) machine:

1. **Build `llama.cpp` with Vulkan** (fastest on RDNA 4 / `gfx1200`: ~100 tok/s vs. ~78 tok/s on ROCm) and symlink `llama-server` to `~/.local/bin/llama-server`:
   ```sh
   sudo pacman -S --needed cmake ninja shaderc vulkan-headers spirv-headers vulkan-radeon
   git clone https://github.com/ggml-org/llama.cpp.git ~/src/llama.cpp
   cmake -S ~/src/llama.cpp -B ~/src/llama.cpp/build-vulkan -G Ninja \
     -DCMAKE_BUILD_TYPE=Release \
     -DGGML_VULKAN=ON \
     -DGGML_NATIVE=ON
   cmake --build ~/src/llama.cpp/build-vulkan --target llama-server -j
   mkdir -p ~/.local/bin
   ln -sf ~/src/llama.cpp/build-vulkan/bin/llama-server ~/.local/bin/llama-server
   ```
2. **Place the SC117 split GGUF** in `~/models/qwen4-sc117/`:
   - `~/models/qwen4-sc117/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00001-of-00002.gguf`
   - `~/models/qwen4-sc117/ngram/Qwen4-35B-A3B-ngram-Q8_0.gguf`
   - Symlink `~/models/qwen4-sc117/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00002-of-00002.gguf -> ngram/Qwen4-35B-A3B-ngram-Q8_0.gguf`
3. Run `bash setup.sh` (or `systemctl --user enable --now qwen4-llama.service` after placing the files).

Set `LLAMA_SERVER_MODEL=""` in `config.sh` to disable `llama-server` integration and use Ollama as the default.

## Change models or settings

Edit **config.sh**, the only file needed for ordinary changes:

```bash
MODELS=()
LOCAL_GGUF_MODELS=()
DEFAULT_MODEL=""
CONTEXT_LENGTH=40960
KV_CACHE_TYPE="q4_0"
```

Add/remove model lines, change the default, and rerun `bash setup.sh`. It pulls the selected models, imports any present `LOCAL_GGUF_MODELS`, bakes the anti-repetition sampling parameters into `DEFAULT_MODEL`, and updates Hermes and OpenCode. It **never deletes old model downloads**; remove unwanted ones yourself with `ollama rm NAME`.

The current configuration uses a 40,960-token (40K) context shared across llama-server, Ollama, Hermes, and OpenCode with Flash Attention and `q4_0` KV cache in Ollama (~1/4 of `f16` KV memory), keeping prompt prefill fast and leaving VRAM headroom on a 16 GB GPU. Set `KV_CACHE_TYPE="q8_0"` or `"f16"` if quality regresses; quantized cache requires `FLASH_ATTENTION=1`. See the [Ollama FAQ](https://docs.ollama.com/faq). `KEEP_ALIVE` must be a positive duration such as `30m`.

Apply tuning to an existing installation without upgrades, model downloads, or agent reinstalls:

```sh
bash /home/xay/LocalHermesOpenCodeSetupWithROCM/LocalHermesSetupWithROCM/setup.sh --tune-only
```

Update Hermes, OpenCode, Ollama launcher, `llama-server` router files, and Bash/Fish PATH files without installing packages or restarting Ollama:

```sh
bash /home/xay/LocalHermesOpenCodeSetupWithROCM/LocalHermesSetupWithROCM/setup.sh --configure-only
```

`HERMES_CHANNEL="stable"` installs the stable Hermes release channel; use `"main"` for the development branch. `--configure-only` and `--tune-only` require Python with PyYAML (`python-yaml` on Arch).

## What changes

- **System packages:** `ollama`, `ollama-rocm`, `opencode`, `git`, `curl`, `tar`, `python`, `python-yaml`, `ttf-jetbrains-mono-nerd`, `noto-fonts`, `noto-fonts-emoji`.
- **`/etc/systemd/system/ollama.service.d/zz-local-model-setup.conf`:** disables Vulkan to choose ROCm, pins `ROCR_VISIBLE_DEVICES` to `ROCM_GPU_UUID`, sets loopback binding, `OLLAMA_CONTEXT_LENGTH=40960`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q4_0`, and `OLLAMA_KEEP_ALIVE=30m`.
- **AMD discrete GPU power profile:** sets `/sys/class/drm/card*/device/pp_power_profile_mode` to `5` (COMPUTE) on GPUs with >2 GiB VRAM during `install` and `--tune-only`, and installs/enables `/etc/systemd/system/amd-gpu-power-profile.service` so `COMPUTE` persists across reboots.
- **Hermes Agent:** installed to `~/.local/bin/hermes`; `~/.hermes/config.yaml` configured with `qwen4-35b-a3b-abliterated` (default), `Local llama.cpp` and `Local Ollama` custom providers, `white` skin (`~/.hermes/skins/white.yaml`), and memory/continuity (`SOUL.md`, `memories/USER.md`, `memories/MEMORY.md`).
- **OpenCode (`~/.config/opencode/`):**
  - `opencode.json`: default model `llama-cpp/qwen4-35b-a3b-abliterated`, small model `opencode/deepseek-v4.1-flash-free`, compaction settings (`buffer=12288`, `keep.tokens=6000`), context limit `40960`, `llama-cpp`, `ollama`, and `openuncensored` (`{env:OPENUNCENSORED_API_KEY}`) providers, and only the `playwright` MCP server (`freefall` disabled).
  - Interactive prompt: during `install` and `--configure-only`, `setup.sh` asks whether to add/update `OPENUNCENSORED_API_KEY` (with hidden input) and saves it to `~/.config/local-model-setup/secrets.sh` and `~/.config/fish/conf.d/local-model-setup-secrets.fish` (mode `0600`).
  - `cli.json`: `system` theme, `animations: true`, `session.sidebar: hide`, and `@rashidrazak/opencode-status-line` plugin (preserving extra user plugins and unrelated keys).
  - `skills/`: deploys the 7 core bundled OpenCode skills atomically to `~/.config/opencode/skills/` with backups on change (`rust-development`, `python-development`, `bash-coding`, `game-development`, `debugging-mastery`, `software-architecture`, `performance-profiling`). Unused skills can be parked in `~/.config/opencode/skills-disabled/` to keep the prompt small.
  - Upstream skills (`~/.agents/skills/`): installs the 8 core skills listed in `OPENCODE_SKILLS` via `npx skills add` (`obra/superpowers`: `brainstorming`, `writing-plans`, `executing-plans`, `verification-before-completion`; `mattpocock/skills`: `grill-me`; `vercel-labs/skills`: `find-skills`; `vercel-labs/agent-browser`: `agent-browser`; `anthropics/skills`: `frontend-design`), skipping any already installed. Unused upstream skills can be parked in `~/.agents/skills-disabled/`.
  - `service.json`, `AGENTS.md`, and `memories/` are never overwritten.
- **Local `llama-server` router:** `~/.config/llama-server/qwen4-preset.ini`, `~/.local/bin/qwen4-llama-router`, `~/.config/systemd/user/qwen4-llama.service`, and `~/.config/fish/functions/qwen4.fish`.
- **`~/.ollama/config.json`:** Hermes launch model selections.
- **Shell PATH:** `~/.config/local-model-setup/path.sh` (sourced from `~/.bashrc` and `~/.bash_profile`) and `~/.config/fish/conf.d/local-model-setup.fish`.

Changed existing configuration files receive timestamped `.backup-*` siblings. Unrelated YAML/JSON settings, permissions, other providers, and existing plugin entries are preserved. Repeated configuration runs make no writes when nothing changes.

To undo the Ollama service configuration, remove `/etc/systemd/system/ollama.service.d/zz-local-model-setup.conf` (and `/etc/systemd/system/amd-gpu-power-profile.service` if desired) and run `sudo systemctl daemon-reload && sudo systemctl restart ollama`. Restore individual YAML, JSON, or shell files from their `.backup-*` siblings as needed.

## Select the RX 9060 XT

`config.sh` sets `ROCM_GPU_UUID="GPU-4f3288ca66e47853"` (written as `ROCR_VISIBLE_DEVICES` in the Ollama systemd drop-in and `qwen4-llama.service`) and `LLAMA_SERVER_DEVICE="Vulkan0"` (written as `device = Vulkan0` in `qwen4-preset.ini`) so both ROCm and Vulkan target the discrete RX 9060 XT and ignore the iGPU. On another machine, replace `ROCM_GPU_UUID` with your GPU's `Uuid` from `sudo -u ollama /opt/rocm/bin/rocminfo` and verify the Vulkan device index with `~/.local/bin/llama-server --list-devices` before running setup.

## Conversation memory

Setup enables Hermes's built-in memory and user profile, adds conversation recall instructions to `SOUL.md`, and initializes missing `memories/MEMORY.md` and `memories/USER.md` files under `$HERMES_HOME` (default: `~/.hermes`). Existing notes, personality text, memory limits, approval settings, and `state.db` history are preserved.

## Verification and tests

Before applying agent settings in installation and tuning modes, `verify.py` checks Ollama default-model tool support, requires a completed nonempty generation, verifies `/api/ps` GPU allocation and loaded context against `CONTEXT_LENGTH`, and checks ROCm detection in the current systemd invocation's logs.

Offline development checks (no system changes):

```sh
cd /home/xay/LocalHermesOpenCodeSetupWithROCM/LocalHermesSetupWithROCM
bash -n setup.sh config.sh
python -B -m unittest -v
bash setup.sh --dry-run
```

Benchmark Ollama decoding speed on an idle machine:

```sh
python benchmark.py --model MODEL_NAME --context 40960 --output bench.json
```

Files:
- `config.sh`: models, sampling parameters, ROCm UUID, Ollama, `llama-server`, and `OPENCODE_SKILLS` settings
- `setup.sh`: Arch Linux + ROCm installer and orchestrator
- `configure.py`: backed-up YAML/JSON/INI/systemd/shell configuration deployer
- `verify.py`: Ollama ROCm GPU & context verification
- `benchmark.py`: warm decoding tokens/s benchmark
- `test_*.py`: offline unit and regression test suite

## Official references

- [Arch Ollama ROCm package](https://archlinux.org/packages/extra/x86_64/ollama-rocm/)
- [llama.cpp](https://github.com/ggml-org/llama.cpp)
- [Hermes installation](https://hermes-agent.nousresearch.com/docs/getting-started/installation)
- [Hermes local Ollama setup](https://hermes-agent.nousresearch.com/docs/guides/local-ollama-setup)
- [Ollama FAQ](https://docs.ollama.com/faq)

## Contributors

- **xay-rgp** — Repository author & maintainer
- **Antigravity (Google DeepMind)** — OpenCode & `llama-server` setup integration, configuration deployment, and tests
- **[Google Gemini](https://github.com/gemini-code-assist)** — AI development assistance and co-authorship

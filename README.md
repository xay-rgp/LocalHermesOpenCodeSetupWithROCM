# Local model setup: Arch Linux + AMD ROCm

Installs and configures Ollama with ROCm, local `llama-server` (router mode with idle VRAM auto-unload), your configured local models, Hermes Agent, and OpenCode. Written for an Arch Linux x86_64 / AMD RX 9060 XT (16 GB VRAM) setup. It can also run on another Arch x86_64 machine with a supported AMD GPU; it is not an Ubuntu, NVIDIA, macOS, or Windows installer.

## Radiance for OpenCode

The full installer builds Radiance 2.14.0 for the RX 9060 XT (gfx1200), applies the bundled Muse embedding patch and verifies the 16.08 GiB [abliterated Muse Glimmer IQ3S GPTQ model](https://huggingface.co/AlwaysFartin/Muse-Glimmer-1.5-Unc-IQ3S-GPTQ-DFlash2). On an existing setup with ROCm, Git, CMake, Ninja, GCC and OpenCode installed, run `bash setup.sh --radiance-only` from the directory containing setup.sh. This reuses the model and build in `~/AI/radiance-test`. The installer backs up changed OpenCode files. After verifying generation it removes the previous stock glimmer.rad only if its checksum matches the original IQ3R QAD release.

Start a new session with `opencode`. The local-ai agent, small tasks and compaction use `radiance/muse15` at `http://127.0.0.1:18893/v1` with 65,536 context and seven DFlash2 draft tokens. The systemd user service loads on demand and releases the model after 60 idle seconds. Check it with `systemctl --user status radiance-muse`. Wait for unload before switching to llama.cpp or running router benchmarks. These two models cannot share 16 GB of VRAM.

Set `RADIANCE_DEFAULT=0` in config.sh to skip Radiance on other GPUs or restore the llama.cpp default with `bash setup.sh --configure-only`. To stop automatic startup too, run `systemctl --user disable --now radiance-muse`. Hermes retains its Qwen configuration.

See the [local benchmark and repeat instructions](LocalHermesSetupWithROCM/radiance/BENCHMARK.md) for the RX 9060 XT.

## Current default stack

- **Hermes default model:** `qwen4-35b-a3b-abliterated` — **Qwen4-35B-A3B Abliterated (SC117 GSQ-RCO IQ3_XXS)** served via local `llama-server` router at `http://127.0.0.1:8080/v1` (`device=Vulkan0`, 32K context, `q4_0` KV cache, MTP draft, one loaded model).
- **Local Ollama models (`http://127.0.0.1:11434/v1`):** none by default (`MODELS=()` in `config.sh`; add Ollama models there whenever needed).
- **Ollama ROCm tuning:** `CONTEXT_LENGTH=32768`, `FLASH_ATTENTION=1`, `KV_CACHE_TYPE="q4_0"`, `KEEP_ALIVE="30m"`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, and `ROCM_GPU_UUID="GPU-4f3288ca66e47853"`.
- **Hermes Agent:** `stable` channel, `white` skin (`skins/white.yaml`), persistent memory + `session_search` continuity instructions, `Local llama.cpp` (active default) and `Local Ollama` custom providers.
- **OpenCode:** `radiance/muse15` default/small/compaction model, with Qwen4 also selectable, 65K Glimmer context, background compaction, no MCP servers, 7 core bundled skills, and 8 upstream skills. The personalized `local-ai` Rust agent is installed from `opencode/agents/local-ai.md` to `~/.config/opencode/agents/local-ai.md` and is selectable in OpenCode. Its setup and behavior are documented in `/home/xay/local-ai-recipe/`.

For agent updates alone, run `bash setup.sh --agent-only` from the directory containing the script. This validates and atomically installs only the bundled profile, backing up changed content. It leaves providers, Hermes and services alone. The shell scanner cannot guarantee filesystem isolation.


## Run from Bash or Fish

```sh
bash /home/xay/LocalHermesOpenCodeSetupWithROCM/LocalHermesSetupWithROCM/setup.sh --dry-run
bash /home/xay/LocalHermesOpenCodeSetupWithROCM/LocalHermesSetupWithROCM/setup.sh
```

Run as your regular user, **not** `sudo bash`. The script requests sudo for system packages, the Ollama systemd drop-in, and reading GPU verification logs. It performs `pacman -Syu --needed ...` (a full Arch upgrade) with pacman's usual confirmation, then enables/restarts `ollama.service` (and `qwen4-llama.service` when `llama-server` and the SC117 GGUF are present). Finish active generations first. Existing Ollama blobs are reused; internet access is required for full installs.

Open a fresh terminal afterward. Start Hermes in your project directory with `hermes` or OpenCode with `opencode`. Use `/model MODEL` inside Hermes to switch between `Local llama.cpp` and `Local Ollama` models, or `hermes config` to inspect settings. See the [official local Ollama guide](https://hermes-agent.nousresearch.com/docs/guides/local-ollama-setup).

## Local `llama-server` (SC117 Qwen4-35B-A3B Abliterated IQ3_XXS)

`config.sh` enables the local `llama-server` router by default (`LLAMA_SERVER_DEFAULT=1`):

```bash
LLAMA_SERVER_MODEL="qwen4-35b-a3b-abliterated"
LLAMA_SERVER_MODEL_NAME="Qwen4-35B-A3B Abliterated (SC117 IQ3_XXS)"
LLAMA_SERVER_MODEL_PATH="$HOME/models/qwen4-sc117-iq3xxs/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00001-of-00002.gguf"
LLAMA_SERVER_PORT=8080
LLAMA_SERVER_API_KEY="local-llama"
LLAMA_SERVER_IDLE_SECONDS=60
LLAMA_SERVER_QWEN_UBATCH_SIZE=512
LLAMA_SERVER_FIT_TARGET_MIB=1024
LLAMA_SERVER_KV_CACHE_TYPE="q4_0"
LLAMA_SERVER_DEVICE="Vulkan0"
LLAMA_SERVER_DEFAULT=1
```

`configure.py` deploys the complete router stack:
- `~/.config/llama-server/qwen4-preset.ini` — preset for `qwen4-35b-a3b-abliterated` (`fit-target = 1024`, `spec-type = draft-mtp`, `spec-draft-n-max = 2`, historically ~100 tok/s), using `device = Vulkan0`, `flash-attn = on`, `cache-type-k/v = q4_0`, `ctx-size = 32768`, `ubatch-size = 512`, `cache-ram = 8192`, `threads = 8`, `parallel = 1`, `jinja = true`, `reasoning-budget = 1536`, and `reasoning-preserve = false`.
- `~/.local/bin/qwen4-llama-router` — Python wrapper running `llama-server --models-preset ... --models-max 1 --models-autoload` (automatically unloads idle models after `LLAMA_IDLE_SECONDS` = 60s idle).
- `~/.config/systemd/user/qwen4-llama.service` — user systemd service pinned to `ROCR_VISIBLE_DEVICES=$ROCM_GPU_UUID`.
- `~/.config/fish/functions/qwen4.fish` — Fish helper: `qwen4 {start|stop|restart|status|unload|logs}`.

### Fresh-machine prerequisites for `llama-server`

To clone this exact setup on a new Arch + RX 9060 XT (RDNA 4 / `gfx1200`) machine:

1. **Build `llama.cpp` with Vulkan** (fastest on RDNA 4 / `gfx1200`: historically ~100 tok/s vs. ~78 tok/s on ROCm) and symlink `llama-server` to `~/.local/bin/llama-server`:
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
2. Use the [current model file instructions](LocalHermesSetupWithROCM/README.md) for Qwen SC117 IQ3_XXS with IQ4_NL and Muse i1-Q3_K_M with DFlash depth 3. The router serves one model at a time.
3. Run `bash setup.sh` (or `systemctl --user enable --now qwen4-llama.service` after placing the files).

Set `RADIANCE_DEFAULT=0` and `LLAMA_SERVER_MODEL=""` in `config.sh` to disable `llama-server` integration and use Ollama as the default.

## Change models or settings

Edit **config.sh**, the only file needed for ordinary changes:

```bash
MODELS=()
LOCAL_GGUF_MODELS=()
DEFAULT_MODEL=""
CONTEXT_LENGTH=32768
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
- **`/etc/systemd/system/ollama.service.d/zz-local-model-setup.conf`:** disables Vulkan to choose ROCm, pins `ROCR_VISIBLE_DEVICES` to `ROCM_GPU_UUID`, sets loopback binding, `OLLAMA_CONTEXT_LENGTH=32768`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q4_0`, and `OLLAMA_KEEP_ALIVE=30m`.
- **Hermes Agent:** installed to `~/.local/bin/hermes`; `~/.hermes/config.yaml` configured with `qwen4-35b-a3b-abliterated` (default), `Local llama.cpp` and `Local Ollama` custom providers, `white` skin (`~/.hermes/skins/white.yaml`), and memory/continuity (`SOUL.md`, `memories/USER.md`, `memories/MEMORY.md`).
- **OpenCode (`~/.config/opencode/`):**
  - `opencode.json` uses Muse for main, small and compaction requests (65,536 context). Qwen remains selectable (32,768). Fresh defaults enable background compaction with an 8,192 buffer, 10,000 retained tokens and no MCP servers. Existing compaction and MCP settings survive reruns.
  - Interactive prompt: during `install` and `--configure-only`, `setup.sh` asks whether to add/update `OPENUNCENSORED_API_KEY` (with hidden input) and saves it to `~/.config/local-model-setup/secrets.sh` and `~/.config/fish/conf.d/local-model-setup-secrets.fish` (mode `0600`).
  - `cli.json`: `system` theme, `animations: true`, `session.sidebar: hide`, and `@rashidrazak/opencode-status-line` plugin (preserving extra user plugins and unrelated keys).
  - `skills/`: deploys the 7 core bundled OpenCode skills atomically to `~/.config/opencode/skills/` with backups on change (`rust-development`, `python-development`, `bash-coding`, `game-development`, `debugging-mastery`, `software-architecture`, `performance-profiling`). Unused skills can be parked in `~/.config/opencode/skills-disabled/` to keep the prompt small.
  - `agents/local-ai.md` installs the Muse Rust primary agent. It allows all OpenCode actions and resources, including shell, delegation and external files. The Qwen launcher inherits this access. Use only in trusted projects. See [permission limits](/home/xay/local-ai-recipe/AGENT-CONFIG.md).
  - Upstream skills (`~/.agents/skills/`): installs the 8 core skills listed in `OPENCODE_SKILLS` via `npx skills add` (`obra/superpowers`: `brainstorming`, `writing-plans`, `executing-plans`, `verification-before-completion`; `mattpocock/skills`: `grill-me`; `vercel-labs/skills`: `find-skills`; `vercel-labs/agent-browser`: `agent-browser`; `anthropics/skills`: `frontend-design`), skipping any already installed. Unused upstream skills can be parked in `~/.agents/skills-disabled/`.
  - `service.json`, `AGENTS.md`, and `memories/` are never overwritten.
- **Local `llama-server` router:** `~/.config/llama-server/qwen4-preset.ini`, `~/.local/bin/qwen4-llama-router`, `~/.config/systemd/user/qwen4-llama.service`, and `~/.config/fish/functions/qwen4.fish`.
- **`~/.ollama/config.json`:** Hermes launch model selections.
- **Shell PATH:** `~/.config/local-model-setup/path.sh` (sourced from `~/.bashrc` and `~/.bash_profile`) and `~/.config/fish/conf.d/local-model-setup.fish`.

Changed existing configuration files receive timestamped `.backup-*` siblings. Unrelated YAML/JSON settings, permissions, other providers, and existing plugin entries are preserved. Repeated configuration runs make no writes when nothing changes.

To undo the Ollama service configuration, remove `/etc/systemd/system/ollama.service.d/zz-local-model-setup.conf` and run `sudo systemctl daemon-reload && sudo systemctl restart ollama`. Restore individual YAML, JSON, or shell files from their `.backup-*` siblings as needed.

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
python benchmark.py --model MODEL_NAME --context 32768 --output bench.json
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

### Prompt replay tuning

The first host trial reduced median server time for shared prompts from 3.01 to 2.73 seconds on Qwen and from 6.95 to 6.59 seconds on Muse. Fresh times changed from 3.65 to 3.91 seconds and from 10.43 to 10.10 seconds respectively. These are three-sample server medians for the synthetic benchmark.

With other inference clients closed, run `bash setup.sh --optimize-router` from the setup directory. It reloads the router, which may evict loaded models, then measures Qwen 512 versus 256 and Muse 256 versus 128. Each setting receives five fresh and five shared prompts after warmup. The script updates only microbatch values in config.sh and the installed preset, using timestamped backups. Keep config.sh backups private. Do not edit these files during tuning.

The smaller size must process fewer shared tokens, cut median shared first response by at least 10%, avoid increasing shared wall time, limit fresh wall time growth to 5% and improve a mix of three shared requests per fresh request. This mix estimates an interactive coding session. It is a tuning preference, not a measured workload distribution. Cold starts are excluded. The larger setting wins ties. A failed trial normally restores that model's previous preset. If forcibly killed, compare both files and restore the corresponding backup before reloading.

Use `python benchmark_router.py --trial` with clients idle to compare the selected settings to the original host baseline (1024 and 512). Negative latency changes indicate shorter times.

## On-demand GPU use

At login the user service starts the router with both presets set to `load-on-startup = false`. OpenCode warming is disabled. Opening OpenCode alone should leave the weights unloaded. A prompt or another client's model request can load one model. After 60 seconds of confirmed inactivity the watcher requests unloading on its next 10-second poll. If slot checks fail, it defers unloading. Expect a cold start after a long pause. The optional Ollama server has a separate idle policy.

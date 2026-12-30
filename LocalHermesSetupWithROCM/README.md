# Arch Linux setup guide

[Project overview](../README.md) · [GPU selection](#select-your-gpu) · [Model files](#prepare-llamacpp-for-hermes) · [Service controls](#switch-models) · [Troubleshooting](#troubleshooting)

Run these commands from the directory containing [setup.sh](setup.sh). Use a regular user account with a systemd user session. The full install needs sudo and internet access. Run `bash setup.sh --dry-run` to inspect the plan before making changes.

## Installation modes

| Command | Effect |
| --- | --- |
| `bash setup.sh` | Upgrade Arch, install packages and Hermes, configure Ollama, build Radiance when enabled, and deploy both clients. |
| `bash setup.sh --radiance-only` | Build Radiance, verify the model, restart its user service, test generation, and update OpenCode. Skips package installation and Hermes. |
| `bash setup.sh --configure-only` | Refresh client configuration, router files and shell integration. Skips downloads and service restarts. |
| `bash setup.sh --agent-only` | Validate and replace only the `local-ai` agent, following the installed OpenCode profile. |
| `bash setup.sh --tune-only` | Reconfigure and restart Ollama, update agent settings and refresh the existing router when available. |
| `bash setup.sh --optimize-router` | Measure llama.cpp microbatch sizes and save the winners. Close inference clients first. |

> [!WARNING]
> The [Rust agent](opencode/agents/local-ai.md) permits every action and resource. This includes shell commands, delegation and files outside the repository. Use it only with trusted projects. The [Qwen launcher](opencode/opencode-qwen) inherits the same permissions.

## Radiance prerequisites

The tested target is **Arch Linux x86_64, RX 9060 XT 16 GB, gfx1200, ROCm 10.2**. The [build script](radiance/install.sh) targets this architecture explicitly. Set `RADIANCE_DEFAULT=0` in [config.sh](config.sh) before a full install on other hardware.

For a Radiance-only install, have OpenCode, Git, curl, Python with PyYAML, CMake, Ninja, GCC, Make, FFmpeg and the ROCm HIP toolchain available. The full installer handles these packages. Allow space for the **16.08 GiB** model plus source, build output and any previous weights kept during the upgrade.

```sh
systemctl --user status
df -h "$HOME"
bash setup.sh --radiance-only
curl -fsS http://127.0.0.1:18893/health
```

The installer pins Radiance 2.14.0 at `9de96b5`, applies the [embedding patch](radiance/muse-embedding.patch), and checks the downloaded [IQ3S GPTQ container](https://huggingface.co/AlwaysFartin/Muse-Glimmer-1.5-Unc-IQ3S-GPTQ-DFlash2) against [model.sha256](radiance/model.sha256). It reuses `~/AI/radiance-test`. After successful generation it removes the previous `glimmer.rad` only if its checksum matches the old stock IQ3R QAD release.

The [OpenCode preset](radiance/opencode.yaml) uses a 65,536-token context, i8 KV cache, seven DFlash2 draft tokens, and low reasoning effort. Embeddings and vision weights reside in system RAM. The installed OpenCode provider exposes text and tool calls.

## Select your GPU

The startup scripts use three independent device settings. Check them before installing on a different machine.

| Component | Setting | How to check |
| --- | --- | --- |
| Radiance | `ROCR_VISIBLE_DEVICES=0` in [run.sh](radiance/run.sh) | Check the first GPU agent in `/opt/rocm/bin/rocminfo`. The build requires `gfx1200`. |
| Ollama and the router environment | `ROCM_GPU_UUID` in [config.sh](config.sh) | Copy your discrete GPU's `Uuid` from `rocminfo`. Replace the example host UUID. |
| llama.cpp Vulkan | `LLAMA_SERVER_DEVICE` in [config.sh](config.sh) | Run `~/.local/bin/llama-server --list-devices` and select the discrete card. |

If the Ollama service cannot see the card, check GPU visibility under its own account with `sudo -u ollama /opt/rocm/bin/rocminfo`. Changing the UUID alone does not change the Radiance device index.

## Prepare llama.cpp for Hermes

The full installer writes a router service and presets. **Supply the Vulkan binary and Qwen weights separately.** The installer starts the router when it finds both the executable and Qwen's first shard. You still need a valid second shard for inference.

### Build the server

For a fresh checkout with Git and a C++ compiler installed, run the following commands. The original host used llama.cpp revision `35af7e7`. The build below follows the cloned branch.

```sh
sudo pacman -S --needed cmake ninja shaderc vulkan-headers spirv-headers vulkan-radeon
mkdir -p ~/src ~/.local/bin
git clone https://github.com/ggml-org/llama.cpp.git ~/src/llama.cpp
cmake -S ~/src/llama.cpp -B ~/src/llama.cpp/build-vulkan -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DGGML_VULKAN=ON -DGGML_NATIVE=ON
cmake --build ~/src/llama.cpp/build-vulkan --target llama-server -j 4
ln -s ~/src/llama.cpp/build-vulkan/bin/llama-server ~/.local/bin/llama-server
~/.local/bin/llama-server --list-devices
```

### Place the GGUF files

The paths below match [config.sh](config.sh). Adjust the corresponding variables if you store the files elsewhere.

**Qwen4 35B A3B** uses two files in `~/models/qwen4-sc117-iq3xxs/`.

```text
Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00001-of-00002.gguf
Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00002-of-00002.gguf
```

The first file is the SC117 IQ3_XXS shard (15.54 GB). The second is the IQ4_NL engram table (11.52 GB). For the Unsloth file `engram/Qwen4-35B-A3B-engram-IQ4_NL.gguf_file`, use the publisher's `set_split.py` on a working copy to set `split.no=1` and `split.count=2`. Place or symlink that prepared file under the second name. Point `LLAMA_SERVER_MODEL_PATH` at the first shard.

**Optional Muse fallback** uses these files in `~/models/muse-glimmer-1.5-30b-abliterated/`.

```text
Muse-Glimmer-1.5-30B-abliterated.i1-Q3_K_M.gguf
dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf
```

The [i1-Q3_K_M model](https://huggingface.co/mradermacher/Muse-Glimmer-1.5-30B-abliterated-i1-GGUF) and paired DFlash drafter use about 15.6 GB of disk. This pair serves the llama.cpp fallback. Radiance loads its own `.rad` file. To omit the GGUF pair, set both `LLAMA_SERVER_MUSE_MODEL=""` and `LLAMA_SERVER_OPENCODE_DEFAULT=""` so the fallback points to Qwen.

### Run the full install

Finish active generations first. The installer runs `pacman -Syu --needed`, restarts Ollama, and runs the [Hermes installer](https://hermes-agent.nousresearch.com/install.sh) as your user. The default Hermes channel is `stable`.

```sh
bash setup.sh --dry-run
bash setup.sh
```

If you supplied the binary or shards after setup, start the router explicitly.

```sh
systemctl --user daemon-reload
systemctl --user enable --now qwen4-llama.service
curl -fsS http://127.0.0.1:8080/v1/models
```

## Switch models

In OpenCode, enter `/models` and check the provider above the highlighted entry. The two Muse entries use different files and servers.

![OpenCode model picker showing Qwen and Muse under llama.cpp and the selected IQ3S GPTQ model under Radiance](../docs/images/models.png)

| Route | Default settings | Idle behavior |
| --- | --- | --- |
| `opencode` → Radiance | Muse IQ3S GPTQ, 65,536 context, DFlash2 depth 7 | Unloads after 60 seconds |
| `hermes` or `~/.local/bin/opencode-qwen` → llama.cpp | Qwen IQ3_XXS, 32,768 context, Q4 cache, MTP depth 2 | One model at a time, unload checked every 10 seconds after 60 idle seconds |
| llama.cpp fallback | Muse Q3_K_M, 65,536 context, Q8 cache, DFlash depth 3 | Shares the Qwen router |
| Ollama | 32,768 context, Flash Attention, Q4 cache | 30 minutes by default |

Close the current session and allow its model to unload before switching servers. Selecting a different chat model alone can leave helper requests on Muse. The standalone Qwen launcher also routes title and compaction work to Qwen without editing the global configuration.

To release the GPU immediately after a session, stop the active user service. Start it again when needed.

```sh
systemctl --user stop radiance-muse
systemctl --user start radiance-muse
```

Use `qwen4-llama` in place of `radiance-muse` for the router. Fish users can also run `qwen4 status`, `qwen4 unload` or `qwen4 logs`. For Ollama, inspect `ollama ps` and run `ollama stop MODEL_NAME` to unload a model.

## Configuration and backups

Edit [config.sh](config.sh) for model paths, GPU selection, sampling, idle settings and skill sources. Run `bash setup.sh --configure-only` to refresh agent and router files. After service file changes, reload systemd and restart the affected service. Reapply Radiance changes with `bash setup.sh --radiance-only`.

| Area | Files and behavior |
| --- | --- |
| Radiance | `~/AI/radiance-test/` holds the build, model and YAML. [radiance-muse.service](radiance/radiance-muse.service) runs from the user systemd directory. |
| llama.cpp | `~/.config/llama-server/qwen4-preset.ini`, `~/.local/bin/qwen4-llama-router` and `~/.config/systemd/user/qwen4-llama.service` control both GGUF presets. |
| Hermes | `~/.hermes/config.yaml`, the [white skin](skins/white.yaml) and recall instructions in `SOUL.md`. Missing memory files are initialized. Existing notes and history are preserved. Set `HERMES_HOME` for a custom location. |
| OpenCode | `~/.config/opencode/` holds provider settings, [CLI defaults](opencode/cli.json), the agent and [bundled skills](opencode/skills). Full setup also uses `npx` when available for the skill sources in `OPENCODE_SKILLS`. |
| Ollama | `/etc/systemd/system/ollama.service.d/zz-local-model-setup.conf` sets loopback access, GPU selection, cache, context, one loaded model and one parallel request. |
| Shell | The installer updates Bash and Fish startup files for `~/.local/bin`. Reopen your terminal after installation. |

During full setup or configuration, you can skip the optional hosted provider key. If supplied, it goes into `~/.config/local-model-setup/secrets.sh` and `~/.config/fish/conf.d/local-model-setup-secrets.fish` with mode `0600`. Keep these files and configuration backups private.

### Ollama models

The default `MODELS=()`, `LOCAL_GGUF_MODELS=()` and `DEFAULT_MODEL=""` leave Ollama without any new model downloads. Add local model names to `MODELS`, or add entries in the form `name|/absolute/path/model.gguf|renderer` to `LOCAL_GGUF_MODELS`. Pick a listed name for `DEFAULT_MODEL` and rerun the full installation.

For existing weights use `bash setup.sh --tune-only`. Quantized KV caches require `FLASH_ATTENTION=1`. When an active Ollama model is configured, [verify.py](verify.py) checks tool support, generation, GPU allocation, context and ROCm detection. Inspect the [Ollama FAQ](https://docs.ollama.com/faq) and [Hermes local Ollama guide](https://hermes-agent.nousresearch.com/docs/guides/local-ollama-setup) for further details.

### Restore a previous setup

- **OpenCode fallback** — Set `RADIANCE_DEFAULT=0` in `config.sh`, run `bash setup.sh --configure-only`, then run `systemctl --user disable --now radiance-muse`. Confirm that your llama.cpp presets and files are available.
- **Agent and shell files** — [configure.py](configure.py) creates timestamped `.backup-*` siblings when replacing changed files. Review and restore the matching backup for each file you want to revert.
- **Ollama** — To undo the service override, move the setup drop-in out of the service directory, then run `sudo systemctl daemon-reload` and `sudo systemctl restart ollama`.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| Radiance says `cold` | Send a prompt and allow time for the first load. A cold listener is healthy. |
| Radiance fails to start | Run `journalctl --user -u radiance-muse -n 50 --no-pager`. Verify the GPU index and free VRAM. |
| Hermes cannot reach Qwen | Run `systemctl --user status qwen4-llama`. Check the executable, both shards and the Vulkan device. |
| OpenCode still shows the old model | Open a new session, inspect `/models`, then check the model in `~/.config/opencode/agents/local-ai.md`. |
| GPU memory stays full | Check both user services and `ollama ps`. The router defers unloading when it cannot verify idle slots. |
| Icons look broken | Select JetBrainsMono Nerd Font Mono in the terminal and start a new session. |

## Tests and benchmarks

Run the offline tests from this directory. The shell tests simulate installation in temporary homes.

```sh
bash -n setup.sh
bash -n config.sh
bash -n radiance/install.sh
bash -n radiance/run.sh
python -B -m unittest discover
bash setup.sh --dry-run
```

For timing, close other inference clients and run only the command for the active backend.

| Backend | Command |
| --- | --- |
| Radiance | `python radiance/benchmark.py` or `python radiance/benchmark.py --long` · [Results and method](radiance/BENCHMARK.md) |
| llama.cpp | `python benchmark_router.py --model qwen` or `python benchmark_router.py --model muse` |
| Ollama | `python benchmark.py --model MODEL_NAME --context 32768 --output bench.json` |

### Router tuning

Run `bash setup.sh --optimize-router` with both GGUF presets installed. It reloads the router, tests five fresh and five shared prompts per setting after warmup, and saves the selected microbatch sizes in `config.sh` and the installed preset. Avoid editing either file during the trial. If interrupted, compare the files with their timestamped backups before restarting.

The smaller size must improve shared first-response latency by at least 10%, process fewer shared tokens, avoid increasing shared wall time and keep fresh wall time growth within 5%. It must also improve a mix of three shared requests per fresh request. The larger setting wins ties.

The December 27, 2026 trial on the RX 9060 XT measured median server times for 256 generated tokens, excluding model loading.

| Model | Microbatch | Fresh total | Shared total | Shared prompt processing |
| --- | ---: | ---: | ---: | ---: |
| Qwen | **512** | 3.792 s | 2.686 s | 397 ms |
| Qwen | 256 | 4.059 s | 2.583 s | 265 ms |
| Muse | 256 | 10.172 s | 6.639 s | 771 ms |
| Muse | **128** | 8.913 s | 5.801 s | 351 ms |

Qwen 256 exceeded the fresh latency limit. Muse 128 improved both phases. Use `python benchmark_router.py --trial` to compare the selected settings against the original 1024 and 512 baseline.

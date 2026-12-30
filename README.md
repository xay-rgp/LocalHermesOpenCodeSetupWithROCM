# OpenCode & Hermes on AMD Radeon

Run two local coding assistants on one **16 GB Radeon RX 9060 XT** under Arch Linux. OpenCode uses Muse Glimmer 1.5 30B through Radiance. Hermes uses Qwen4 through a Vulkan build of llama.cpp. Each server can release its model when idle so the other can use the card.

[Quick start](#quick-start) · [Setup guide](LocalHermesSetupWithROCM/README.md) · [Benchmarks](LocalHermesSetupWithROCM/radiance/BENCHMARK.md) · [Troubleshooting](LocalHermesSetupWithROCM/README.md#troubleshooting)

![OpenCode terminal showing the Local-Ai agent and Muse Glimmer 1.5 30B Abliterated IQ3S GPTQ with DFlash2](docs/images/opencode.png)

## Choose your setup

- **Already using OpenCode?** [Add Radiance](#opencode-with-radiance) to run Muse locally without changing Hermes or Ollama.
- **Setting up both clients?** [Install the full stack](#full-installation-with-hermes) and bring your own Qwen weights.
- **Updating an existing setup?** [Refresh configuration or just the Rust agent](LocalHermesSetupWithROCM/README.md#installation-modes) without reinstalling packages.

> [!IMPORTANT]
> The bundled [local-ai agent](LocalHermesSetupWithROCM/opencode/agents/local-ai.md) allows all tool actions, including shell commands and access outside the project. Review its permissions before opening an untrusted repository. The standalone Qwen launcher inherits those permissions.

## Quick start

Clone the repository and enter the installer directory. Run the commands as your regular user from Bash or Fish.

```sh
git clone https://github.com/xay-rgp/LocalHermesOpenCodeSetupWithROCM.git
cd LocalHermesOpenCodeSetupWithROCM/LocalHermesSetupWithROCM
bash setup.sh --dry-run
```

### OpenCode with Radiance

For an existing OpenCode installation on the RX 9060 XT, check the [prerequisites](LocalHermesSetupWithROCM/README.md#radiance-prerequisites), then run the following commands.

```sh
bash setup.sh --radiance-only
curl -fsS http://127.0.0.1:18893/health
opencode
```

The installer builds Radiance for `gfx1200`, downloads the [16.08 GiB abliterated IQ3S GPTQ model](https://huggingface.co/AlwaysFartin/Muse-Glimmer-1.5-Unc-IQ3S-GPTQ-DFlash2), verifies its checksum and tests generation. It selects `radiance/muse15` for the main agent, small tasks and compaction.

A **cold** health response is normal after 60 idle seconds. The next request loads the model. Check the model name below the OpenCode input box before starting work.

### Full installation with Hermes

Edit [config.sh](LocalHermesSetupWithROCM/config.sh) for your GPU. The included UUID belongs to the original machine. [Prepare llama.cpp and the GGUF files](LocalHermesSetupWithROCM/README.md#prepare-llamacpp-for-hermes) separately so Hermes can reach its default Qwen model.

```sh
bash setup.sh --dry-run
bash setup.sh
```

The full install runs an Arch system upgrade with `pacman -Syu`, installs packages and the Hermes CLI, configures the local services, and restarts Ollama. It requests sudo when needed. Open a fresh terminal in your project and run `hermes` or `opencode`.

![Hermes Agent terminal with the bundled white skin and the local Qwen model](docs/images/hermes.png)

## Sharing one GPU

| Client | Default model | Context | Local endpoint |
| --- | --- | ---: | --- |
| OpenCode | Muse Glimmer 1.5 30B · Radiance | 65,536 | `127.0.0.1:18893/v1` |
| Hermes | Qwen4 35B A3B · llama.cpp | 32,768 | `127.0.0.1:8080/v1` |
| Ollama | No model pulled by default | 32,768 | `127.0.0.1:11434/v1` |

**Use one model at a time.** Finish active requests and wait for the first server to unload before switching. Radiance and llama.cpp have separate 60-second idle timers. Ollama keeps models resident for 30 minutes by default. See [switching and service controls](LocalHermesSetupWithROCM/README.md#switch-models).

## Measured on the RX 9060 XT

The abliterated build held **12.82 GiB** on the card and averaged **78.4 tokens/s** across seven prompts. The same test took 24.10 seconds on the first pass and 21.54 seconds on the second, excluding warmup.

| Streaming tokens/s | Radiance IQ3S GPTQ | Previous Radiance IQ3R | llama.cpp Q3_K_M |
| --- | ---: | ---: | ---: |
| All seven prompts | **78.4** | 72.7 | 42.6 |
| Python LRU cache | 139.5 | 120.0 | 57.2 |
| Seasons explanation | 55.0 | 51.9 | 33.5 |

These local measurements include reasoning tokens. Two answers hit their original output limits. All seven finished with a larger allowance. The builds use different weights and quantization. [Read the methodology and rerun the benchmark](LocalHermesSetupWithROCM/radiance/BENCHMARK.md).

## Project notes

- [Installer reference](LocalHermesSetupWithROCM/README.md) covers the model files, service settings, recovery and tests.
- [Radiance configuration](LocalHermesSetupWithROCM/radiance/opencode.yaml) sets the context, seven DFlash2 draft tokens and idle policy.
- The terminal screenshots were captured directly from OpenCode and Hermes in isolated profiles. No generative image tools were used.

Maintained by [xay-rgp](https://github.com/xay-rgp). Antigravity (Google DeepMind) contributed to OpenCode and llama.cpp integration, configuration and tests. [Google Gemini](https://github.com/gemini-code-assist) assisted with development and co-authorship.

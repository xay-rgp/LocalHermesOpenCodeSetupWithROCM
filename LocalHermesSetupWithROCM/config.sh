# Edit this file, then run: bash setup.sh
# Bash syntax: one quoted Ollama model name per line. These names are also
# used in the Ollama launcher. Old model downloads are NOT deleted.
MODELS=(
  "prutser/gemma-4-26B-A4B-it-ara-abliterated:Q4_K_S"
)
# Local GGUF models imported into Ollama via `ollama create` (not `ollama pull`).
# Format: "ollama_model_name|/path/to/model.gguf|renderer" (renderer optional, e.g. gemma4).
LOCAL_GGUF_MODELS=()
DEFAULT_MODEL="prutser/gemma-4-26B-A4B-it-ara-abliterated:Q4_K_S"

# Tuned Ollama alias built locally from DEFAULT_MODEL (zero extra disk space).
# Set TUNED_MODEL_NAME="" to disable creating an alias and use DEFAULT_MODEL directly.
TUNED_MODEL_NAME=""
TUNED_MODEL_NUM_GPU=999
TUNED_MODEL_NUM_BATCH=512

# Sampling / anti-repetition parameters baked into the active Ollama model
# (prevents Gemma 4 repetition loops; set any value to "" to omit it).
MODEL_TEMPERATURE="1.0"
MODEL_TOP_K="64"
MODEL_TOP_P="0.95"
MODEL_REPEAT_PENALTY="1.12"
MODEL_REPEAT_LAST_N="256"

# Shared Ollama service allocation and Hermes model.context_length.
# Keep these equal so Hermes compacts before Ollama truncates user messages.
# Hermes Agent requires at least 64,000 tokens; 65536 (64K) with q4_0 KV cache
# satisfies the minimum while keeping KV cache memory compact on a 16 GB GPU.
CONTEXT_LENGTH=65536
# Only expose this RX 9060 XT to Ollama. On another machine, replace the UUID
# with its GPU's Uuid from: sudo -u ollama /opt/rocm/bin/rocminfo
ROCM_GPU_UUID="GPU-4f3288ca66e47853"
KEEP_ALIVE="30m" # Avoid model reloads between nearby conversations.
FLASH_ATTENTION=1
KV_CACHE_TYPE="q4_0"  # ~1/4 of f16 KV memory; use q8_0 or f16 if quality regresses
# AMD discrete GPU power profile via sysfs (5 = COMPUTE removes clock ramp-up lag; empty to skip).
GPU_POWER_PROFILE=5
# Lower vm.swappiness to keep desktop apps out of zram while large local models are loaded (empty to skip).
VM_SWAPPINESS=20

# Opt in with: PERFORMANCE_PROFILE=speed bash setup.sh --tune-only
# A smaller context leaves more VRAM for model layers, reducing CPU offload.
PERFORMANCE_PROFILE="${PERFORMANCE_PROFILE:-custom}"
case "$PERFORMANCE_PROFILE" in
  custom) ;;
  speed)
    CONTEXT_LENGTH=65536
    FLASH_ATTENTION=1
    KV_CACHE_TYPE="q4_0"
    KEEP_ALIVE="30m"
    ;;
  *) echo 'PERFORMANCE_PROFILE must be custom or speed.' >&2; return 1 ;;
esac

# Hermes release channel: stable releases or the development main branch.
HERMES_CHANNEL="stable"

# Local llama-server model (OpenAI-compatible API, separate from Ollama).
# Set LLAMA_SERVER_MODEL="" to disable llama-server integration.
LLAMA_SERVER_MODEL="qwen4-35b-a3b-abliterated"
LLAMA_SERVER_MODEL_NAME="Qwen4-35B-A3B Abliterated (SC117 IQ3_XXS)"
LLAMA_SERVER_MODEL_PATH="$HOME/models/qwen4-sc117/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00001-of-00002.gguf"
LLAMA_SERVER_PORT=8080
LLAMA_SERVER_API_KEY="local-llama"
LLAMA_SERVER_IDLE_SECONDS=300
LLAMA_SERVER_FIT_TARGET_MIB=1024
LLAMA_SERVER_KV_CACHE_TYPE="q4_0"
LLAMA_SERVER_DEVICE="Vulkan0"
# Optional secondary Gemma 4 model served through the same llama-server router (reuses Ollama's GGUF blob, zero extra disk).
LLAMA_SERVER_GEMMA_MODEL="gemma-4-26b-a4b-abliterated"
LLAMA_SERVER_GEMMA_NAME="Gemma 4 26B-A4B Abliterated (Q4_K_S, Vulkan)"
LLAMA_SERVER_GEMMA_OLLAMA_MODEL="prutser/gemma-4-26B-A4B-it-ara-abliterated:Q4_K_S"
LLAMA_SERVER_GEMMA_PATH=""
LLAMA_SERVER_GEMMA_FIT_TARGET_MIB=512
# Set LLAMA_SERVER_DEFAULT=1 to make LLAMA_SERVER_MODEL the active default in Hermes and OpenCode.
LLAMA_SERVER_DEFAULT=1

# Upstream OpenCode skills installed globally (~/.agents/skills) via `npx skills add`.
# Format: "owner/repo|skill1,skill2,..." (the 36 bundled skills in opencode/skills/ are always deployed too).
OPENCODE_SKILLS=(
  "obra/superpowers|brainstorming,writing-plans,executing-plans,verification-before-completion,subagent-driven-development,using-git-worktrees,finishing-a-development-branch,receiving-code-review,dispatching-parallel-agents"
  "mattpocock/skills|grill-me,improve-codebase-architecture,to-spec"
  "vercel-labs/skills|find-skills"
  "vercel-labs/agent-skills|vercel-react-best-practices,web-design-guidelines"
  "vercel-labs/agent-browser|agent-browser"
  "anthropics/skills|frontend-design,webapp-testing,web-artifacts-builder,mcp-builder,skill-creator"
  "hardikpandya/stop-slop|stop-slop"
  "tt-a1i/archify|archify"
  "adobe/skills|handover"
  "gonzalezpazmonica/savia|codebase-map"
)

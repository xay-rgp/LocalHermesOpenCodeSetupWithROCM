# Edit this file, then run: bash setup.sh
# Bash syntax: one quoted Ollama model name per line. These names are also
# used in the Ollama launcher. Old model downloads are NOT deleted.
MODELS=()
# Local GGUF models imported into Ollama via `ollama create` (not `ollama pull`).
# Format: "ollama_model_name|/path/to/model.gguf|renderer" (renderer optional, e.g. gemma4).
LOCAL_GGUF_MODELS=()
DEFAULT_MODEL=""

# Tuned Ollama alias built locally from DEFAULT_MODEL (zero extra disk space).
# Set TUNED_MODEL_NAME="" to disable creating an alias and use DEFAULT_MODEL directly.
TUNED_MODEL_NAME=""
TUNED_MODEL_NUM_GPU=999
TUNED_MODEL_NUM_BATCH=512

# Sampling / anti-repetition parameters baked into the active Ollama model
# (applied when DEFAULT_MODEL is set; set any value to "" to omit it).
MODEL_TEMPERATURE="1.0"
MODEL_TOP_K="64"
MODEL_TOP_P="0.95"
MODEL_REPEAT_PENALTY="1.12"
MODEL_REPEAT_LAST_N="256"

# Shared context length across llama-server, Ollama, Hermes, and OpenCode.
# 32768 (32K) with q4_0 KV cache leaves more VRAM headroom on 16 GB GPUs.
CONTEXT_LENGTH=32768
# Only expose this RX 9060 XT to Ollama. On another machine, replace the UUID
# with its GPU's Uuid from: sudo -u ollama /opt/rocm/bin/rocminfo
ROCM_GPU_UUID="GPU-4f3288ca66e47853"
KEEP_ALIVE="30m" # Avoid model reloads between nearby conversations.
FLASH_ATTENTION=1
KV_CACHE_TYPE="q4_0"  # ~1/4 of f16 KV memory; use q8_0 or f16 if quality regresses
# Opt in with: PERFORMANCE_PROFILE=speed bash setup.sh --tune-only
# A smaller context leaves more VRAM for model layers, reducing CPU offload.
PERFORMANCE_PROFILE="${PERFORMANCE_PROFILE:-custom}"
case "$PERFORMANCE_PROFILE" in
  custom) ;;
  speed)
    CONTEXT_LENGTH=32768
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
LLAMA_SERVER_MODEL_PATH="$HOME/models/qwen4-sc117-iq3xxs/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-abliterated-00001-of-00002.gguf"
# Shard 2 is a stamped IQ4_NL PLE/engram table (11.52 GB) symlinked beside shard 1.
# Smaller microbatches trial shorter prompt replay. Prior Qwen/Muse values: 1024/512.
LLAMA_SERVER_QWEN_UBATCH_SIZE=512
LLAMA_SERVER_PORT=8080
LLAMA_SERVER_API_KEY="local-llama"
# Release the GPU after one idle minute. Neither model preloads at login.
LLAMA_SERVER_IDLE_SECONDS=60
LLAMA_SERVER_FIT_TARGET_MIB=1024
LLAMA_SERVER_KV_CACHE_TYPE="q4_0"
LLAMA_SERVER_DEVICE="Vulkan0"
# Set LLAMA_SERVER_DEFAULT=1 to make local llama-server the active default provider.
# Hermes defaults to LLAMA_SERVER_MODEL; when Radiance is disabled, OpenCode defaults to
# LLAMA_SERVER_OPENCODE_DEFAULT when set, otherwise LLAMA_SERVER_MODEL.
LLAMA_SERVER_DEFAULT=1
LLAMA_SERVER_OPENCODE_DEFAULT="muse-glimmer-1.5-30b-abliterated"

# Secondary Muse Glimmer Abliterated model served by the same llama-server router
# (selected in OpenCode as llama-cpp/muse-glimmer-1.5-30b-abliterated). Set the
# model name to "" to disable this preset.
LLAMA_SERVER_MUSE_MODEL="muse-glimmer-1.5-30b-abliterated"
LLAMA_SERVER_MUSE_NAME="Muse Glimmer 1.5 30B Abliterated (i1-Q3_K_M + DFlash)"
LLAMA_SERVER_MUSE_PATH="$HOME/models/muse-glimmer-1.5-30b-abliterated/Muse-Glimmer-1.5-30B-abliterated.i1-Q3_K_M.gguf"
LLAMA_SERVER_MUSE_DRAFT_PATH="$HOME/models/muse-glimmer-1.5-30b-abliterated/dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf"
LLAMA_SERVER_MUSE_CONTEXT_LENGTH=65536
# Keep measured DFlash depth fixed during the replay trial.
LLAMA_SERVER_MUSE_SPEC_DRAFT_N_MAX=3
LLAMA_SERVER_MUSE_UBATCH_SIZE=128

# Upstream OpenCode skills installed globally (~/.agents/skills) via `npx skills add`.
# Format: "owner/repo|skill1,skill2,..." (trimmed to core high-impact skills to minimize prompt bloat).
OPENCODE_SKILLS=(
  "obra/superpowers|brainstorming,writing-plans,executing-plans,verification-before-completion"
  "mattpocock/skills|grill-me"
  "vercel-labs/skills|find-skills"
  "vercel-labs/agent-browser|agent-browser"
  "anthropics/skills|frontend-design"
)

# Build the gfx1200 Radiance server and use abliterated Muse IQ3S GPTQ in OpenCode.
RADIANCE_DEFAULT=1

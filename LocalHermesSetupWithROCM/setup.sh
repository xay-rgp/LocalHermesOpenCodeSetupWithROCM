#!/usr/bin/env bash
# Arch Linux + AMD ROCm installer. Run as your regular user, NOT with sudo.
# Works from Bash or Fish: bash /path/to/setup.sh
set -Eeuo pipefail
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)

MODE=install
case "${1:-}" in
  --optimize-router) MODE=optimize-router ;;
  --agent-only) MODE=agent-only ;;
  --radiance-qwen) MODE=radiance-qwen ;;
  --radiance-only) MODE=radiance-only ;;
  --dry-run) MODE=dry-run ;;
  --configure-only) MODE=configure-only ;;
  --tune-only) MODE=tune-only ;;
  --help|-h)
    echo 'Usage: bash setup.sh [--radiance-qwen | --radiance-only | --optimize-router | --agent-only | --dry-run | --configure-only | --tune-only]'
    echo 'Edit config.sh to choose models, default model, context, and agent versions.'
    echo '--optimize-router: benchmark both models on an idle router, reload presets and save winning sizes in config.sh and the installed preset.'
    echo '--radiance-qwen: add local SC117 Qwen to an existing Radiance Muse installation and test it.'
    echo '--radiance-only: install Radiance with Muse Glimmer and Qwen4 Abliterated for OpenCode.'
    echo '--agent-only: deploy only the local-ai OpenCode agent with backup on change.'
    echo '--dry-run: print the plan without modifying files or downloading anything.'
    echo '--configure-only: update agent YAML/JSON and shell PATH files; no installs or service changes.'
    echo '--tune-only: configure/restart existing Ollama, update Hermes, verify inference; no installs or downloads.'
    exit 0 ;;
  '') ;;
  *) echo "Unknown option: $1" >&2; exit 2 ;;
esac
[[ $# -le 1 ]] || { echo 'Only one option is supported.' >&2; exit 2; }

verify_local_ai_agent() {
  /usr/bin/python "$SCRIPT_DIR/configure.py" --home "$HOME" --verify-agent
  echo 'Verified local-ai matches the setup bundle.'
}

if [[ "$MODE" == radiance-qwen ]]; then
  exec /usr/bin/python -B "$SCRIPT_DIR/radiance/qwen.py"
fi
if [[ "$MODE" == optimize-router ]]; then
  exec /usr/bin/python -B "$SCRIPT_DIR/tune_router.py"
fi
if [[ "$MODE" == agent-only ]]; then
  /usr/bin/python "$SCRIPT_DIR/configure.py" --home "$HOME" --agent-only
  verify_local_ai_agent
  exit 0
fi
# shellcheck source=config.sh
source "$SCRIPT_DIR/config.sh"
export RADIANCE_DEFAULT="${RADIANCE_DEFAULT:-0}"
if [[ ${ROCM_GPU_UUID:-} == auto && "$MODE" != dry-run ]]; then
  gpu_ids=()
  for card in /sys/class/drm/card[0-9]*/device; do
    [[ -r "$card/unique_id" && $(<"$card/vendor") == 0x1002 && $(<"$card/device") == 0x7590 ]] || continue
    gpu_ids+=("GPU-$(<"$card/unique_id")")
  done
  (( ${#gpu_ids[@]} == 1 )) || {
    echo 'Cannot identify a unique RX 9060 XT. Set ROCM_GPU_UUID in config.sh.' >&2
    exit 2
  }
  ROCM_GPU_UUID=${gpu_ids[0]}
fi
[[ ( "$MODE" == dry-run && ${ROCM_GPU_UUID:-} == auto ) || "${ROCM_GPU_UUID:-}" =~ ^GPU-[[:xdigit:]]{16}$ ]] || {
  echo 'ROCM_GPU_UUID must be a GPU UUID from rocminfo, e.g. GPU-4f3288ca66e47853.' >&2; exit 2;
}

if [[ "$MODE" == radiance-only ]]; then
  export RADIANCE_DEFAULT=1
  RADIANCE_GPU="$ROCM_GPU_UUID" bash "$SCRIPT_DIR/radiance/install.sh"
  /usr/bin/python "$SCRIPT_DIR/configure.py" --home "$HOME" --radiance-only
  verify_local_ai_agent
  exit 0
fi
LLAMA_SERVER_MODEL="${LLAMA_SERVER_MODEL:-}"
LLAMA_SERVER_DEFAULT="${LLAMA_SERVER_DEFAULT:-0}"
found=false
declare -A seen_models=()
for model in "${MODELS[@]+"${MODELS[@]}"}"; do
  [[ "$model" =~ ^[A-Za-z0-9][A-Za-z0-9._:/-]*$ ]] || { echo "Invalid model name: $model" >&2; exit 2; }
  [[ "$model" != *:cloud ]] || { echo 'This installer is for local models, not :cloud models.' >&2; exit 2; }
  [[ -z "${seen_models[$model]+present}" ]] || { echo "Duplicate model: $model" >&2; exit 2; }
  seen_models[$model]=1
  if [[ "$model" == "$DEFAULT_MODEL" ]]; then found=true; fi
done
LOCAL_GGUF_NAMES=()
for entry in "${LOCAL_GGUF_MODELS[@]+"${LOCAL_GGUF_MODELS[@]}"}"; do
  IFS='|' read -r gguf_name gguf_path gguf_renderer <<< "$entry"
  [[ -n "$gguf_name" && -n "$gguf_path" ]] || { echo "Invalid LOCAL_GGUF_MODELS entry: $entry" >&2; exit 2; }
  [[ "$gguf_name" =~ ^[A-Za-z0-9][A-Za-z0-9._:/-]*$ ]] || { echo "Invalid local model name: $gguf_name" >&2; exit 2; }
  [[ "$gguf_name" != *:cloud ]] || { echo 'This installer is for local models, not :cloud models.' >&2; exit 2; }
  [[ -z "${seen_models[$gguf_name]+present}" ]] || { echo "Duplicate model: $gguf_name" >&2; exit 2; }
  seen_models[$gguf_name]=1
  LOCAL_GGUF_NAMES+=("$gguf_name")
  if [[ "$gguf_name" == "$DEFAULT_MODEL" ]]; then found=true; fi
done
if [[ ${#MODELS[@]} -eq 0 && ${#LOCAL_GGUF_NAMES[@]} -eq 0 ]]; then
  [[ -n "$LLAMA_SERVER_MODEL" && "$LLAMA_SERVER_DEFAULT" == 1 ]] || { echo 'MODELS must not be empty when LLAMA_SERVER_MODEL is not the default.' >&2; exit 2; }
  [[ -z "$DEFAULT_MODEL" ]] || { echo 'DEFAULT_MODEL must be empty when MODELS and LOCAL_GGUF_MODELS are empty.' >&2; exit 2; }
else
  [[ "$found" == true ]] || { echo 'DEFAULT_MODEL must be in MODELS or LOCAL_GGUF_MODELS.' >&2; exit 2; }
fi
[[ "$CONTEXT_LENGTH" =~ ^[1-9][0-9]*$ ]] || {
  echo 'Context length must be a positive integer.' >&2; exit 2;
}
[[ "$KEEP_ALIVE" =~ ^[1-9][0-9]*[smh]$ ]] || { echo 'KEEP_ALIVE must be a positive duration like 10m or 1h so the model stays loaded for verification.' >&2; exit 2; }

[[ "$FLASH_ATTENTION" == 1 || "$FLASH_ATTENTION" == 0 ]] || { echo 'FLASH_ATTENTION must be 0 or 1.' >&2; exit 2; }
[[ "$KV_CACHE_TYPE" == f16 || "$KV_CACHE_TYPE" == q8_0 || "$KV_CACHE_TYPE" == q4_0 ]] || { echo 'Invalid KV_CACHE_TYPE.' >&2; exit 2; }
[[ "$KV_CACHE_TYPE" == f16 || "$FLASH_ATTENTION" == 1 ]] || { echo 'Quantized KV cache requires Flash Attention.' >&2; exit 2; }

[[ "$HERMES_CHANNEL" == stable || "$HERMES_CHANNEL" == main ]] || {
  echo 'HERMES_CHANNEL must be stable or main.' >&2; exit 2;
}
TUNED_MODEL_NAME="${TUNED_MODEL_NAME:-}"
TUNED_MODEL_NUM_GPU="${TUNED_MODEL_NUM_GPU:-999}"
TUNED_MODEL_NUM_BATCH="${TUNED_MODEL_NUM_BATCH:-512}"
MODEL_TEMPERATURE="${MODEL_TEMPERATURE:-}"
MODEL_TOP_K="${MODEL_TOP_K:-}"
MODEL_TOP_P="${MODEL_TOP_P:-}"
MODEL_REPEAT_PENALTY="${MODEL_REPEAT_PENALTY:-}"
MODEL_REPEAT_LAST_N="${MODEL_REPEAT_LAST_N:-}"
if [[ -n "$TUNED_MODEL_NAME" ]]; then
  [[ "$TUNED_MODEL_NAME" =~ ^[A-Za-z0-9][A-Za-z0-9._:/-]*$ ]] || { echo "Invalid TUNED_MODEL_NAME: $TUNED_MODEL_NAME" >&2; exit 2; }
  [[ "$TUNED_MODEL_NUM_GPU" =~ ^[1-9][0-9]*$ ]] || { echo 'TUNED_MODEL_NUM_GPU must be a positive integer.' >&2; exit 2; }
  [[ "$TUNED_MODEL_NUM_BATCH" =~ ^[1-9][0-9]*$ ]] || { echo 'TUNED_MODEL_NUM_BATCH must be a positive integer.' >&2; exit 2; }
fi
if [[ -n "$MODEL_TEMPERATURE" ]]; then
  [[ "$MODEL_TEMPERATURE" =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo 'MODEL_TEMPERATURE must be a non-negative number.' >&2; exit 2; }
fi
if [[ -n "$MODEL_TOP_K" ]]; then
  [[ "$MODEL_TOP_K" =~ ^[1-9][0-9]*$ ]] || { echo 'MODEL_TOP_K must be a positive integer.' >&2; exit 2; }
fi
if [[ -n "$MODEL_TOP_P" ]]; then
  [[ "$MODEL_TOP_P" =~ ^(0(\.[0-9]+)?|1(\.0+)?)$ ]] || { echo 'MODEL_TOP_P must be between 0 and 1.' >&2; exit 2; }
fi
if [[ -n "$MODEL_REPEAT_PENALTY" ]]; then
  [[ "$MODEL_REPEAT_PENALTY" =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo 'MODEL_REPEAT_PENALTY must be a non-negative number.' >&2; exit 2; }
fi
if [[ -n "$MODEL_REPEAT_LAST_N" ]]; then
  [[ "$MODEL_REPEAT_LAST_N" =~ ^[0-9]+$ ]] || { echo 'MODEL_REPEAT_LAST_N must be a non-negative integer.' >&2; exit 2; }
fi
LLAMA_SERVER_MODEL_NAME="${LLAMA_SERVER_MODEL_NAME:-}"
LLAMA_SERVER_MODEL_PATH="${LLAMA_SERVER_MODEL_PATH:-}"
LLAMA_SERVER_PORT="${LLAMA_SERVER_PORT:-8080}"
LLAMA_SERVER_API_KEY="${LLAMA_SERVER_API_KEY:-local-llama}"
LLAMA_SERVER_IDLE_SECONDS="${LLAMA_SERVER_IDLE_SECONDS:-60}"
LLAMA_SERVER_FIT_TARGET_MIB="${LLAMA_SERVER_FIT_TARGET_MIB:-1024}"
LLAMA_SERVER_KV_CACHE_TYPE="${LLAMA_SERVER_KV_CACHE_TYPE:-q4_0}"
LLAMA_SERVER_DEVICE="${LLAMA_SERVER_DEVICE:-}"
LLAMA_SERVER_MUSE_MODEL="${LLAMA_SERVER_MUSE_MODEL:-}"
LLAMA_SERVER_MUSE_NAME="${LLAMA_SERVER_MUSE_NAME:-}"
LLAMA_SERVER_MUSE_PATH="${LLAMA_SERVER_MUSE_PATH:-}"
LLAMA_SERVER_MUSE_DRAFT_PATH="${LLAMA_SERVER_MUSE_DRAFT_PATH:-}"
LLAMA_SERVER_MUSE_SPEC_DRAFT_N_MAX="${LLAMA_SERVER_MUSE_SPEC_DRAFT_N_MAX:-3}"
LLAMA_SERVER_QWEN_UBATCH_SIZE="${LLAMA_SERVER_QWEN_UBATCH_SIZE:-512}"
LLAMA_SERVER_MUSE_UBATCH_SIZE="${LLAMA_SERVER_MUSE_UBATCH_SIZE:-256}"
[[ "$LLAMA_SERVER_QWEN_UBATCH_SIZE" =~ ^[1-9][0-9]*$ ]] || {
  echo 'LLAMA_SERVER_QWEN_UBATCH_SIZE must be a positive integer.' >&2; exit 2;
}
LLAMA_SERVER_MUSE_CONTEXT_LENGTH="${LLAMA_SERVER_MUSE_CONTEXT_LENGTH:-65536}"
if [[ -n "$LLAMA_SERVER_MUSE_MODEL" ]]; then
  [[ "$LLAMA_SERVER_MUSE_SPEC_DRAFT_N_MAX" =~ ^[1-9][0-9]*$ ]] || {
    echo 'LLAMA_SERVER_MUSE_SPEC_DRAFT_N_MAX must be a positive integer.' >&2; exit 2;
  }
  [[ "$LLAMA_SERVER_MUSE_UBATCH_SIZE" =~ ^[1-9][0-9]*$ ]] || {
    echo 'LLAMA_SERVER_MUSE_UBATCH_SIZE must be a positive integer.' >&2; exit 2;
  }
  [[ "$LLAMA_SERVER_MUSE_CONTEXT_LENGTH" =~ ^[1-9][0-9]*$ ]] || {
    echo 'LLAMA_SERVER_MUSE_CONTEXT_LENGTH must be a positive integer.' >&2; exit 2;
  }
fi
LLAMA_SERVER_OPENCODE_DEFAULT="${LLAMA_SERVER_OPENCODE_DEFAULT:-}"
OPENCODE_SKILLS=("${OPENCODE_SKILLS[@]+"${OPENCODE_SKILLS[@]}"}")
HAS_MODEL_SAMPLING_PARAMS=false
if [[ -n "$MODEL_TEMPERATURE" || -n "$MODEL_TOP_K" || -n "$MODEL_TOP_P" || -n "$MODEL_REPEAT_PENALTY" || -n "$MODEL_REPEAT_LAST_N" ]]; then
  HAS_MODEL_SAMPLING_PARAMS=true
fi
ACTIVE_MODEL="${TUNED_MODEL_NAME:-$DEFAULT_MODEL}"
AGENT_MODELS=("${MODELS[@]+"${MODELS[@]}"}" "${LOCAL_GGUF_NAMES[@]+"${LOCAL_GGUF_NAMES[@]}"}")
if [[ -n "$TUNED_MODEL_NAME" && -z "${seen_models[$TUNED_MODEL_NAME]+present}" ]]; then
  AGENT_MODELS=("$TUNED_MODEL_NAME" "${AGENT_MODELS[@]+"${AGENT_MODELS[@]}"}")
fi

if [[ "$MODE" == dry-run ]]; then
  if [[ -n "$LLAMA_SERVER_MODEL" ]]; then
    echo 'Build pinned Vulkan llama-server, select the GPU and verify both Qwen4 shards.'
    if [[ -n "$LLAMA_SERVER_MUSE_MODEL" ]]; then
      echo 'Download and verify Muse GGUF and its DFlash drafter.'
    fi
  fi
  if [[ "$RADIANCE_DEFAULT" == 1 ]]; then
    echo 'Build Radiance for gfx1200, install Muse Abliterated (16.08 GiB) and convert SC117 Qwen4 Abliterated (38.18 GiB), enable on-demand service and set OpenCode to radiance/muse15.'
  fi
  cat <<PLAN
Target: Arch Linux x86_64 with an AMD ROCm-supported GPU.
1. Run a normal full Arch upgrade and install ollama, ollama-rocm, opencode,
   Git, curl, tar, Python, PyYAML, Node.js, npm, Vulkan and build tools, ttf-jetbrains-mono-nerd,
   noto-fonts, noto-fonts-emoji (sudo pacman -Syu --needed ...).
2. Write a backed-up systemd drop-in: ROCm only, context=$CONTEXT_LENGTH,
   one parallel request, one loaded model, keep-alive=$KEEP_ALIVE,
   Flash Attention=$FLASH_ATTENTION, KV cache=$KV_CACHE_TYPE.
   Restrict ROCm to GPU UUID=$ROCM_GPU_UUID (exclude the iGPU).
   Enable and restart ollama.service (interrupts active generations).
PLAN
  if [[ ${#MODELS[@]} -gt 0 ]]; then
    echo "3. Pull these models (existing downloads are reused):"
    printf '   %s\n' "${MODELS[@]}"
  else
    echo "3. No Ollama pull models configured in MODELS."
  fi
  if [[ ${#LOCAL_GGUF_MODELS[@]} -gt 0 ]]; then
    echo "   Import local GGUF models via ollama create (if present on disk):"
    for entry in "${LOCAL_GGUF_MODELS[@]}"; do
      IFS='|' read -r gguf_name gguf_path gguf_renderer <<< "$entry"
      echo "   $gguf_name <- $gguf_path${gguf_renderer:+ (renderer=$gguf_renderer)}"
    done
  fi
  if [[ -n "$DEFAULT_MODEL" ]]; then
    if [[ -n "$TUNED_MODEL_NAME" ]]; then
      echo "   Create tuned alias $TUNED_MODEL_NAME from $DEFAULT_MODEL (num_gpu=$TUNED_MODEL_NUM_GPU, num_ctx=$CONTEXT_LENGTH, num_batch=$TUNED_MODEL_NUM_BATCH)."
    elif [[ "$HAS_MODEL_SAMPLING_PARAMS" == true ]]; then
      echo "   Bake sampling parameters into $DEFAULT_MODEL (temperature=${MODEL_TEMPERATURE:-default}, top_k=${MODEL_TOP_K:-default}, top_p=${MODEL_TOP_P:-default}, repeat_penalty=${MODEL_REPEAT_PENALTY:-default}, repeat_last_n=${MODEL_REPEAT_LAST_N:-default}, num_ctx=$CONTEXT_LENGTH)."
    fi
  fi
  cat <<PLAN
4. Install Hermes CLI (channel=$HERMES_CHANNEL) as this user (OpenCode is installed via pacman).
5. Verify local inference${ACTIVE_MODEL:+ with $ACTIVE_MODEL on ROCm GPU}.
6. Configure Hermes and OpenCode${ACTIVE_MODEL:+; Ollama default=$ACTIVE_MODEL}.
PLAN
  if [[ -n "$LLAMA_SERVER_MODEL" ]]; then
    echo "   Load on request only. Unload after $LLAMA_SERVER_IDLE_SECONDS idle seconds."
    echo "   Configure local llama-server model $LLAMA_SERVER_MODEL at http://127.0.0.1:$LLAMA_SERVER_PORT/v1 (default=$LLAMA_SERVER_DEFAULT)."
  fi
  if [[ -n "$LLAMA_SERVER_MODEL" && -n "$LLAMA_SERVER_MUSE_MODEL" ]]; then
    echo "   Prompt microbatch sizes: Qwen $LLAMA_SERVER_QWEN_UBATCH_SIZE, Muse $LLAMA_SERVER_MUSE_UBATCH_SIZE."
    echo "   Add secondary llama-server preset $LLAMA_SERVER_MUSE_MODEL (DFlash auto-loaded, selectable in OpenCode)."
  fi
  if [[ "$RADIANCE_DEFAULT" != 1 && -n "$LLAMA_SERVER_MODEL" && -n "${LLAMA_SERVER_OPENCODE_DEFAULT:-}" ]]; then
    echo "   Set OpenCode default model to llama-cpp/$LLAMA_SERVER_OPENCODE_DEFAULT."
  fi
  cat <<PLAN
   Install and activate the Hermes white theme, including both ASCII graphics.
   Enable Hermes persistent memory and past-conversation recall; preserve existing notes.
   Deploy OpenCode config (opencode.json, cli.json theme/plugins, and bundled skills).
   Set default tool output limits (500 lines / 16 KiB) and install opencode-qwen for the Qwen4 preset.
   Install and verify the bundled Rust coding agent at ~/.config/opencode/agents/local-ai.md.
   Install upstream OpenCode skills from OPENCODE_SKILLS via npx skills.
   Leave optional cloud credentials, conversation history and existing memories in place.
   Add shell PATH entries for Bash and Fish; back up changed existing files.
Other downloaded models are never deleted. No changes made by this dry run.
PLAN
  exit 0
fi

(( EUID != 0 )) || { echo 'Run as your normal user; the script uses sudo only for system changes.' >&2; exit 1; }
export PATH="$HOME/.local/bin:$PATH"
export OLLAMA_HOST=127.0.0.1:11434

prompt_openuncensored_api_key() {
  # Only prompt when running in an interactive terminal (or when OPENUNCENSORED_API_KEY_PROMPT=1 for tests).
  [[ ( -t 0 && -t 1 ) || "${OPENUNCENSORED_API_KEY_PROMPT:-0}" == 1 ]] || return 0
  local prompt_msg="Add an OpenUncensored API key for OpenCode? [y/N]: "
  if [[ -f "$HOME/.config/local-model-setup/secrets.sh" || -n "${OPENUNCENSORED_API_KEY:-}" ]]; then
    prompt_msg="Update your OpenUncensored API key for OpenCode? [y/N]: "
  fi
  local answer=""
  read -r -p "$prompt_msg" answer || return 0
  case "${answer,,}" in
    y|yes)
      local key=""
      if [[ -t 0 ]]; then
        read -r -s -p "Enter OPENUNCENSORED_API_KEY (input hidden): " key || return 0
        echo
      else
        read -r key || return 0
      fi
      if [[ -n "$key" ]]; then
        export SETUP_OPENUNCENSORED_API_KEY="$key"
        echo "OpenUncensored API key will be saved to ~/.config/local-model-setup/secrets.sh and Fish conf.d (mode 0600)."
      else
        echo "Empty key entered; skipping OpenUncensored API key."
      fi
      ;;
    *) ;;
  esac
}

configure_agents() {
  local extra_args=()
  if [[ -n "$LLAMA_SERVER_MODEL" ]]; then
    extra_args+=(--llama-server-model "$LLAMA_SERVER_MODEL"
                 --llama-server-model-name "$LLAMA_SERVER_MODEL_NAME"
                 --llama-server-model-path "$LLAMA_SERVER_MODEL_PATH"
                 --llama-server-url "http://127.0.0.1:$LLAMA_SERVER_PORT/v1"
                 --llama-server-qwen-ubatch-size "$LLAMA_SERVER_QWEN_UBATCH_SIZE"
                 --llama-server-port "$LLAMA_SERVER_PORT"
                 --llama-server-api-key "$LLAMA_SERVER_API_KEY"
                 --llama-server-idle-seconds "$LLAMA_SERVER_IDLE_SECONDS"
                 --llama-server-fit-target "$LLAMA_SERVER_FIT_TARGET_MIB"
                 --llama-server-kv-cache "$LLAMA_SERVER_KV_CACHE_TYPE"
                 --llama-server-device "$LLAMA_SERVER_DEVICE"
                 --rocm-gpu-uuid "$ROCM_GPU_UUID")
    if [[ "$LLAMA_SERVER_DEFAULT" == 1 ]]; then
      extra_args+=(--llama-server-default)
    fi
    if [[ -n "$LLAMA_SERVER_OPENCODE_DEFAULT" ]]; then
      extra_args+=(--llama-server-opencode-default "$LLAMA_SERVER_OPENCODE_DEFAULT")
    fi
    if [[ -n "$LLAMA_SERVER_MUSE_MODEL" ]]; then
      extra_args+=(--llama-server-muse-model "$LLAMA_SERVER_MUSE_MODEL"
                   --llama-server-muse-name "$LLAMA_SERVER_MUSE_NAME"
                   --llama-server-muse-path "$LLAMA_SERVER_MUSE_PATH"
                   --llama-server-muse-draft-path "$LLAMA_SERVER_MUSE_DRAFT_PATH"
                   --llama-server-muse-spec-draft-n-max "$LLAMA_SERVER_MUSE_SPEC_DRAFT_N_MAX"
                   --llama-server-muse-ubatch-size "$LLAMA_SERVER_MUSE_UBATCH_SIZE"
                   --llama-server-muse-context "$LLAMA_SERVER_MUSE_CONTEXT_LENGTH")
    fi
  fi
  /usr/bin/python "$SCRIPT_DIR/configure.py" --home "$HOME" \
    --context "$CONTEXT_LENGTH" --hermes-home "${HERMES_HOME:-$HOME/.hermes}" \
    --discover-installed --default "$ACTIVE_MODEL" --models "${AGENT_MODELS[@]+"${AGENT_MODELS[@]}"}" \
    "${extra_args[@]}" "$@"
  if [[ "${1:-}" != --check-only ]]; then
    verify_local_ai_agent
  fi
}

append_sampling_parameters() {
  local modelfile="$1"
  [[ -z "$MODEL_TEMPERATURE" ]] || printf 'PARAMETER temperature %s\n' "$MODEL_TEMPERATURE" >> "$modelfile"
  [[ -z "$MODEL_TOP_K" ]] || printf 'PARAMETER top_k %s\n' "$MODEL_TOP_K" >> "$modelfile"
  [[ -z "$MODEL_TOP_P" ]] || printf 'PARAMETER top_p %s\n' "$MODEL_TOP_P" >> "$modelfile"
  [[ -z "$MODEL_REPEAT_PENALTY" ]] || printf 'PARAMETER repeat_penalty %s\n' "$MODEL_REPEAT_PENALTY" >> "$modelfile"
  [[ -z "$MODEL_REPEAT_LAST_N" ]] || printf 'PARAMETER repeat_last_n %s\n' "$MODEL_REPEAT_LAST_N" >> "$modelfile"
}

create_tuned_model() {
  [[ -n "$DEFAULT_MODEL" ]] || return 0
  if [[ -n "$TUNED_MODEL_NAME" ]]; then
    echo "Creating tuned Ollama alias $TUNED_MODEL_NAME from $DEFAULT_MODEL..."
    cat > "$temp_dir/Modelfile.tuned" <<MODELFILE
FROM $DEFAULT_MODEL
PARAMETER num_gpu $TUNED_MODEL_NUM_GPU
PARAMETER num_ctx $CONTEXT_LENGTH
PARAMETER num_batch $TUNED_MODEL_NUM_BATCH
MODELFILE
    append_sampling_parameters "$temp_dir/Modelfile.tuned"
    ollama create "$TUNED_MODEL_NAME" -f "$temp_dir/Modelfile.tuned"
    ollama stop "$TUNED_MODEL_NAME" >/dev/null 2>&1 || true
    return 0
  fi

  [[ "$HAS_MODEL_SAMPLING_PARAMS" == true ]] || return 0
  local backup="${DEFAULT_MODEL}-setup-backup"
  echo "Applying sampling parameters to $DEFAULT_MODEL..."
  ollama cp "$DEFAULT_MODEL" "$backup"
  cat > "$temp_dir/Modelfile.tuned" <<MODELFILE
FROM $backup
PARAMETER num_ctx $CONTEXT_LENGTH
MODELFILE
  append_sampling_parameters "$temp_dir/Modelfile.tuned"
  if ollama create "$DEFAULT_MODEL" -f "$temp_dir/Modelfile.tuned"; then
    ollama rm "$backup" >/dev/null 2>&1 || true
    ollama stop "$DEFAULT_MODEL" >/dev/null 2>&1 || true
  else
    echo "Warning: keeping backup tag $backup after failed ollama create." >&2
    return 1
  fi
}

select_vulkan_device() {
  [[ -n "$LLAMA_SERVER_MODEL" && "$LLAMA_SERVER_DEVICE" == auto ]] || return 0
  local server="$HOME/.local/bin/llama-server"
  local -a devices
  if [[ ! -x "$server" && "$MODE" != install ]]; then
    LLAMA_SERVER_DEVICE=""
    return
  fi
  mapfile -t devices < <("$server" --list-devices |
    awk '/Vulkan[0-9]+:.*9060 XT/ {sub(/:$/, "", $1); print $1}')
  if (( ${#devices[@]} != 1 )); then
    echo 'Cannot identify a unique RX 9060 XT. Check llama-server --list-devices or set LLAMA_SERVER_DEVICE in config.sh.' >&2
    exit 1
  fi
  LLAMA_SERVER_DEVICE=${devices[0]}
}

if [[ "$MODE" == configure-only ]]; then
  select_vulkan_device
  prompt_openuncensored_api_key
  configure_agents
  echo 'Hermes and OpenCode settings updated. Ollama service context and model downloads were not changed.'
  echo 'Start a new Hermes session (/new) to load memory and recall instructions.'
  exit 0
fi

[[ -f /etc/arch-release && $(uname -m) == x86_64 ]] || {
  echo 'This installer targets Arch Linux x86_64. It does not support other distributions.' >&2; exit 1;
}
command -v sudo >/dev/null || { echo 'Install/configure sudo first.' >&2; exit 1; }

temp_dir=$(mktemp -d)
trap 'rm -rf -- "$temp_dir"' EXIT
trap 'echo "Setup stopped at line $LINENO. Fix the reported error and rerun; completed downloads are reused." >&2' ERR

if [[ "$MODE" == install ]]; then
  systemctl --user show-environment >/dev/null
  echo 'Installing system packages with a full Arch upgrade (pacman will show its normal confirmation)...'
  radiance_deps=()
  if [[ "$RADIANCE_DEFAULT" == 1 ]]; then
    radiance_deps=(hip-runtime-amd rocm-device-libs rocm-llvm ffmpeg pkgconf)
  fi
  sudo pacman -Syu --needed "${radiance_deps[@]}" ollama ollama-rocm opencode git curl tar python python-yaml \
    ttf-jetbrains-mono-nerd noto-fonts noto-fonts-emoji nodejs npm cmake ninja gcc make \
    shaderc vulkan-headers spirv-headers vulkan-icd-loader vulkan-radeon
  if [[ -n "$LLAMA_SERVER_MODEL" ]]; then
    bash "$SCRIPT_DIR/install_llama.sh"
  fi
fi

select_vulkan_device
# Fail on missing dependencies or invalid agent files before restarting Ollama.
configure_agents --check-only
command -v curl >/dev/null || { echo 'curl is required.' >&2; exit 1; }
command -v ollama >/dev/null || { echo 'ollama is required.' >&2; exit 1; }

if [[ "$MODE" == install && -n "$LLAMA_SERVER_MODEL" ]]; then
  weights=("$LLAMA_SERVER_MODEL_PATH")
  if [[ -n "$LLAMA_SERVER_MUSE_MODEL" ]]; then
    weights+=("$LLAMA_SERVER_MUSE_PATH" "$LLAMA_SERVER_MUSE_DRAFT_PATH")
  fi
  /usr/bin/python "$SCRIPT_DIR/provision_models.py" "${weights[@]}"
fi

echo 'Configuring the system Ollama service for ROCm...'
cat > "$temp_dir/ollama.conf" <<CONF
# Managed by LocalModelSetupScript/config.sh. Change that file and rerun setup.
[Service]
Environment="OLLAMA_HOST=127.0.0.1:11434"
Environment="OLLAMA_VULKAN=0"
Environment="ROCR_VISIBLE_DEVICES=$ROCM_GPU_UUID"
Environment="OLLAMA_CONTEXT_LENGTH=$CONTEXT_LENGTH"
Environment="OLLAMA_NUM_PARALLEL=1"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_KEEP_ALIVE=$KEEP_ALIVE"
Environment="OLLAMA_FLASH_ATTENTION=$FLASH_ATTENTION"
Environment="OLLAMA_KV_CACHE_TYPE=$KV_CACHE_TYPE"
CONF
# Sort after existing context.conf and the older 90-local-model-setup.conf.
dropin=/etc/systemd/system/ollama.service.d/zz-local-model-setup.conf
sudo install -d -m 0755 /etc/systemd/system/ollama.service.d
if sudo test -e "$dropin" && ! sudo cmp -s "$temp_dir/ollama.conf" "$dropin"; then
  sudo cp -p -- "$dropin" "$dropin.backup-$(date +%Y%m%d-%H%M%S-%N)"
fi
sudo install -m 0644 "$temp_dir/ollama.conf" "$dropin"
sudo systemctl daemon-reload
sudo systemctl enable ollama.service
sudo systemctl restart ollama.service
ready=false
for ((attempt=0; attempt<60; attempt++)); do
  if curl --noproxy '*' --connect-timeout 2 --max-time 5 --fail --silent http://127.0.0.1:11434/api/version >/dev/null; then
    ready=true
    break
  fi
  sleep 1
done
[[ "$ready" == true ]] || { echo 'Ollama failed to start. Run: journalctl -u ollama -n 100' >&2; exit 1; }
if [[ "$MODE" == tune-only ]]; then
  create_tuned_model
  # Verify the service before updating the agent settings.
  if [[ -n "$ACTIVE_MODEL" ]]; then
    /usr/bin/python "$SCRIPT_DIR/verify.py" --model "$ACTIVE_MODEL" --context "$CONTEXT_LENGTH" \
      --kv-cache "$KV_CACHE_TYPE" --flash-attention "$FLASH_ATTENTION" \
      --gpu-uuid "$ROCM_GPU_UUID"
  fi
  configure_agents
  if [[ -n "$LLAMA_SERVER_MODEL" && -x "$HOME/.local/bin/llama-server" && -f "$LLAMA_SERVER_MODEL_PATH" ]]; then
    systemctl --user daemon-reload >/dev/null 2>&1 && systemctl --user enable --now qwen4-llama.service >/dev/null 2>&1 && systemctl --user restart qwen4-llama.service >/dev/null 2>&1 || true
  fi
  echo 'Tuning applied. Restart Hermes; start a new session after changing context limits.'
  exit 0
fi

import_local_gguf_models() {
  local entry gguf_name gguf_path gguf_renderer mf
  for entry in "${LOCAL_GGUF_MODELS[@]+"${LOCAL_GGUF_MODELS[@]}"}"; do
    IFS='|' read -r gguf_name gguf_path gguf_renderer <<< "$entry"
    if [[ ! -f "$gguf_path" ]]; then
      echo "Skipping local GGUF model $gguf_name (file not found at $gguf_path)." >&2
      continue
    fi
    echo "Importing local GGUF model $gguf_name from $gguf_path..."
    mf="$temp_dir/Modelfile.${gguf_name//[^A-Za-z0-9._-]/_}"
    printf 'FROM %s\n' "$gguf_path" > "$mf"
    if [[ -n "$gguf_renderer" ]]; then
      printf 'TEMPLATE {{ .Prompt }}\nRENDERER %s\nPARSER %s\n' "$gguf_renderer" "$gguf_renderer" >> "$mf"
      if [[ "$gguf_renderer" == gemma4 ]]; then
        printf 'PARAMETER stop <turn|>\n' >> "$mf"
      fi
    fi
    printf 'PARAMETER num_ctx %s\n' "$CONTEXT_LENGTH" >> "$mf"
    append_sampling_parameters "$mf"
    ollama create "$gguf_name" -f "$mf"
    ollama stop "$gguf_name" >/dev/null 2>&1 || true
  done
}

if [[ ${#MODELS[@]} -gt 0 ]]; then
  echo 'Pulling the models listed in config.sh...'
  for model in "${MODELS[@]}"; do
    ollama pull "$model"
  done
fi
import_local_gguf_models
create_tuned_model

echo 'Installing Hermes Agent for the current user...'
curl --connect-timeout 15 --max-time 120 --retry 2 --fail --show-error --location https://hermes-agent.nousresearch.com/install.sh \
  --output "$temp_dir/hermes-install.sh"
bash "$temp_dir/hermes-install.sh" --channel "$HERMES_CHANNEL" --non-interactive
echo 'Checking the installed programs, models and GPU inference...'
hermes --version
opencode --version
ollama list
if [[ -n "$ACTIVE_MODEL" ]]; then
  /usr/bin/python "$SCRIPT_DIR/verify.py" --model "$ACTIVE_MODEL" --context "$CONTEXT_LENGTH" \
      --kv-cache "$KV_CACHE_TYPE" --flash-attention "$FLASH_ATTENTION" \
      --gpu-uuid "$ROCM_GPU_UUID"
fi
install_opencode_skills() {
  (( ${#OPENCODE_SKILLS[@]} > 0 )) || return 0
  if ! command -v npx >/dev/null 2>&1; then
    echo 'npm did not provide npx. Cannot install OpenCode skills.' >&2
    return 1
  fi
  local entry repo skill_csv skill
  local -a skill_list missing_args
  for entry in "${OPENCODE_SKILLS[@]}"; do
    IFS='|' read -r repo skill_csv <<< "$entry"
    [[ -n "$repo" && -n "$skill_csv" ]] || continue
    IFS=',' read -r -a skill_list <<< "$skill_csv"
    missing_args=()
    for skill in "${skill_list[@]}"; do
      [[ -n "$skill" ]] || continue
      if [[ ! -d "$HOME/.agents/skills/$skill" ]]; then
        missing_args+=(--skill "$skill")
      fi
    done
    if (( ${#missing_args[@]} > 0 )); then
      echo "Installing OpenCode skills from $repo..."
      npx --yes skills add "$repo" -g -y -a opencode "${missing_args[@]}"
    fi
  done
}

if [[ "$RADIANCE_DEFAULT" == 1 ]]; then
  RADIANCE_GPU="$ROCM_GPU_UUID" bash "$SCRIPT_DIR/radiance/install.sh"
fi
# Publish matching agent settings only after the server passes verification.
configure_agents
install_opencode_skills
if [[ -n "$LLAMA_SERVER_MODEL" ]]; then
  systemctl --user daemon-reload
  systemctl --user enable qwen4-llama.service
  systemctl --user restart qwen4-llama.service
  curl --noproxy '*' -fsS --retry 10 --retry-connrefused --retry-delay 1 --max-time 5 \
    "http://127.0.0.1:$LLAMA_SERVER_PORT/v1/models" |
    /usr/bin/python -c 'import json, sys
models = {m["id"] for m in json.load(sys.stdin)["data"]}
missing = set(filter(None, sys.argv[1:])) - models
if missing:
    sys.exit(f"Missing router models: {missing}")' "$LLAMA_SERVER_MODEL" "$LLAMA_SERVER_MUSE_MODEL"
  systemctl --user is-active --quiet qwen4-llama.service
fi
echo 'Setup complete. Select JetBrainsMono Nerd Font Mono in your terminal font settings.'
echo 'Restart your terminal and run hermes or opencode in your project directory.'

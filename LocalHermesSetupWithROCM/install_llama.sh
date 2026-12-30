#!/usr/bin/env bash
# Keep the managed build separate from any developer checkout.
set -Eeuo pipefail
revision=35af7e78df2b709f48536c5b9d518ae0e123360b
src="$HOME/.local/share/local-model-setup/llama.cpp-$revision"
server="$HOME/.local/bin/llama-server"
mkdir -p "$src" "$HOME/.local/bin"
if [[ ! -d "$src/.git" ]]; then
  git init -q "$src"
fi
if ! git -C "$src" rev-parse --verify HEAD >/dev/null 2>&1; then
  git -C "$src" fetch --depth 1 https://github.com/ggml-org/llama.cpp.git "$revision"
  git -C "$src" checkout --detach "$revision"
fi
[[ $(git -C "$src" rev-parse HEAD) == "$revision" ]] || {
  echo "Unexpected llama.cpp revision in $src" >&2
  exit 1
}
cmake -S "$src" -B "$src/build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DGGML_VULKAN=ON -DGGML_NATIVE=ON
cmake --build "$src/build" --target llama-server -j 4
binary="$src/build/bin/llama-server"
"$binary" --version
if [[ ! "$server" -ef "$binary" ]]; then
  if [[ -f "$server" || -L "$server" ]]; then
    mv -T "$server" "$server.backup-$(date +%Y%m%d-%H%M%S-%N)"
  fi
  ln -sT "$binary" "$server"
fi

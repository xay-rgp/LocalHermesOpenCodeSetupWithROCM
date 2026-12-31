#!/usr/bin/env bash
set -Eeuo pipefail
src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root="$HOME/AI/radiance-test"
revision=9de96b5faed138c869a36611e8f269d229454c4c
mkdir -p "$root" "$HOME/.config/systemd/user"
cd "$root"
if [[ ! -d engine/.git ]]; then
  git clone --depth 1 --branch v2.14.0 https://git.stilldeadco.de/radiance/radiance-ro engine
fi
[[ $(git -C engine rev-parse HEAD) == "$revision" ]] || { echo "Unexpected Radiance revision in $root/engine" >&2; exit 1; }
if ! git -C engine apply --reverse --check "$src/muse-embedding.patch" 2>/dev/null; then
  git -C engine apply "$src/muse-embedding.patch"
fi
export PATH="/opt/rocm/bin:$PATH"
cmake -S engine -B engine/build -G Ninja -DRAD_GPU_TARGETS=gfx1200 -DCMAKE_BUILD_TYPE=Release
nice -n 10 ninja -C engine/build -j 7 radiance museglimmer libref libgeneric libr4d libavx libquant
read -r digest model < "$src/model.sha256"
if [[ ! -f "$model" ]]; then
  url=https://huggingface.co/AlwaysFartin/Muse-Glimmer-1.5-Unc-IQ3S-GPTQ-DFlash2/resolve/62c54ef5eb67cdb1d47ecb02aea7b3f3c0fdca8b/$model
  curl -fL --retry 4 -C - "$url" -o "$model.part"
  printf '%s  %s.part\n' "$digest" "$model" | sha256sum -c -
  mv "$model.part" "$model"
else
  sha256sum -c "$src/model.sha256"
fi
install -m644 "$src/model.sha256" .
install -m755 "$src/run.sh" .
if [[ -n ${RADIANCE_GPU:-} ]]; then
  [[ "$RADIANCE_GPU" =~ ^GPU-[[:xdigit:]]{16}$ ]] || exit 2
  sed -i "s/^export ROCR_VISIBLE_DEVICES=.*/export ROCR_VISIBLE_DEVICES=$RADIANCE_GPU/" run.sh
fi
RAD_CONFIG="$src/opencode.yaml" ./run.sh --check
/usr/bin/python -B "$src/qwen.py" --fleet-only
install -m644 "$src/radiance-muse.service" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable radiance-muse.service
systemctl --user restart radiance-muse.service
for i in {1..60}; do
  if curl -fs --noproxy '*' --max-time 2 http://127.0.0.1:18893/health >/dev/null && systemctl --user is-active --quiet radiance-muse.service; then
    curl -fsS --noproxy '*' --max-time 10 http://127.0.0.1:18893/v1/models |
      /usr/bin/python -c 'import json, sys
ids = {m["id"] for m in json.load(sys.stdin)["data"]}
if not {"muse15", "qwen4"} <= ids:
    sys.exit("Radiance must list both Muse and Qwen4")'
    # A cold health check only verifies the listener. Exercise the actual model.
    curl -fsS --noproxy '*' --max-time 180 http://127.0.0.1:18893/v1/chat/completions \
      -H 'Content-Type: application/json' \
      -d '{"model":"muse15","messages":[{"role":"user","content":"Reply with OK."}],"temperature":0,"max_tokens":256}' |
      /usr/bin/python -c 'import json, sys
reply = json.load(sys.stdin)["choices"][0]["message"]["content"]
if not reply or not reply.strip():
    raise SystemExit("Radiance returned no text")
print("Radiance generation verified")'
    # Retire only the exact previous stock model after successful generation.
    old_hash=c0aa90eaa0af278cd5c0ae21aa7383f93234df605a51bdee65121f6b34f2fcd9
    if [[ -f glimmer.rad && ! -L glimmer.rad ]] &&
       printf '%s  glimmer.rad\n' "$old_hash" | sha256sum --status -c -; then
      rm -- glimmer.rad
    fi
    exit 0
  fi
  sleep 1
done
journalctl --user -u radiance-muse.service -n 20 --no-pager
exit 1

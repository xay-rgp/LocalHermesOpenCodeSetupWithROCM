#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
export ROCR_VISIBLE_DEVICES=0
export RADIANCE_HOME="$PWD/engine/build/radiance_home"
exec engine/build/bin/radiance --config "${RAD_CONFIG:-radiance.yaml}" "$@"

#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
arch="${1:?usage: fetch_wheels.sh x86_64|aarch64}"
case "$arch" in
  x86_64) platforms=(--platform manylinux_2_28_x86_64 --platform manylinux2014_x86_64) ;;
  aarch64) platforms=(--platform manylinux_2_28_aarch64 --platform manylinux2014_aarch64) ;;
  *) echo 'unsupported architecture' >&2; exit 2 ;;
esac
mkdir -p "vendor/wheels/$arch"
python -m pip download --only-binary=:all: --require-hashes --implementation cp --python-version 311 --abi cp311 "${platforms[@]}" -r requirements.lock -d "vendor/wheels/$arch"

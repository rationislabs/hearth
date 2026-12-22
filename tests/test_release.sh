#!/usr/bin/env bash
# release.yml publishes one image for amd64 and arm64 (Raspberry Pi, Apple
# Silicon). The repo allows only GitHub-owned actions plus setup-uv and
# login-action, so QEMU comes from a binfmt image pinned by digest and the
# build uses the runner's own docker buildx.
#
#     bash tests/test_release.sh
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WF="$ROOT/.github/workflows/release.yml"
fail=0
check() { if eval "$2"; then echo "  ok  $1"; else echo "  FAIL $1"; fail=1; fi; }

check "release builds linux/amd64 and linux/arm64" \
  "grep -q -- '--platform linux/amd64,linux/arm64' '$WF'"
check "QEMU comes from tonistiigi/binfmt pinned by digest" \
  "grep -qE 'tonistiigi/binfmt(:[^@ ]+)?@sha256:[0-9a-f]{64} --install arm64' '$WF'"
check "no docker/setup-qemu-action or setup-buildx-action (not allowed here)" \
  "! grep -qE 'docker/setup-(qemu|buildx)-action' '$WF'"
check "the multi-arch build pushes" \
  "grep -q 'docker buildx build --platform linux/amd64,linux/arm64' '$WF' && grep -q -- '--push' '$WF'"

[ $fail -eq 0 ] && echo "release checks passed" || echo "release checks FAILED"
exit $fail

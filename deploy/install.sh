#!/usr/bin/env bash
# Adds the `sayli` command on Debian/Ubuntu. Run as root: bash deploy/install.sh
# Remove it again with: rm /usr/local/bin/sayli
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run this as root." >&2; exit 1; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN="${SAYLI_BIN:-/usr/local/bin}"     # where the command goes
need=()
for p in python3 git curl openssl jq; do command -v "$p" >/dev/null || need+=("$p"); done
command -v node >/dev/null || need+=(nodejs)
if [ ${#need[@]} -gt 0 ]; then
  echo "Installing: ${need[*]}"
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${need[@]}"
fi
printf '#!/bin/sh\nPYTHONPATH=%q exec python3 -m sayli "$@"\n' "$HERE" > "$BIN/sayli"
chmod 755 "$BIN/sayli"
"$BIN/sayli" doctor

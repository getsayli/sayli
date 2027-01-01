#!/usr/bin/env bash
# Adds the `sayli` command on Debian/Ubuntu: bash deploy/install.sh
# Remove it again with: sudo rm /usr/local/bin/sayli
set -euo pipefail
[ "$(uname -s)" = Linux ] || { echo "SAYLI needs Linux (this is $(uname -s))." >&2; exit 1; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ "$(id -u)" != 0 ]; then
  command -v sudo >/dev/null || { echo "Run this as root." >&2; exit 1; }
  echo "SAYLI needs root to install and to build its sandbox. Using sudo."
  exec sudo bash "$HERE/deploy/install.sh"
fi
BIN="${SAYLI_BIN:-/usr/local/bin}"     # where the command goes
need=()
for p in python3 git curl openssl jq; do command -v "$p" >/dev/null || need+=("$p"); done
command -v node >/dev/null || need+=(nodejs)
if [ ${#need[@]} -gt 0 ]; then
  command -v apt-get >/dev/null || { echo "Install these first, then run this again: ${need[*]}" >&2; exit 1; }
  echo "Installing: ${need[*]}"
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${need[@]}"
fi
{
  printf '#!/usr/bin/env bash\n# SAYLI needs root to build its sandbox; the skills it tests never run as root.\n'
  printf 'run=(python3 -I -B %q "$@")\n' "$HERE/deploy/sayli.py"
  cat <<'W'
[ "$(id -u)" != 0 ] || exec "${run[@]}"
[ -z "${ANTHROPIC_API_KEY:-}" ] || exec sudo --preserve-env=ANTHROPIC_API_KEY "${run[@]}"
exec sudo "${run[@]}"
W
} > "$BIN/sayli"
chmod 755 "$BIN/sayli"
"$BIN/sayli" doctor

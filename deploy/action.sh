#!/usr/bin/env bash
# The body of action.yml. Inputs arrive as SAYLI_* variables, never as shell text.
set -euo pipefail
args=(--fail-on "${SAYLI_FAIL_ON:-leak}")
[ -z "${SAYLI_SKILL:-}" ] || args+=("--skill=$SAYLI_SKILL")
[ -z "${SAYLI_VAR:-}" ] || args+=("--var=$SAYLI_VAR")
[ -z "${SAYLI_LOCK:-}" ] || args+=("--lock=$SAYLI_LOCK")
[ -z "${SAYLI_OUT:-}" ] || args+=("--out=$SAYLI_OUT")
while IFS= read -r line; do
  [ -z "$line" ] || args+=("--allow=$line")
done <<<"${SAYLI_ALLOW:-}"
# A folder of its own: in /tmp itself, Linux stops root from writing a file another user made.
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
out="$tmp/summary.md"
: > "$out"
as_root=()
[ "$(id -u)" = 0 ] || as_root=(sudo -n)
# Only PATH crosses into the root command: no token of the workflow does.
code=0
"${as_root[@]}" env -i PATH="$PATH:/usr/sbin:/sbin" python3 -I -B "$SAYLI_HOME/deploy/sayli.py" test "${args[@]}" \
  --markdown "$out" -- "$(cd "${SAYLI_SOURCE:-.}" && pwd)" || code=$?
[ -z "${GITHUB_STEP_SUMMARY:-}" ] || cat "$out" >> "$GITHUB_STEP_SUMMARY"
exit "$code"

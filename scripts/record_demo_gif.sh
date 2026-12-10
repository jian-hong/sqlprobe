#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TAPE_SRC="$ROOT/benchmarks/demo.tape.yaml"
TAPE_RUN="$(mktemp /tmp/sqlprobe-demo-XXXX.tape)"
trap 'rm -f "$TAPE_RUN"' EXIT
sed "s|REPO_ROOT_PLACEHOLDER|$ROOT|g" "$TAPE_SRC" >"$TAPE_RUN"
export PATH="$ROOT/.venv/bin:${PATH:-}"
if ! command -v vhs >/dev/null 2>&1; then
  if [[ -x "$ROOT/.bin/vhs" ]]; then
    export PATH="$ROOT/.bin:$PATH"
  else
    echo "vhs not found; install from https://github.com/charmbracelet/vhs" >&2
    exit 1
  fi
fi
python "$ROOT/scripts/create_demo_db.py"
(
  cd "$ROOT"
  vhs "$TAPE_RUN"
)
echo "Recorded $ROOT/assets/demo.gif"
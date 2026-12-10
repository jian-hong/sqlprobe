#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TAPE_SRC="$ROOT/benchmarks/demo.tape.yaml"
TAPE_RUN="$(mktemp /tmp/sqlprobe-demo-XXXX.tape)"
trap 'rm -f "$TAPE_RUN"' EXIT

if [[ ! -x "$ROOT/.venv/bin/sqlprobe" ]]; then
  python3 -m venv "$ROOT/.venv"
  "$ROOT/.venv/bin/pip" install -q -e "${ROOT}[dev]"
fi
PYTHON_BIN="$ROOT/.venv/bin/python"
SQLPROBE_BIN="$ROOT/.venv/bin/sqlprobe"

sed -e "s|REPO_ROOT_PLACEHOLDER|$ROOT|g" \
  -e "s|PYTHON_BIN_PLACEHOLDER|$PYTHON_BIN|g" \
  -e "s|SQLPROBE_BIN_PLACEHOLDER|$SQLPROBE_BIN|g" \
  "$TAPE_SRC" >"$TAPE_RUN"

export PATH="$ROOT/.venv/bin:${PATH:-}"
if ! command -v vhs >/dev/null 2>&1; then
  if [[ -x "$ROOT/.bin/vhs" ]]; then
    export PATH="$ROOT/.bin:$PATH"
  else
    echo "vhs not found; install from https://github.com/charmbracelet/vhs" >&2
    exit 1
  fi
fi
"$PYTHON_BIN" "$ROOT/scripts/create_demo_db.py"
(
  cd "$ROOT"
  vhs "$TAPE_RUN"
)
echo "Recorded $ROOT/assets/demo.gif"
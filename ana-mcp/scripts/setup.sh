#!/usr/bin/env bash
#
# One-command setup for ana-mcp.
#
#   ./scripts/setup.sh                  # create venv, install deps, verify
#   ./scripts/setup.sh --register-opencode
#
# --register-opencode adds/updates the `ana` entry in
# ~/.config/opencode/opencode.json (backing the file up first).

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/mcp/.venv"
REQ="$ROOT/mcp/requirements.txt"
PY="${PYTHON:-python3}"
REGISTER=0

for arg in "$@"; do
  case "$arg" in
    --register-opencode) REGISTER=1 ;;
    -h|--help)
      sed -n '2,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

step "ana-mcp setup"
echo "    root:  $ROOT"
echo "    python: $("$PY" -V 2>&1 || echo 'not found')"

command -v "$PY" >/dev/null 2>&1 || {
  echo "error: python3 not found; install Python 3.10+ first" >&2; exit 1; }
"$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "error: Python 3.10+ required, found $("$PY" -V 2>&1)" >&2; exit 1; }

if [ ! -d "$VENV" ]; then
  step "creating virtualenv"
  if command -v uv >/dev/null 2>&1; then
    uv venv "$VENV" --python "$PY" >/dev/null
    echo "    created with uv"
  else
    "$PY" -m venv "$VENV"
    echo "    created with venv"
  fi
else
  step "virtualenv already exists"
fi

step "installing dependencies"
if command -v uv >/dev/null 2>&1; then
  uv pip install --python "$VENV/bin/python" -q -r "$REQ"
else
  "$VENV/bin/python" -m pip install -q --upgrade pip
  "$VENV/bin/python" -m pip install -q -r "$REQ"
fi
echo "    mcp + httpx installed"

step "verifying the server imports"
PYTHONPATH="$ROOT/mcp" "$VENV/bin/python" - <<'PY'
import sys
import server  # noqa: F401  (builds the tool registry, no network)
from mcp.server.mcpserver import MCPServer
print(f"    server module OK ({sys.version.split()[0]})")
PY

step "running offline tests"
"$VENV/bin/python" "$ROOT/tests/test_parsers.py" 2>&1 | tail -3

if [ "$REGISTER" -eq 1 ]; then
  step "registering with opencode"
  "$VENV/bin/python" - "$ROOT" <<'PY'
import json, os, shutil, sys
from pathlib import Path

root = Path(sys.argv[1])
cfg = Path(os.environ.get("OPENCODE_CONFIG", Path.home() / ".config/opencode/opencode.json"))
entry = {
    "type": "local",
    "command": [str(root / "mcp/.venv/bin/python"), str(root / "mcp/server.py")],
    "environment": {"ANA_MIN_GAP": "1.0"},
    "timeout": {"startup": 30000, "execution": 600000},
}

if cfg.exists():
    data = json.loads(cfg.read_text())
    backup = cfg.with_suffix(".json.bak")
    shutil.copy2(cfg, backup)
    print(f"    backed up to {backup}")
else:
    cfg.parent.mkdir(parents=True, exist_ok=True)
    data = {"$schema": "https://opencode.ai/config.json"}
    print("    created a new config")

data.setdefault("mcp", {}).setdefault("servers", {})["ana"] = entry
cfg.write_text(json.dumps(data, indent=2) + "\n")
print(f"    registered 'ana' in {cfg}")
PY
fi

step "done"
cat <<EOF
    CLI (no venv needed):
      python3 $ROOT/cli/ana.py search DEL NRT 2026-12-25
      python3 $ROOT/cli/ana.py selftest

    MCP server:
      $VENV/bin/python $ROOT/mcp/server.py

    Register it (opencode / Claude Desktop):
      {"ana": {"type": "local",
               "command": ["$VENV/bin/python", "$ROOT/mcp/server.py"]}}

    Re-run with --register-opencode to write that entry for you.
EOF

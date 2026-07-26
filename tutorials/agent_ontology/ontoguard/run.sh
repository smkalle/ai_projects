#!/usr/bin/env bash
#
# Launch the OntoGuard UI.
#   ./run.sh              default port 8501
#   PORT=9000 ./run.sh    custom port
#
set -euo pipefail

VENV="${ONTO_VENV:-$HOME/.venvs/ontoguard}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${PORT:-8501}"

if [[ -d "$VENV" ]]; then
    # shellcheck disable=SC1091
    source "$VENV/bin/activate"
else
    echo "[!] No venv at $VENV — run ./install.sh first" >&2
    exit 1
fi

cd "$ROOT"

# On UserLAnd / proot, bind to 0.0.0.0 so the Android browser can reach it,
# and skip the usage-stats phone-home.
exec streamlit run streamlit_app.py \
    --server.port "$PORT" \
    --server.address 0.0.0.0 \
    --server.headless true \
    --browser.gatherUsageStats false

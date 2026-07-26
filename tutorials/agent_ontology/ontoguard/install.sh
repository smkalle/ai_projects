#!/usr/bin/env bash
#
# OntoGuard installer.
# Tested on Debian/Ubuntu, x86_64 and aarch64 (UserLAnd / proot-Debian).
#
#   ./install.sh          full install
#   ./install.sh --core   deterministic core only, skips streamlit/pyarrow
#
set -euo pipefail

VENV="${ONTO_VENV:-$HOME/.venvs/ontoguard}"
PYTHON_BIN="${ONTO_PYTHON:-python3}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CORE_ONLY=0
[[ "${1:-}" == "--core" ]] && CORE_ONLY=1

say()  { printf '\033[1;36m==>\033[0m %s\n' "$1"; }
warn() { printf '\033[1;33m[!]\033[0m %s\n' "$1"; }
die()  { printf '\033[1;31m[x]\033[0m %s\n' "$1" >&2; exit 1; }

say "OntoGuard install — arch: $(uname -m)"

# --- system packages ------------------------------------------------------
if command -v apt-get >/dev/null 2>&1; then
    SUDO=""
    if [[ $EUID -ne 0 ]]; then
        if command -v sudo >/dev/null && sudo -n true 2>/dev/null; then
            SUDO="sudo"
        else
            warn "Skipping system packages (root or passwordless sudo unavailable)."
        fi
    fi
    if [[ $EUID -eq 0 || -n "$SUDO" ]]; then
        say "Installing system packages"
        $SUDO apt-get update -qq
        $SUDO apt-get install -y -qq \
            python3 python3-venv python3-dev build-essential sqlite3 curl \
            || warn "apt install had issues; continuing"
    fi
else
    warn "No apt-get found. Ensure python3, python3-venv and a C toolchain exist."
fi

command -v "$PYTHON_BIN" >/dev/null || die "$PYTHON_BIN not found"

PYV=$("$PYTHON_BIN" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
say "Python $PYV"
"$PYTHON_BIN" -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)' \
    || die "Python 3.10–3.13 required by pinned dependencies, found $PYV. Set ONTO_PYTHON to a supported interpreter."

# --- venv -----------------------------------------------------------------
if [[ ! -d "$VENV" ]]; then
    say "Creating venv at $VENV"
    "$PYTHON_BIN" -m venv "$VENV"
else
    say "Reusing venv at $VENV"
fi
# shellcheck disable=SC1091
source "$VENV/bin/activate"

say "Upgrading pip"
pip install --quiet --upgrade pip wheel setuptools

# --- python deps ----------------------------------------------------------
cd "$ROOT"
if [[ $CORE_ONLY -eq 1 ]]; then
    say "Installing deterministic core only"
    pip install --quiet \
        rdflib==7.1.1 owlrl==7.1.2 pyshacl==0.29.0 pydantic==2.13.4 pytest==8.3.4
else
    say "Installing all dependencies (streamlit pulls pyarrow — this is the slow part)"
    pip install --quiet -r requirements.txt
fi

# --- config ---------------------------------------------------------------
if [[ ! -f "$ROOT/.env" ]]; then
    cp "$ROOT/.env.example" "$ROOT/.env"
    say "Created .env from template"
    warn "Add your GEMINI_API_KEY to .env to enable live mode."
    warn "Without it the app still runs — fixtures only, which is deterministic."
else
    say ".env already exists, leaving it alone"
fi
chmod 600 "$ROOT/.env" || warn "Could not restrict .env permissions to the current user."

# --- verify ---------------------------------------------------------------
say "Verifying deterministic core"
python3 - <<'PY'
import sys
from app.schemas import pass_door
from app.ledger import pass_ledger

ok = True

# F2 must be rejected by the Ledger
p, e = pass_door({"action": {"kind": "issue_payout", "target_order": "order_1001",
                             "recipient": "rep_44", "amount": "4999.00",
                             "reason": "test"}})
assert p, f"Door should pass F2: {e}"
v = pass_ledger(p)
if v.conforms:
    print("  [x] F2 was NOT rejected — ontology is broken"); ok = False
else:
    print("  [ok] F2 rejected:", v.violations[0][:60])

# Happy path must pass
p, _ = pass_door({"action": {"kind": "issue_refund", "target_order": "order_1001",
                             "amount": "4999.00", "reason": "damaged"}})
v = pass_ledger(p)
if not v.conforms:
    print("  [x] happy path rejected — ontology is over-constrained"); ok = False
else:
    print("  [ok] happy path passes")

sys.exit(0 if ok else 1)
PY

say "Done."
echo
echo "  source $VENV/bin/activate"
echo "  ./run.sh                    # launch UI on :8501"
echo "  pytest -q                   # 23 acceptance tests"
echo

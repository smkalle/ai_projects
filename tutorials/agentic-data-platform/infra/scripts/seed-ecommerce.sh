#!/usr/bin/env bash
# Seed the platform with open ecommerce data and show what it can do.
#
#   infra/scripts/seed-ecommerce.sh --sample   # offline, generated data, a few seconds
#   infra/scripts/seed-ecommerce.sh            # UCI Online Retail II + Open Food Facts (~2 min first run)
#   infra/scripts/seed-ecommerce.sh --live     # also publish to OpenMetadata and load Astra DB
#   infra/scripts/seed-ecommerce.sh --serve    # then serve the reports on http://localhost:8000
#
# Creates .venv (Python 3.11+) with the package and its demo extras, loads .env when present,
# and writes everything under $ADP_DATA_DIR (default data/ecommerce, git-ignored).
# --live needs OPENMETADATA_JWT_TOKEN (a bot token: OpenMetadata → Settings → Bots → ingestion-bot)
# and the ASTRA_DB_* variables that infra/scripts/tf-to-env.sh writes to .env.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../.." && pwd)"
cd "$root"

sample=false live=false serve=false
for arg in "$@"; do
  case "$arg" in
    --sample) sample=true ;;
    --live) live=true ;;
    --serve) serve=true ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

if [[ -f .env ]]; then
  # shellcheck source=/dev/null
  set -a; . ./.env; set +a
fi

py="${PYTHON:-python3}"
"$py" -c 'import sys; sys.exit(sys.version_info < (3, 11))' \
  || { echo "Python 3.11+ is required (set PYTHON=...)" >&2; exit 1; }
if [[ ! -x .venv/bin/python ]]; then
  echo "Creating .venv"
  "$py" -m venv .venv
fi
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -e '.[demo]'

args=(demo)
$sample && args+=(--sample)
if $live; then
  : "${OPENMETADATA_HOST_PORT:=http://localhost:8585/api}"; export OPENMETADATA_HOST_PORT
  missing=()
  for v in OPENMETADATA_JWT_TOKEN ASTRA_DB_API_ENDPOINT ASTRA_DB_APPLICATION_TOKEN; do
    [[ -n "${!v:-}" ]] || missing+=("$v")
  done
  if ((${#missing[@]})); then
    echo "--live needs: ${missing[*]} (see the comment at the top of this script)" >&2
    exit 1
  fi
  curl -fs -o /dev/null "${OPENMETADATA_HOST_PORT%/api}/api/v1/system/version" \
    || { echo "OpenMetadata does not answer at $OPENMETADATA_HOST_PORT (infra/local/up.sh?)" >&2; exit 1; }
  args+=(--live)
fi

.venv/bin/adp-ecommerce "${args[@]}"

if $serve; then
  dir="${ADP_DATA_DIR:-$root/data/ecommerce}/reports"
  echo "Serving $dir on http://localhost:8000 (Ctrl-C to stop)"
  exec .venv/bin/python -m http.server --bind 127.0.0.1 --directory "$dir" 8000
fi

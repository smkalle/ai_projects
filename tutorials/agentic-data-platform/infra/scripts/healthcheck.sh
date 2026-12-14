#!/usr/bin/env bash
# Check that OpenMetadata and Prefect answer. Override hosts for a remote/tunnelled stack:
#   OM_URL=http://localhost:8585 PREFECT_URL=http://localhost:4200 infra/scripts/healthcheck.sh
set -uo pipefail
OM_URL="${OM_URL:-http://localhost:8585}"
PREFECT_URL="${PREFECT_URL:-http://localhost:4200}"
TRIES="${TRIES:-60}"

check() { # name url
  local i
  for ((i = 1; i <= TRIES; i++)); do
    if curl -fs -o /dev/null "$2"; then echo "ok    $1  $2"; return 0; fi
    sleep 5
  done
  echo "FAIL  $1  $2" >&2; return 1
}

rc=0
check "OpenMetadata" "$OM_URL/api/v1/system/version" || rc=1
check "Prefect"      "$PREFECT_URL/api/health"       || rc=1
exit $rc

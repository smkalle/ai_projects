#!/usr/bin/env bash
#
# Run the test suite.
#
#   ./scripts/selftest.sh            # offline tests + live conformance check
#   ./scripts/selftest.sh --offline  # offline only (no network)

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PY="$ROOT/mcp/.venv/bin/python"
PY="$VENV_PY"
[ -x "$PY" ] || PY="${PYTHON:-python3}"

echo "==> offline parser tests"
"$PY" "$ROOT/tests/test_parsers.py"
status=0

echo
echo "==> offline handoff contract (packet, verdicts, reconciliation)"
"$PY" "$ROOT/tests/test_handoff.py" || status=$?

echo
echo "==> offline docs/code contract (server, samples, MCP_SPEC agree)"
"$PY" "$ROOT/tests/test_contract.py" || status=$?

echo
echo "==> offline resilience evaluators (pacing, breaker, cache, mock ANA)"
"$PY" "$ROOT/tests/test_resilience.py" || status=$?

if [ "${1:-}" = "--offline" ]; then
  echo
  echo "skipped live conformance test (--offline)"
  exit $status
fi

echo
echo "==> live conformance test (hits ANA; paced, ~30s)"
"$PY" "$ROOT/cli/ana.py" selftest || status=$?

exit $status

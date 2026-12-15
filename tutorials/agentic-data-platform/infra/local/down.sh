#!/usr/bin/env bash
# Stop the local stack. Pass --volumes to delete all data as well.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
set -a; . "$here/../versions.env"; set +a
om_file="$here/.cache/openmetadata-${OPENMETADATA_COMPOSE_REF}.yml"
flags=()
[[ "${1:-}" == "--volumes" ]] && flags+=(--volumes)
docker compose -f "$here/docker-compose.prefect.yml" down "${flags[@]}"
# Include the semantic-graph overlay so its Fuseki container (if any) stops too.
[[ -s "$om_file" ]] && docker compose -p adp-openmetadata -f "$om_file" \
  -f "$here/docker-compose.semantic-graph.yml" down "${flags[@]}"

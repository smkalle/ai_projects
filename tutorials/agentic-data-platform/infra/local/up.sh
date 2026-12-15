#!/usr/bin/env bash
# Start OpenMetadata (official quickstart compose, pinned) and Prefect locally.
# Usage: infra/local/up.sh                   # start everything
#        infra/local/up.sh --semantic-graph  # also OpenMetadata's RDF knowledge graph (Fuseki)
#        infra/local/up.sh --pull-only       # only download the OpenMetadata compose file
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
set -a; . "$here/../versions.env"; set +a

semantic_graph=false
pull_only=false
for arg in "$@"; do
  case "$arg" in
    --semantic-graph) semantic_graph=true ;;
    --pull-only) pull_only=true ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

om_file="$here/.cache/openmetadata-${OPENMETADATA_COMPOSE_REF}.yml"
om_url="https://raw.githubusercontent.com/open-metadata/OpenMetadata/${OPENMETADATA_COMPOSE_REF}/docker/docker-compose-quickstart/docker-compose.yml"

mkdir -p "$here/.cache"
if [[ ! -s "$om_file" ]]; then
  echo "Downloading OpenMetadata compose (${OPENMETADATA_COMPOSE_REF})"
  curl -fsSL "$om_url" -o "$om_file.tmp" && mv "$om_file.tmp" "$om_file"
fi
$pull_only && { echo "$om_file"; exit 0; }

command -v docker >/dev/null || { echo "docker is not installed" >&2; exit 1; }
docker compose version >/dev/null || { echo "docker compose v2 is required" >&2; exit 1; }

# Elasticsearch refuses to start below this limit on Linux hosts.
if [[ "$(uname -s)" == "Linux" ]] && [[ "$(sysctl -n vm.max_map_count 2>/dev/null || echo 0)" -lt 262144 ]]; then
  echo "vm.max_map_count is below 262144. Run: sudo sysctl -w vm.max_map_count=262144" >&2
  exit 1
fi

om_files=(-f "$om_file")
if $semantic_graph; then
  om_files+=(-f "$here/docker-compose.semantic-graph.yml")
  echo "Semantic graph: on (Fuseki + RDF). Docker needs about 10 GB of RAM."
fi

echo "Starting OpenMetadata ${OPENMETADATA_VERSION} (this takes 3-5 minutes the first time)"
docker compose -p adp-openmetadata "${om_files[@]}" up -d

echo "Starting Prefect"
docker compose -f "$here/docker-compose.prefect.yml" up -d --wait

TRIES="${TRIES:-120}" "$here/../scripts/healthcheck.sh"   # polls up to 10 minutes
if $semantic_graph; then
  echo "Next: in OpenMetadata run the 'RDF Knowledge Graph Indexing' application, then check"
  echo "      curl -H \"Authorization: Bearer \$OPENMETADATA_JWT_TOKEN\" http://localhost:8585/api/v1/rdf/status"
fi

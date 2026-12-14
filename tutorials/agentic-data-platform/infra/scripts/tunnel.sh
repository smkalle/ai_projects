#!/usr/bin/env bash
# Forward OpenMetadata (8585) and Prefect (4200) from the AWS host to localhost
# through SSM Session Manager. No inbound ports need to be open.
# Requires: AWS CLI v2 + session-manager-plugin.
# Usage: infra/scripts/tunnel.sh [terraform-dir]
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tf_dir="${1:-$here/../terraform/stacks/aws-host}"
id="$(terraform -chdir="$tf_dir" output -raw platform_instance_id)"
region="$(terraform -chdir="$tf_dir" output -raw aws_region)"

fwd() {
  aws ssm start-session --region "$region" --target "$id" \
    --document-name AWS-StartPortForwardingSession \
    --parameters "portNumber=$1,localPortNumber=$1" >/dev/null
}
fwd 8585 & p1=$!
fwd 4200 & p2=$!
trap 'kill $p1 $p2 2>/dev/null' EXIT INT TERM
echo "OpenMetadata http://localhost:8585   Prefect http://localhost:4200   (Ctrl-C to stop)"
wait

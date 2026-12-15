# Setup guide

This guide brings up the three planes so the tutorial chapters have something to run
against. Pick a path:

| Path | Data plane (Astra DB) | Control + orchestration (OpenMetadata, Prefect) | Cost |
| --- | --- | --- | --- |
| **A. Laptop** (recommended) | Terraform → Astra free tier | Docker on your machine | Free |
| **B. Cloud host** | Terraform → Astra free tier | Terraform → one AWS VM | About $0.17/hour for a t3.xlarge in us-east-2 plus 60 GB gp3. Destroy it when you're done. |

DuckDB needs no setup: it runs inside the Python process (`pip install duckdb`).

Pinned versions live in one file, [`infra/versions.env`](../infra/versions.env):
OpenMetadata 2.1.1, Prefect 3.9.8, Postgres 16. Both paths read it.

```
infra/
├── versions.env                      pinned versions (single source of truth)
├── local/
│   ├── up.sh / down.sh               start / stop the stack in Docker
│   └── docker-compose.prefect.yml    Prefect server + Postgres
├── scripts/
│   ├── healthcheck.sh                OpenMetadata + Prefect answer?
│   ├── tf-to-env.sh                  Terraform outputs → .env
│   └── tunnel.sh                     SSM port-forward to the AWS host
└── terraform/
    ├── modules/
    │   ├── astra/                    database, keyspaces, scoped role + token
    │   └── platform-host-aws/        VM, security group, SSM role, cloud-init
    └── stacks/
        ├── astra/                    apply this on both paths
        └── aws-host/                 apply this on path B only
```

The two stacks are separate so that path A never needs AWS credentials.

---

## 1. Prerequisites

| Tool | Version | Needed for |
| --- | --- | --- |
| Terraform | 1.6+ (tested with 1.17) | both paths |
| Docker + Compose v2 | Docker 24+ | path A |
| `jq`, `curl` | any | scripts |
| Python | 3.11+ | tutorial code |
| AWS CLI v2 + [Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html) | latest | path B |

**Hardware for path A:** give Docker at least 8 GB of RAM (Docker Desktop → Settings →
Resources). OpenMetadata runs MySQL, Elasticsearch, the server and an Airflow-based
ingestion container.

**Linux hosts only:** Elasticsearch needs a higher memory-map limit:

```bash
sudo sysctl -w vm.max_map_count=262144
echo 'vm.max_map_count=262144' | sudo tee /etc/sysctl.d/99-elasticsearch.conf
```

---

## 2. Astra DB (both paths)

### 2.1 Create an Astra token for Terraform

1. Sign up at [astra.datastax.com](https://astra.datastax.com) (free tier is enough).
2. **Settings → Tokens → Generate token**, role **Database Administrator**
   (Organization Administrator also works).
3. Export it. Don't put it in a file that could be committed.

```bash
export ASTRA_API_TOKEN='AstraCS:...'
```

This token is only for Terraform. Terraform then creates a second, narrower token for
the tutorial code (step 2.3).

### 2.2 Apply

```bash
cd infra/terraform/stacks/astra
cp terraform.tfvars.example terraform.tfvars   # edit region / names if you like
terraform init
terraform plan
terraform apply                                # 3–8 minutes while the database starts
```

What it creates:

| Resource | Purpose |
| --- | --- |
| `astra_database` (vector-enabled) | Operational tables, Data API collections, vector + hybrid search |
| keyspace `adp` (+ `agent_memory` if listed) | Operational data; conversational memory kept apart |
| `astra_role` `<db>-app` | Read/write tables in **this database's keyspaces only**; it can't drop keyspaces or see other databases |
| `astra_token` | Application token with that role, used by flows and agent tools |

### 2.3 Write the `.env` file

```bash
cd ../../../..            # back to agentic-data-platform/
infra/scripts/tf-to-env.sh
cat .env | sed 's/AstraCS:.*/AstraCS:***/'
```

`.env` is created with mode 600 and is git-ignored. It holds `ASTRA_DB_API_ENDPOINT`,
`ASTRA_DB_APPLICATION_TOKEN`, `ASTRA_DB_KEYSPACE`, `OPENMETADATA_HOST_PORT` and
`PREFECT_API_URL`.

### 2.4 Check it

```bash
pip install astrapy python-dotenv
python - <<'PY'
import os
from dotenv import load_dotenv
from astrapy import DataAPIClient
load_dotenv()
db = DataAPIClient().get_database(
    os.environ["ASTRA_DB_API_ENDPOINT"],
    token=os.environ["ASTRA_DB_APPLICATION_TOKEN"],
    keyspace=os.environ["ASTRA_DB_KEYSPACE"],
)
print("collections:", db.list_collection_names())
PY
```

An empty list is a pass.

### 2.5 Secure connect bundle (for OpenMetadata's Cassandra connector, Chapter 3)

The download URL expires after five minutes, so fetch it right before you need it:

```bash
cd infra/terraform/stacks/astra
terraform apply -refresh-only -auto-approve
curl -fsSL -o ../../../../secure-connect-adp.zip "$(terraform output -raw astra_secure_connect_bundle_url)"
```

---

## 3A. OpenMetadata + Prefect on your laptop

```bash
infra/local/up.sh
```

The script:
1. Downloads OpenMetadata's official quickstart compose file for the pinned release
   (cached in `infra/local/.cache/`).
2. Starts OpenMetadata (`adp-openmetadata` project) and Prefect (`adp-prefect`).
3. Polls both until they answer, for up to 10 minutes on first start.

| Service | URL | Login |
| --- | --- | --- |
| OpenMetadata | http://localhost:8585 | `admin@open-metadata.org` / `admin` (change it) |
| Prefect | http://localhost:4200 | none (local server) |
| OpenMetadata's Airflow (ingestion) | http://localhost:8080 | `admin` / `admin` |

**Semantic graph (optional):** `infra/local/up.sh --semantic-graph` also starts Apache Jena
Fuseki and turns on OpenMetadata's RDF knowledge graph (Beta). Allow about 10 GB of RAM for
Docker. Then run the **RDF Knowledge Graph Indexing** app in OpenMetadata
(Settings → Applications) and check `GET /api/v1/rdf/status`. Details in
[`SEMANTIC_GRAPH.md`](SEMANTIC_GRAPH.md). Fuseki listens on `127.0.0.1:3030` only.

Stop with `infra/local/down.sh`. Use `infra/local/down.sh --volumes` to wipe all data too.

**Port clash?** OpenMetadata's compose publishes 3306, 9200, 9300, 8080, 8585 and
8586; Prefect publishes 4200. Stop anything already using them.

---

## 3B. OpenMetadata + Prefect on an AWS VM

```bash
aws sso login            # or however you get AWS credentials
cd infra/terraform/stacks/aws-host
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform apply
```

What it creates, in your default VPC unless you set `vpc_id` / `subnet_id`:

| Resource | Notes |
| --- | --- |
| EC2 `t3.xlarge`, Ubuntu 24.04 | 60 GB encrypted gp3, IMDSv2 only |
| Security group | **No inbound rules** unless you set `allowed_cidrs` |
| IAM role | `AmazonSSMManagedInstanceCore` only; no other AWS access |
| cloud-init | Installs Docker, writes the same Prefect compose file as path A, downloads OpenMetadata's compose file at the pinned release, starts both |

Bootstrapping takes about 10 minutes after `apply` returns. Then reach the UIs through
an SSM tunnel (no open ports, no SSH keys):

```bash
infra/scripts/tunnel.sh       # leave running; Ctrl-C to stop
# other terminal:
infra/scripts/healthcheck.sh  # checks http://localhost:8585 and :4200
```

To follow the bootstrap log on the VM:

```bash
aws ssm start-session --target "$(terraform -chdir=infra/terraform/stacks/aws-host output -raw platform_instance_id)"
sudo tail -f /var/log/adp-bootstrap.log
```

**Semantic graph:** set `enable_semantic_graph = true` in `terraform.tfvars` before
`apply`. The VM then starts Fuseki next to OpenMetadata, with the same overlay as path A.
Changing it later replaces the VM, because cloud-init only runs once.

**Direct access instead of a tunnel:** set `allowed_cidrs = ["<your-ip>/32"]` and
re-apply. The UIs are served over plain HTTP, so only allow your own IP.

**Cost control:** `terraform destroy` when you finish a session, or stop the instance
in the console (the disk is kept, about $5/month).

---

## 3C. Seed open ecommerce data (both paths)

```bash
infra/scripts/seed-ecommerce.sh            # UCI Online Retail II + Open Food Facts, dry-run publish
infra/scripts/seed-ecommerce.sh --live     # also publish to OpenMetadata and load Astra DB
```

`--live` needs `OPENMETADATA_JWT_TOKEN` (Settings → Bots → ingestion-bot) and the `ASTRA_DB_*`
values from `.env`. Details, data licences and what the demo shows are in
[`ECOMMERCE_DEMO.md`](ECOMMERCE_DEMO.md).

---

## 4. First-run hardening (both paths)

1. **Change the OpenMetadata admin password:** profile menu → change password.
2. **Create a bot token** for flows and agents: Settings → Bots → `ingestion-bot` →
   copy the JWT. Add `OPENMETADATA_JWT_TOKEN=...` to `.env`.
3. **Keep the agent read-only by default:** in the MCP settings of the OpenMetadata
   admin UI, turn on read-only mode, which blocks all write tools. The menu location
   varies by release. Chapter 9 covers when to relax it.
4. **Point Prefect clients at the server:**
   `prefect config set PREFECT_API_URL=http://localhost:4200/api`.

---

## 5. Teardown

```bash
infra/local/down.sh --volumes                          # path A
terraform -chdir=infra/terraform/stacks/aws-host destroy   # path B
terraform -chdir=infra/terraform/stacks/astra destroy      # both
rm -f .env secure-connect-*.zip
```

`deletion_protection` is off for the tutorial database so that `destroy` works. Turn it
on (`modules/astra`, variable `deletion_protection`) for anything you care about.

---

## 6. Troubleshooting

| Symptom | Fix |
| --- | --- |
| `elasticsearch` exits with code 78 | `vm.max_map_count` too low (see Prerequisites). |
| OpenMetadata containers restart in a loop | Docker has under 8 GB RAM; raise it. |
| `healthcheck.sh` fails for OpenMetadata after 10 min | `docker logs openmetadata_server` and `docker logs execute_migrate_all`. |
| `astra_role` or `astra_token` creation fails with 403 | The Terraform token lacks Database Administrator / Organization Administrator. |
| The app token gets 401/403 from the Data API on some calls | Custom-role policies didn't cover the operation. As a stopgap, create a token with the built-in **Database Administrator** role in the Astra UI and put it in `.env`. |
| `terraform apply` on Astra times out | Free-tier databases sometimes take longer to start; re-run `apply`. |
| `tunnel.sh` errors with `SessionManagerPlugin is not found` | Install the Session Manager plugin for the AWS CLI. |
| SSM tunnel connects but the page doesn't load | Bootstrap still running; tail `/var/log/adp-bootstrap.log`. |

---

## 7. What has been verified

| Check | Result |
| --- | --- |
| `terraform fmt -check` on all modules and stacks | pass |
| `terraform validate` on `stacks/aws-host` (AWS provider 6.75) | pass |
| cloud-init template renders to valid YAML; embedded compose file parses | pass |
| `versions.env` parsed by Terraform into the expected four keys | pass |
| `docker compose up` of the Prefect stack; `/api/health` returns `true`, version 3.9.8, UI uses relative `/api` | pass |
| OpenMetadata compose file downloaded at `2.1.1-release` and parsed by Compose (5 services) | pass |
| `shellcheck` on all scripts | pass |
| `terraform validate` / `apply` of `stacks/astra` | **not run**: the Astra provider registry was unreachable from the build sandbox; schema checked by hand against the provider docs |
| Full OpenMetadata start, `aws-host` apply, SSM tunnel | **not run**: needs registries and an AWS account outside the sandbox |

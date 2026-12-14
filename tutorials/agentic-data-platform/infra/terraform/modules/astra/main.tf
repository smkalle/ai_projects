resource "astra_database" "this" {
  name                = var.database_name
  keyspace            = var.keyspace
  cloud_provider      = var.cloud_provider
  regions             = var.regions
  db_type             = var.vector_enabled ? "vector" : null
  deletion_protection = var.deletion_protection

  timeouts {
    create = "30m"
    delete = "30m"
  }
}

resource "astra_keyspace" "extra" {
  for_each    = toset(var.extra_keyspaces)
  database_id = astra_database.this.id
  name        = each.value
}

locals {
  org_drn   = "drn:astra:org:${astra_database.this.organization_id}"
  db_drn    = "${local.org_drn}:db:${astra_database.this.id}"
  keyspaces = concat([var.keyspace], var.extra_keyspaces)

  # Least privilege for the tutorial's flows and agent tools: read/write tables and
  # collections in this database's keyspaces only. No keyspace drop, no other databases.
  app_policies = [
    "org-db-view",
    "db-cql",
    "db-keyspace-describe",
    "db-table-alter",
    "db-table-create",
    "db-table-describe",
    "db-table-modify",
    "db-table-select",
  ]
}

resource "astra_role" "app" {
  count       = var.create_app_token ? 1 : 0
  role_name   = "${var.database_name}-app"
  description = "Agentic data platform tutorial: read/write in ${var.database_name} only"
  effect      = "allow"
  resources = concat(
    [local.db_drn],
    flatten([for ks in local.keyspaces : [
      "${local.db_drn}:keyspace:${ks}",
      "${local.db_drn}:keyspace:${ks}:table:*",
    ]]),
  )
  policy = local.app_policies
}

resource "astra_token" "app" {
  count = var.create_app_token ? 1 : 0
  roles = [astra_role.app[0].role_id]
}

# Temporary (5 minute) download URL for the CQL secure connect bundle. Used by the
# OpenMetadata Cassandra connector and CQL drivers. Re-run `terraform apply -refresh-only`
# to get a fresh URL.
data "astra_secure_connect_bundle_url" "primary" {
  database_id = astra_database.this.id
}

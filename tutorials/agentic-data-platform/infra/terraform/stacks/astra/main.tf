# Data plane: Astra DB for operational data, agent memory and vector search.
module "astra" {
  source = "../../modules/astra"

  database_name   = var.database_name
  keyspace        = var.keyspace
  extra_keyspaces = var.extra_keyspaces
  cloud_provider  = var.cloud_provider
  regions         = var.regions
  vector_enabled  = var.vector_enabled
}

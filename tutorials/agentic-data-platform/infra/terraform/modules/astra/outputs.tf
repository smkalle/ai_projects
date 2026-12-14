output "database_id" {
  value = astra_database.this.id
}

output "organization_id" {
  value = astra_database.this.organization_id
}

output "keyspace" {
  value = var.keyspace
}

output "keyspaces" {
  value = local.keyspaces
}

output "status" {
  value = astra_database.this.status
}

output "data_api_endpoint" {
  description = "Endpoint for astrapy / the Data API."
  value       = "https://${astra_database.this.id}-${var.regions[0]}.apps.astra.datastax.com"
}

output "secure_connect_bundle_url" {
  description = "Short-lived download URL for the secure connect bundle (CQL)."
  value       = data.astra_secure_connect_bundle_url.primary.secure_bundles[0].url
  sensitive   = true
}

output "app_token" {
  description = "AstraCS:... application token scoped to this database."
  value       = var.create_app_token ? astra_token.app[0].token : null
  sensitive   = true
}

output "app_client_id" {
  value     = var.create_app_token ? astra_token.app[0].client_id : null
  sensitive = true
}

output "app_secret" {
  value     = var.create_app_token ? astra_token.app[0].secret : null
  sensitive = true
}

output "astra_database_id" {
  value = module.astra.database_id
}

output "astra_keyspace" {
  value = module.astra.keyspace
}

output "astra_keyspaces" {
  value = module.astra.keyspaces
}

output "astra_data_api_endpoint" {
  value = module.astra.data_api_endpoint
}

output "astra_app_token" {
  description = "Read with: terraform output -raw astra_app_token"
  value       = module.astra.app_token
  sensitive   = true
}

output "astra_secure_connect_bundle_url" {
  description = "Expires after 5 minutes. Refresh with: terraform apply -refresh-only"
  value       = module.astra.secure_connect_bundle_url
  sensitive   = true
}

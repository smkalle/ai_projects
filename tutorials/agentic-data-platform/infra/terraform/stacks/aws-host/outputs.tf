output "aws_region" {
  value = var.aws_region
}

output "platform_instance_id" {
  value = module.platform_host.instance_id
}

output "openmetadata_url" {
  description = "Reachable only from allowed_cidrs. Otherwise run infra/scripts/tunnel.sh and open http://localhost:8585."
  value       = module.platform_host.openmetadata_url
}

output "prefect_url" {
  value = module.platform_host.prefect_url
}

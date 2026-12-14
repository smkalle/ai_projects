output "instance_id" {
  value = aws_instance.host.id
}

output "public_ip" {
  value = aws_instance.host.public_ip
}

output "openmetadata_url" {
  description = "Direct URL (works only if allowed_cidrs covers you). Otherwise run infra/scripts/tunnel.sh and use http://localhost:8585."
  value       = "http://${aws_instance.host.public_ip}:8585"
}

output "prefect_url" {
  value = "http://${aws_instance.host.public_ip}:4200"
}

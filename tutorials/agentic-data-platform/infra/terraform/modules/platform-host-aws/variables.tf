variable "name" {
  description = "Name prefix for every resource."
  type        = string
}

variable "instance_type" {
  description = "OpenMetadata needs about 8 GB of RAM and Prefect about 1 GB. t3.xlarge (16 GB) leaves headroom."
  type        = string
  default     = "t3.xlarge"
}

variable "root_volume_gb" {
  type    = number
  default = 60
}

variable "vpc_id" {
  description = "VPC to use. Null uses the account's default VPC."
  type        = string
  default     = null
}

variable "subnet_id" {
  description = "Subnet with outbound internet access (to pull images). Null picks a subnet of the VPC."
  type        = string
  default     = null
}

variable "allowed_cidrs" {
  description = "CIDRs allowed to reach the UIs (8585, 4200) directly. Empty = no inbound at all; use SSM port forwarding (infra/scripts/tunnel.sh)."
  type        = list(string)
  default     = []
}

variable "openmetadata_compose_ref" {
  description = "Git ref of the OpenMetadata quickstart compose file to run."
  type        = string
}

variable "prefect_image" {
  type = string
}

variable "postgres_image" {
  type = string
}

variable "prefect_compose" {
  description = "Contents of infra/local/docker-compose.prefect.yml, so local and cloud run the same file."
  type        = string
}

variable "semantic_graph_compose" {
  description = "Contents of infra/local/docker-compose.semantic-graph.yml. Null leaves OpenMetadata's knowledge graph off."
  type        = string
  default     = null
}

variable "fuseki_image" {
  type    = string
  default = null
}

variable "tags" {
  type    = map(string)
  default = {}
}

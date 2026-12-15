variable "name" {
  type    = string
  default = "adp-dev"
}

variable "aws_region" {
  type    = string
  default = "us-east-2"
}

variable "instance_type" {
  description = "t3.xlarge = 4 vCPU / 16 GB. Do not go below 8 GB."
  type        = string
  default     = "t3.xlarge"
}

variable "allowed_cidrs" {
  description = "CIDRs that may reach the UIs directly, e.g. [\"203.0.113.7/32\"]. Empty = SSM tunnel only."
  type        = list(string)
  default     = []
}

variable "vpc_id" {
  type    = string
  default = null
}

variable "subnet_id" {
  type    = string
  default = null
}

variable "enable_semantic_graph" {
  description = "Also run OpenMetadata's RDF knowledge graph (Fuseki). Adds about 2 GB of RAM use."
  type        = bool
  default     = false
}

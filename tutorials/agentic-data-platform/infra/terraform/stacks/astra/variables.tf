variable "database_name" {
  type    = string
  default = "adp-dev"
}

variable "cloud_provider" {
  type    = string
  default = "aws"
}

variable "regions" {
  description = "Astra regions; the first is primary. The free tier supports a subset of regions."
  type        = list(string)
  default     = ["us-east-2"]
}

variable "keyspace" {
  type    = string
  default = "adp"
}

variable "extra_keyspaces" {
  description = "For example [\"agent_memory\"] to keep conversational memory apart from operational data."
  type        = list(string)
  default     = []
}

variable "vector_enabled" {
  type    = bool
  default = true
}

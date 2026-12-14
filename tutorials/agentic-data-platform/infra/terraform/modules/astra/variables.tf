variable "database_name" {
  description = "Astra database name (max 50 characters)."
  type        = string
  validation {
    condition     = length(var.database_name) <= 50
    error_message = "database_name must be 50 characters or fewer."
  }
}

variable "keyspace" {
  description = "Initial keyspace for operational tables and Data API collections."
  type        = string
  default     = "adp"
  validation {
    condition     = can(regex("^[A-Za-z0-9][A-Za-z0-9_]{0,47}$", var.keyspace))
    error_message = "keyspace: up to 48 letters, digits or underscores, starting with a letter or digit."
  }
}

variable "extra_keyspaces" {
  description = "Additional keyspaces, for example one for agent memory."
  type        = list(string)
  default     = []
}

variable "cloud_provider" {
  description = "aws, gcp or azure."
  type        = string
  default     = "aws"
}

variable "regions" {
  description = "Regions for the database. The first one is the primary and is used for the Data API endpoint."
  type        = list(string)
  default     = ["us-east-2"]
}

variable "vector_enabled" {
  description = "Create a vector database (needed for vector and hybrid search)."
  type        = bool
  default     = true
}

variable "deletion_protection" {
  description = "Block terraform destroy on the database. Keep false for a tutorial sandbox."
  type        = bool
  default     = false
}

variable "create_app_token" {
  description = "Create a custom role scoped to this database's keyspaces and an application token for it."
  type        = bool
  default     = true
}

terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

# Credentials from the usual AWS chain (AWS_PROFILE, SSO, environment variables).
provider "aws" {
  region = var.aws_region
}

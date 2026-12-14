terraform {
  required_version = ">= 1.6"
  required_providers {
    astra = {
      source  = "datastax/astra"
      version = "~> 2.2"
    }
  }
}

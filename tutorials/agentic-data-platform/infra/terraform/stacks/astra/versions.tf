terraform {
  required_version = ">= 1.6"

  required_providers {
    astra = {
      source  = "datastax/astra"
      version = "~> 2.2"
    }
  }

  # Local state is fine for a personal sandbox. For a team, copy backend.tf.example to
  # backend.tf. The state contains the Astra application token: treat it as a secret.
}

# Token from the environment: export ASTRA_API_TOKEN=AstraCS:...
# It needs the Database Administrator (or Organization Administrator) role to create
# databases, custom roles and tokens.
provider "astra" {}

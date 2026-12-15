# Terraform and provider versions the 10-infra stack needs.

terraform {
  required_version = "~> 1.17"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.15"
    }
    time = {
      source  = "hashicorp/time"
      version = "~> 0.14"
    }
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.0"
    }
  }

  # dsv-tf.sh passes the rest: the account from envs/<env>/backend.hcl, and
  # the key dsv/<env>/10-infra.tfstate.
  backend "azurerm" {
    use_azuread_auth = true
  }
}

# The subscription and the service principal login come from ARM_*
# (infra/scripts/dsv-env.sh). An admin registers resource providers once per
# subscription, so the provider doesn't try.
provider "azurerm" {
  resource_provider_registrations = "none"
  storage_use_azuread             = true

  features {
    key_vault {
      # With purge protection off (stg), destroy purges the vault so its name
      # is free for the next build. Prod turns purge protection on.
      purge_soft_delete_on_destroy = !var.kv_purge_protection
    }
    resource_group {
      prevent_deletion_if_contains_resources = true
    }
  }
}

# Entra ID (the GitHub Actions app) uses the same ARM_* service principal login.
provider "azuread" {}

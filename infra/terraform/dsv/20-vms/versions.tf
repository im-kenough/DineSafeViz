# Terraform and provider versions the 20-vms stack needs.

terraform {
  required_version = "~> 1.17"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.15"
    }
  }

  # dsv-tf.sh passes the rest: the account from envs/<env>/backend.hcl, and
  # the key dsv/<env>/20-vms.tfstate.
  backend "azurerm" {
    use_azuread_auth = true
  }
}

# The subscription and login come from ARM_* (infra/scripts/dsv-env.sh). The
# OS disk is deleted with the VM (the provider's default).
provider "azurerm" {
  resource_provider_registrations = "none"
  features {}
}

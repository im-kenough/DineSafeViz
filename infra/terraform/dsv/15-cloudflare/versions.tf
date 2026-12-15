# Terraform and provider versions the 15-cloudflare stack needs.

terraform {
  required_version = "~> 1.17"

  required_providers {
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "~> 5.29"
    }
  }

  # State sits next to the Azure stacks' state. dsv-tf.sh passes the rest.
  backend "azurerm" {
    use_azuread_auth = true
  }
}

# The API token comes from CLOUDFLARE_API_TOKEN (infra/scripts/dsv-env.sh).
provider "cloudflare" {}

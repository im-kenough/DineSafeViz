# 10-infra stack: one env's base Azure resources. Resource group and lock,
# network, VM identity, Key Vault, raw-zone storage, the VM maintenance
# window, and the identity GitHub uses to power the VMs and deploy to them.

data "azurerm_client_config" "current" {}

locals {
  # CAF naming: {type}-{workload}-{env}-{region}-{instance}, like rg-dsv-stg01-cac-001.
  # docs/ref/naming/naming-convention.md
  name = "${var.workload}-${var.env}-${var.region_code}-${var.instance}"
  tags = {
    app        = "dsv"
    workload   = var.workload
    env        = var.env
    managed_by = "terraform"
  }
  # scripts/fetch-secrets.sh reads these five, plus dsv-tunnel-token and
  # dsv-dhi-*, which infra/scripts/dsv-put-tunnel-token.sh and
  # dsv-put-dhi-login.sh write.
  secret_names = [
    "dsv-db-password",
    "dsv-db-migrator-password",
    "dsv-db-app-password",
    "dsv-db-grafana-password",
    "dsv-analytics-admin-password",
  ]
}

# Create a resource group for the DSV environment. All other resources are created in this group.
resource "azurerm_resource_group" "this" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = local.tags
}

# Create a Lock on the resource group to prevent accidental deletion.
resource "azurerm_management_lock" "rg" {
  count      = var.rg_lock ? 1 : 0
  name       = "lock-rg-${local.name}"
  scope      = azurerm_resource_group.this.id
  lock_level = "CanNotDelete"
  notes      = "Managed by Terraform (10-infra). Set rg_lock = false to remove it."
}

# Creates:
# - virtual network
# - subnet: also creates service endpoints for Key Vault and Storage, so their firewalls can allow the subnet instead of a public IP. 
# - network security group: The VM's own public IP gives it outbound access, so default outbound access stays off.
module "network" {
  source              = "../../modules/network"
  name                = local.name
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  address_space       = var.address_space
  subnet_prefix       = var.subnet_prefix
  ssh_source_ip       = var.home_ip
  tags                = local.tags
}


# Creates a user-assigned managed identity for the DSV VM.
# The identity is used to access Key Vault and Storage without storing secrets in the VM.
resource "azurerm_user_assigned_identity" "vm" {
  name                = "id-${local.name}"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
}

# Defines the service principals that will be granted access to Key Vault and Storage.
# The operators group and the VM's managed identity are included.
locals {
  operators = {
    principal_id   = var.operator_group_object_id
    principal_type = "Group"
  }
  vm_principal = {
    principal_id   = azurerm_user_assigned_identity.vm.principal_id
    principal_type = "ServicePrincipal"
  }
}

# Creates a Key Vault for the DSV environment.
# Stores secrets for the DSV application, such as database passwords.
module "key_vault" {
  source                     = "../../modules/key-vault"
  name                       = "kv-${local.name}"
  location                   = var.location
  resource_group_name        = azurerm_resource_group.this.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  purge_protection_enabled   = var.kv_purge_protection
  soft_delete_retention_days = var.kv_soft_delete_retention_days
  allowed_ip                 = var.home_ip
  allowed_subnet_ids         = [module.network.subnet_id]
  secret_names               = local.secret_names
  secret_versions            = var.secret_versions
  secret_officers = {
    terraform = {
      principal_id   = data.azurerm_client_config.current.object_id
      principal_type = "ServicePrincipal"
    }
    operators = local.operators
  }
  secret_users = {
    vm = local.vm_principal
  }
  tags = local.tags
}

# Creates a Storage Account for the DSV environment, stores raw data from the City of Toronto data portal.
# Note: the Terraform backend lives in a separate isolated storage account, not this one.
module "storage" {
  source              = "../../modules/storage"
  name                = "st${replace(local.name, "-", "")}"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  container_name      = "dinesafe"
  allowed_ip          = var.home_ip
  allowed_subnet_ids  = [module.network.subnet_id]
  blob_contributors = {
    vm = local.vm_principal
  }
  blob_readers = {
    operators = local.operators
  }
  tags = local.tags
}


# Creates a static time resource to define the maintenance window for the DSV VM. 

# Azure rejects a first window in the past, so it starts at 00:00 on the day
# after the build. time_static keeps that date fixed in state; a rebuild
# after destroy gets a new one.
resource "time_static" "maintenance" {}

locals {
  maintenance_start = "${formatdate("YYYY-MM-DD", timeadd(time_static.maintenance.rfc3339, "24h"))} 00:00"
}

# Create a maintenance configuration for the DSV VM.
# Defines a maintenance window and patching rules.
resource "azurerm_maintenance_configuration" "vms" {
  name                     = "mc-${local.name}"
  resource_group_name      = azurerm_resource_group.this.name
  location                 = var.location
  scope                    = "InGuestPatch"
  visibility               = "Custom"
  in_guest_user_patch_mode = "User"
  tags                     = local.tags

  window {
    start_date_time = local.maintenance_start
    duration        = "03:55"
    time_zone       = "Eastern Standard Time"
    recur_every     = var.maintenance_recur
  }

  install_patches {
    reboot = "IfRequired"

    linux {
      classifications_to_include = ["Critical", "Security", "Other"]
    }
  }
}

# Creates a role assignment for the operators group to have Virtual Machine Contributor access to the DSV resource group.
# This allows the operators group to manage the DSV VM without giving them full access to the subscription.
resource "azurerm_role_assignment" "operators_vm_contributor" {
  scope                = azurerm_resource_group.this.id
  role_definition_name = "Virtual Machine Contributor"
  principal_id         = var.operator_group_object_id
  principal_type       = "Group"
}

# ---------------------------------------------------------------------------
# GitHub Actions VM access: an Entra app that GitHub Actions logs in as with
# OIDC (no stored secret). It may only manage VMs in this env's RG.
#
# Each env's stack makes its own app, trusted only from the GitHub Environment
# named after the env. A token stolen from env X's GitHub Environment can then
# only touch rg-dsv-X.
# ---------------------------------------------------------------------------

# Owners let the Terraform SP manage the app with Application.ReadWrite.OwnedBy.
resource "azuread_application" "github_vm_power" {
  display_name = "app-${local.name}-gh-vm-power"
  owners       = [data.azurerm_client_config.current.object_id]
}

resource "azuread_service_principal" "github_vm_power" {
  client_id = azuread_application.github_vm_power.client_id
  owners    = [data.azurerm_client_config.current.object_id]
}

# Trust GitHub's OIDC tokens from this repo's GitHub Environment for this env.
resource "azuread_application_federated_identity_credential" "github_vm_power" {
  application_id = azuread_application.github_vm_power.id
  display_name   = "github-${var.env}"
  issuer         = "https://token.actions.githubusercontent.com"
  audiences      = ["api://AzureADTokenExchange"]
  subject        = "repo:${var.github_repository}:environment:${var.env}"
}

# On this env's RG only, never the subscription. It needs Virtual Machine
# Contributor because ci.yml (stg) and rel-deploy.yml (prod) deploy with Run
# Command, which runs as root on the VM. On prod, the GitHub Environment's
# required reviewer approves every run before it can log in.
resource "azurerm_role_assignment" "github_vm_power" {
  scope                = azurerm_resource_group.this.id
  role_definition_name = "Virtual Machine Contributor"
  principal_id         = azuread_service_principal.github_vm_power.object_id
  principal_type       = "ServicePrincipal"
}

# rel-deploy.yml snapshots the prod VM's OS disk before each deploy. Virtual
# Machine Contributor can't make snapshots. stg has no backups.
resource "azurerm_role_assignment" "github_snapshots" {
  count                = startswith(var.env, "prod") ? 1 : 0
  scope                = azurerm_resource_group.this.id
  role_definition_name = "Disk Snapshot Contributor"
  principal_id         = azuread_service_principal.github_vm_power.object_id
  principal_type       = "ServicePrincipal"
}

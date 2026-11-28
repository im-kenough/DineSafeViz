data "azurerm_client_config" "current" {}

locals {
  name = "dsv-${var.env}"
  tags = {
    app        = "dsv"
    env        = var.env
    managed_by = "terraform"
  }
  # scripts/fetch-secrets.sh reads these four, plus dsv-tunnel-token, which
  # infra/scripts/dsv-put-tunnel-token.sh writes.
  secret_names = [
    "dsv-db-password",
    "dsv-db-migrator-password",
    "dsv-db-app-password",
    "dsv-analytics-admin-password",
  ]
}

resource "azurerm_resource_group" "this" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = local.tags
}

resource "azurerm_management_lock" "rg" {
  count      = var.rg_lock ? 1 : 0
  name       = "lock-rg-${local.name}"
  scope      = azurerm_resource_group.this.id
  lock_level = "CanNotDelete"
  notes      = "Managed by Terraform (10-infra). Set rg_lock = false to remove it."
}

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

resource "azurerm_user_assigned_identity" "vm" {
  name                = "id-${local.name}-vm"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
}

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
    operators = {
      principal_id   = var.operator_group_object_id
      principal_type = "Group"
    }
  }
  secret_users = {
    vm = {
      principal_id   = azurerm_user_assigned_identity.vm.principal_id
      principal_type = "ServicePrincipal"
    }
  }
  tags = local.tags
}

module "storage" {
  source              = "../../modules/storage"
  name                = "st${replace(local.name, "-", "")}"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  container_name      = "dinesafe"
  allowed_ip          = var.home_ip
  allowed_subnet_ids  = [module.network.subnet_id]
  blob_contributors = {
    vm = {
      principal_id   = azurerm_user_assigned_identity.vm.principal_id
      principal_type = "ServicePrincipal"
    }
  }
  blob_readers = {
    operators = {
      principal_id   = var.operator_group_object_id
      principal_type = "Group"
    }
  }
  tags = local.tags
}

# Azure rejects a first window in the past, so it starts at 00:00 on the day
# after the build. time_static keeps that date fixed in state; a rebuild
# after destroy gets a new one.
resource "time_static" "maintenance" {}

locals {
  maintenance_start = "${formatdate("YYYY-MM-DD", timeadd(time_static.maintenance.rfc3339, "24h"))} 00:00"
}

# Azure Update Manager patches the VMs in this window. Matches stg01's
# mc-dsv-stg01-vms01 (Saturdays 00:00 Eastern, 3 h 55 min).
resource "azurerm_maintenance_configuration" "vms" {
  name                     = "mc-${local.name}-vms01"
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

resource "azurerm_role_assignment" "operators_vm_contributor" {
  scope                = azurerm_resource_group.this.id
  role_definition_name = "Virtual Machine Contributor"
  principal_id         = var.operator_group_object_id
  principal_type       = "Group"
}

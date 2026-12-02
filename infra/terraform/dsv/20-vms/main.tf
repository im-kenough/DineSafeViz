# Reads 10-infra's outputs (resource group, subnet, identity, maintenance
# configuration) from its state, so a rename there reaches this stack.
data "terraform_remote_state" "infra" {
  backend = "azurerm"
  config = {
    use_azuread_auth     = true
    resource_group_name  = var.resource_group_name
    storage_account_name = var.storage_account_name
    container_name       = var.container_name
    key                  = "dsv/${var.env}/10-infra.tfstate"
  }
}

locals {
  name = "dsv-${var.env}"
  tags = {
    app        = "dsv"
    env        = var.env
    managed_by = "terraform"
  }
}

# Creates a DSV application VM, contains:
# - Public IP
# - network interface
# - maintenance configuration
module "vm" {
  source   = "../../modules/linux-vm"
  for_each = var.vms

  vm_name                      = "${each.key}-${local.name}"
  nic_name                     = "nic-${local.name}-${each.key}"
  pip_name                     = "pip-${local.name}-${each.key}"
  os_disk_name                 = "osdisk-${each.key}-${local.name}"
  location                     = data.terraform_remote_state.infra.outputs.location
  resource_group_name          = data.terraform_remote_state.infra.outputs.resource_group_name
  subnet_id                    = data.terraform_remote_state.infra.outputs.app_subnet_id
  size                         = each.value.size
  admin_username               = var.admin_username
  admin_ssh_public_key         = var.admin_ssh_public_key
  identity_id                  = data.terraform_remote_state.infra.outputs.vm_identity_id
  maintenance_configuration_id = data.terraform_remote_state.infra.outputs.maintenance_configuration_id
  trusted_launch               = var.trusted_launch
  os_disk_size_gb              = each.value.os_disk_size_gb
  os_disk_type                 = each.value.os_disk_type
  tags                         = local.tags
}

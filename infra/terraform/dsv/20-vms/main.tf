# Found by name: 10-infra made them.

# returns the dsv resource group
data "azurerm_resource_group" "this" {
  name = "rg-${local.name}"
}

# returns the subnet the DSV VM will be assigned
data "azurerm_subnet" "app" {
  name                 = "snet-${local.name}-app"
  virtual_network_name = "vnet-${local.name}"
  resource_group_name  = data.azurerm_resource_group.this.name
}

# returns the user-assigned managed identity for the DSV VM
data "azurerm_user_assigned_identity" "vm" {
  name                = "id-${local.name}-vm"
  resource_group_name = data.azurerm_resource_group.this.name
}

# returns the maintenance configuration to assign the DSV VM
data "azurerm_maintenance_configuration" "vms" {
  name                = "mc-${local.name}-vms01"
  resource_group_name = data.azurerm_resource_group.this.name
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
  location                     = data.azurerm_resource_group.this.location
  resource_group_name          = data.azurerm_resource_group.this.name
  subnet_id                    = data.azurerm_subnet.app.id
  size                         = each.value.size
  admin_username               = var.admin_username
  admin_ssh_public_key         = var.admin_ssh_public_key
  identity_id                  = data.azurerm_user_assigned_identity.vm.id
  maintenance_configuration_id = data.azurerm_maintenance_configuration.vms.id
  trusted_launch               = var.trusted_launch
  os_disk_size_gb              = each.value.os_disk_size_gb
  os_disk_type                 = each.value.os_disk_type
  tags                         = local.tags
}

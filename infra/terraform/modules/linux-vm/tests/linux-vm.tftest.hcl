# The provider parses these IDs, so the mocks need real-looking ones.
mock_provider "azurerm" {
  mock_resource "azurerm_public_ip" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Network/publicIPAddresses/pip-dsv-stg02-cac-001"
    }
  }
  mock_resource "azurerm_network_interface" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Network/networkInterfaces/nic-dsv-stg02-cac-001"
    }
  }
  mock_resource "azurerm_linux_virtual_machine" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Compute/virtualMachines/vm-dsv-stg02-cac-001"
    }
  }
}

variables {
  vm_name             = "vm-dsv-stg02-cac-001"
  nic_name            = "nic-dsv-stg02-cac-001"
  pip_name            = "pip-dsv-stg02-cac-001"
  os_disk_name        = "osdisk-dsv-stg02-cac-001"
  location            = "canadacentral"
  resource_group_name = "rg-dsv-stg02-cac-001"
  subnet_id           = "/subscriptions/x/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Network/virtualNetworks/v/subnets/s"
  size                = "Standard_B2ats_v2"
  admin_username      = "dsv-vm-admin"
  # A well-formed key (made from bytes 0..31); the provider decodes it.
  admin_ssh_public_key         = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f test"
  identity_id                  = "/subscriptions/x/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-dsv-stg02-cac-001"
  maintenance_configuration_id = "/subscriptions/x/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Maintenance/maintenanceConfigurations/mc-dsv-stg02-cac-001"
  trusted_launch               = true
  os_disk_size_gb              = 64
  os_disk_type                 = "Premium_LRS"
  tags                         = { app = "dsv", env = "stg02" }
}

run "login_is_by_key_only_and_nothing_runs_at_boot" {
  command = apply

  assert {
    condition     = azurerm_linux_virtual_machine.this.disable_password_authentication
    error_message = "Password login must be off"
  }
  assert {
    condition = (
      one(azurerm_linux_virtual_machine.this.admin_ssh_key).public_key == var.admin_ssh_public_key &&
      one(azurerm_linux_virtual_machine.this.admin_ssh_key).username == "dsv-vm-admin"
    )
    error_message = "The admin user gets the env's key"
  }
  assert {
    condition     = azurerm_linux_virtual_machine.this.custom_data == null && azurerm_linux_virtual_machine.this.user_data == null
    error_message = "No cloud-init payload: Ansible does the setup"
  }
}

run "vm_is_ubuntu_2404_gen2_with_trusted_launch" {
  command = apply

  assert {
    condition = (
      azurerm_linux_virtual_machine.this.source_image_reference[0].publisher == "Canonical" &&
      azurerm_linux_virtual_machine.this.source_image_reference[0].offer == "ubuntu-24_04-lts" &&
      azurerm_linux_virtual_machine.this.source_image_reference[0].sku == "server"
    )
    error_message = "Ubuntu 24.04 LTS, Gen2 image"
  }
  assert {
    condition     = azurerm_linux_virtual_machine.this.secure_boot_enabled && azurerm_linux_virtual_machine.this.vtpm_enabled
    error_message = "Trusted Launch: secure boot and vTPM"
  }
  assert {
    condition     = length(azurerm_linux_virtual_machine.this.boot_diagnostics) == 1
    error_message = "Managed boot diagnostics, for the serial console"
  }
}

run "platform_patches_on_the_maintenance_schedule" {
  command = apply

  assert {
    condition = (
      azurerm_linux_virtual_machine.this.patch_mode == "AutomaticByPlatform" &&
      azurerm_linux_virtual_machine.this.bypass_platform_safety_checks_on_user_schedule_enabled
    )
    error_message = "Patching follows the maintenance configuration"
  }
  assert {
    condition     = azurerm_maintenance_assignment_virtual_machine.this.virtual_machine_id == azurerm_linux_virtual_machine.this.id
    error_message = "The VM joins the maintenance configuration"
  }
}

run "vm_uses_the_shared_identity_and_a_static_ip" {
  command = apply

  assert {
    condition = (
      azurerm_linux_virtual_machine.this.identity[0].type == "UserAssigned" &&
      azurerm_linux_virtual_machine.this.identity[0].identity_ids == toset([var.identity_id])
    )
    error_message = "The VM has only the env's user-assigned identity"
  }
  assert {
    condition     = azurerm_public_ip.this.sku == "Standard" && azurerm_public_ip.this.allocation_method == "Static"
    error_message = "Standard static public IP"
  }
  assert {
    condition     = azurerm_linux_virtual_machine.this.os_disk[0].name == var.os_disk_name
    error_message = "The OS disk is named for the VM"
  }
}

run "rejects_an_rsa_key" {
  command = plan

  variables {
    admin_ssh_public_key = "ssh-rsa AAAAB3NzaC1yc2E test"
  }

  expect_failures = [var.admin_ssh_public_key]
}

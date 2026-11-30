# The provider parses these IDs, so the mocks need real-looking ones.
mock_provider "azurerm" {
  mock_data "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02/providers/Microsoft.Network/virtualNetworks/vnet-dsv-stg02/subnets/snet-dsv-stg02-app"
    }
  }
  mock_data "azurerm_user_assigned_identity" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-dsv-stg02-vm"
    }
  }
  mock_data "azurerm_maintenance_configuration" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02/providers/Microsoft.Maintenance/maintenanceConfigurations/mc-dsv-stg02-vms01"
    }
  }
  mock_resource "azurerm_public_ip" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02/providers/Microsoft.Network/publicIPAddresses/pip-dsv-stg02-vm01"
    }
  }
  mock_resource "azurerm_network_interface" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02/providers/Microsoft.Network/networkInterfaces/nic-dsv-stg02-vm01"
    }
  }
  mock_resource "azurerm_linux_virtual_machine" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02/providers/Microsoft.Compute/virtualMachines/vm01-dsv-stg02"
    }
  }
  mock_data "azurerm_resource_group" {
    defaults = {
      location = "canadacentral"
    }
  }
}

variables {
  env                  = "stg02"
  admin_username       = "dsv-vm-admin"
  admin_ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f test"
  trusted_launch       = true
  vms = {
    vm01 = { size = "Standard_B2ats_v2", os_disk_size_gb = 64, os_disk_type = "Premium_LRS" }
    vm02 = { size = "Standard_B2ats_v2", os_disk_size_gb = 64, os_disk_type = "Premium_LRS" }
  }
}

run "one_vm_per_entry_named_for_the_env" {
  command = apply

  assert {
    condition     = keys(output.vms) == ["vm01-dsv-stg02", "vm02-dsv-stg02"]
    error_message = "Each vms entry makes <key>-dsv-<env>"
  }
}

run "rejects_a_bad_vm_key" {
  command = plan

  variables {
    vms = { web = { size = "Standard_B2ats_v2", os_disk_size_gb = 64, os_disk_type = "Premium_LRS" } }
  }

  expect_failures = [var.vms]
}

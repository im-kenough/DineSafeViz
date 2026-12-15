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

# 10-infra's outputs, as its state would hold them.
override_data {
  target = data.terraform_remote_state.infra
  values = {
    outputs = {
      location                     = "canadacentral"
      resource_group_name          = "rg-dsv-stg02-cac-001"
      app_subnet_id                = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Network/virtualNetworks/vnet-dsv-stg02-cac-001/subnets/snet-dsv-stg02-cac-001"
      vm_identity_id               = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-dsv-stg02-cac-001"
      maintenance_configuration_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Maintenance/maintenanceConfigurations/mc-dsv-stg02-cac-001"
    }
  }
}

variables {
  resource_group_name  = "rg-dsv-tfstate"
  storage_account_name = "stdsvtfstate"
  container_name       = "tfstate"
  env                  = "stg02"
  workload             = "dsv"
  region_code          = "cac"
  admin_username       = "dsv-vm-admin"
  admin_ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f test"
  trusted_launch       = true
  vms = {
    "001" = { size = "Standard_B2ats_v2", os_disk_size_gb = 64, os_disk_type = "Premium_LRS" }
    "002" = { size = "Standard_B2ats_v2", os_disk_size_gb = 64, os_disk_type = "Premium_LRS" }
  }
}

run "one_vm_per_entry_named_for_the_env" {
  command = apply

  assert {
    condition     = keys(output.vms) == ["vm-dsv-stg02-cac-001", "vm-dsv-stg02-cac-002"]
    error_message = "Each vms entry makes vm-dsv-<env>-cac-<key>"
  }
}

run "rejects_a_bad_vm_key" {
  command = plan

  variables {
    vms = { web = { size = "Standard_B2ats_v2", os_disk_size_gb = 64, os_disk_type = "Premium_LRS" } }
  }

  expect_failures = [var.vms]
}

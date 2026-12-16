# The provider parses these IDs, so the mocks need real-looking ones.
mock_provider "azurerm" {
  mock_resource "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Network/virtualNetworks/vnet-dsv-stg02-cac-001/subnets/snet-dsv-stg02-cac-001"
    }
  }
  mock_resource "azurerm_network_security_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Network/networkSecurityGroups/nsg-dsv-stg02-cac-001"
    }
  }
}

variables {
  name                = "dsv-stg02-cac-001"
  location            = "canadacentral"
  resource_group_name = "rg-dsv-stg02-cac-001"
  address_space       = "10.20.0.0/16"
  subnet_prefix       = "10.20.0.0/24"
  ssh_source_ip       = "203.0.113.7"
  tags                = { app = "dsv", env = "stg02" }
}

run "names_follow_the_convention" {
  command = apply

  assert {
    condition     = azurerm_virtual_network.this.name == "vnet-dsv-stg02-cac-001"
    error_message = "VNet must be vnet-<name>"
  }
  assert {
    condition     = azurerm_subnet.app.name == "snet-dsv-stg02-cac-001"
    error_message = "Subnet must be snet-<name>"
  }
  assert {
    condition     = azurerm_network_security_group.app.name == "nsg-dsv-stg02-cac-001"
    error_message = "NSG must be nsg-<name>"
  }
}

run "ssh_is_open_to_the_home_ip_only" {
  command = apply

  assert {
    condition     = azurerm_network_security_rule.ssh.source_address_prefix == "203.0.113.7"
    error_message = "SSH must allow only ssh_source_ip"
  }
  assert {
    condition     = azurerm_network_security_rule.ssh.destination_port_range == "22"
    error_message = "The rule must be for port 22"
  }
  assert {
    condition = (
      azurerm_network_security_rule.ssh.access == "Allow" &&
      azurerm_network_security_rule.ssh.direction == "Inbound" &&
      azurerm_network_security_rule.ssh.protocol == "Tcp"
    )
    error_message = "The rule must allow inbound TCP"
  }
  assert {
    condition     = output.ssh_source == "203.0.113.7"
    error_message = "ssh_source must report the allowed address"
  }
}

run "subnet_reaches_key_vault_and_storage_by_service_endpoint" {
  command = apply

  assert {
    condition = toset([for e in azurerm_subnet.app.service_endpoint : e.service]) == toset([
      "Microsoft.KeyVault", "Microsoft.Storage",
    ])
    error_message = "The subnet needs the Key Vault and Storage service endpoints"
  }
  assert {
    condition     = azurerm_subnet.app.default_outbound_access_enabled == false
    error_message = "No default outbound access; the VM uses its public IP"
  }
  assert {
    condition     = azurerm_subnet_network_security_group_association.app.subnet_id == azurerm_subnet.app.id
    error_message = "The NSG must be on the subnet"
  }
}

run "rejects_an_ssh_source_with_a_mask" {
  command = plan

  variables {
    ssh_source_ip = "203.0.113.0/24"
  }

  expect_failures = [var.ssh_source_ip]
}

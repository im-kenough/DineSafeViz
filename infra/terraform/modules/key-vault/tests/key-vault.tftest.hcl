# The provider parses these IDs, so the mocks need real-looking ones.
mock_provider "azurerm" {
  mock_resource "azurerm_key_vault" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.KeyVault/vaults/kv-dsv-stg02-cac-001"
    }
  }
}
mock_provider "random" {}
mock_provider "time" {}

variables {
  name                       = "kv-dsv-stg02-cac-001"
  location                   = "canadacentral"
  resource_group_name        = "rg-dsv-stg02-cac-001"
  tenant_id                  = "00000000-0000-0000-0000-00000000000a"
  purge_protection_enabled   = false
  soft_delete_retention_days = 7
  allowed_ip                 = "203.0.113.7"
  allowed_subnet_ids         = ["/subscriptions/x/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/s"]
  secret_names               = ["dsv-db-password", "dsv-db-app-password"]
  secret_officers = {
    terraform = { principal_id = "11111111-1111-1111-1111-111111111111", principal_type = "ServicePrincipal" }
  }
  secret_users = {
    vm = { principal_id = "22222222-2222-2222-2222-222222222222", principal_type = "ServicePrincipal" }
  }
  tags = { app = "dsv", env = "stg02" }
}

run "vault_uses_rbac_and_denies_by_default" {
  command = apply

  assert {
    condition     = azurerm_key_vault.this.rbac_authorization_enabled
    error_message = "The vault must use Azure RBAC, not access policies"
  }
  assert {
    condition = (
      azurerm_key_vault.this.network_acls[0].default_action == "Deny" &&
      azurerm_key_vault.this.network_acls[0].bypass == "None"
    )
    error_message = "The firewall must deny by default, with no bypass"
  }
  assert {
    condition     = output.ip_rules == toset(["203.0.113.7/32"])
    error_message = "Key Vault must allow allowed_ip as a /32"
  }
  assert {
    condition     = azurerm_key_vault.this.purge_protection_enabled == false
    error_message = "purge_protection_enabled must pass through"
  }
}

run "secrets_are_write_only" {
  command = apply

  assert {
    condition     = output.secret_names == toset(["dsv-db-password", "dsv-db-app-password"])
    error_message = "One secret per name"
  }
  assert {
    condition     = alltrue([for s in azurerm_key_vault_secret.this : s.value == null])
    error_message = "No secret may be set through value, which state keeps"
  }
  assert {
    condition     = alltrue([for s in azurerm_key_vault_secret.this : s.value_wo_version == 1])
    error_message = "Secrets start at version 1"
  }
}

run "raising_a_version_rotates_only_that_secret" {
  command = apply

  variables {
    secret_versions = { "dsv-db-password" = 2 }
  }

  assert {
    condition     = azurerm_key_vault_secret.this["dsv-db-password"].value_wo_version == 2
    error_message = "secret_versions must set that secret's version"
  }
  assert {
    condition     = azurerm_key_vault_secret.this["dsv-db-app-password"].value_wo_version == 1
    error_message = "Other secrets keep version 1"
  }
}

run "roles_go_to_the_listed_principals" {
  command = apply

  assert {
    condition = (
      azurerm_role_assignment.officers["terraform"].role_definition_name == "Key Vault Secrets Officer" &&
      azurerm_role_assignment.officers["terraform"].principal_id == "11111111-1111-1111-1111-111111111111"
    )
    error_message = "Officers get Key Vault Secrets Officer"
  }
  assert {
    condition = (
      azurerm_role_assignment.users["vm"].role_definition_name == "Key Vault Secrets User" &&
      azurerm_role_assignment.users["vm"].scope == azurerm_key_vault.this.id
    )
    error_message = "Users get Key Vault Secrets User on the vault"
  }
}

run "rejects_an_allowed_ip_with_a_mask" {
  command = plan

  variables {
    allowed_ip = "203.0.113.7/32"
  }

  expect_failures = [var.allowed_ip]
}

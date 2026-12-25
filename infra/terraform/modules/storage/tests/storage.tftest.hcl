# The provider parses these IDs, so the mocks need real-looking ones.
mock_provider "azurerm" {
  mock_resource "azurerm_storage_account" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Storage/storageAccounts/stdsvstg02cac001"
    }
  }
  mock_resource "azurerm_storage_container" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.Storage/storageAccounts/stdsvstg02cac001/blobServices/default/containers/dinesafe"
    }
  }
}

variables {
  name                = "stdsvstg02cac001"
  location            = "canadacentral"
  resource_group_name = "rg-dsv-stg02-cac-001"
  container_name      = "dinesafe"
  allowed_ip          = "203.0.113.7"
  allowed_subnet_ids  = ["/subscriptions/x/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/s"]
  blob_contributors = {
    vm = { principal_id = "22222222-2222-2222-2222-222222222222", principal_type = "ServicePrincipal" }
  }
  blob_readers = {
    operators = { principal_id = "33333333-3333-3333-3333-333333333333", principal_type = "Group" }
  }
  tags = { app = "dsv", env = "stg02" }
}

run "account_takes_entra_id_only_and_denies_by_default" {
  command = apply

  assert {
    condition     = azurerm_storage_account.this.shared_access_key_enabled == false
    error_message = "Shared keys must be off"
  }
  assert {
    condition     = azurerm_storage_account.this.allow_nested_items_to_be_public == false
    error_message = "No public blobs"
  }
  assert {
    condition     = azurerm_storage_account.this.min_tls_version == "TLS1_2"
    error_message = "TLS 1.2 or later"
  }
  assert {
    condition     = azurerm_storage_account.this.network_rules[0].default_action == "Deny"
    error_message = "The firewall must deny by default"
  }
  assert {
    condition     = output.ip_rules == toset(["203.0.113.7"])
    error_message = "Storage must allow allowed_ip as a bare address (it rejects /32)"
  }
}

run "old_blob_versions_are_cleaned_up" {
  command = apply

  assert {
    condition     = azurerm_storage_account.this.blob_properties[0].versioning_enabled
    error_message = "Blob versioning must be on"
  }
  assert {
    condition     = azurerm_storage_management_policy.this.rule[0].actions[0].version[0].delete_after_days_since_creation == 30
    error_message = "Old versions are deleted after 30 days"
  }
  assert {
    condition     = azurerm_storage_management_policy.this.rule[0].filters[0].blob_types == toset(["blockBlob"])
    error_message = "The rule covers block blobs"
  }
}

run "deleted_blobs_and_containers_can_be_restored_for_a_week" {
  command = apply

  assert {
    condition     = azurerm_storage_account.this.blob_properties[0].delete_retention_policy[0].days == 7
    error_message = "Deleted blobs are kept for 7 days"
  }
  assert {
    condition     = azurerm_storage_account.this.blob_properties[0].container_delete_retention_policy[0].days == 7
    error_message = "A deleted container is kept for 7 days"
  }
}

run "container_is_private_and_roles_are_scoped_to_it" {
  command = apply

  assert {
    condition     = azurerm_storage_container.this.name == "dinesafe" && azurerm_storage_container.this.container_access_type == "private"
    error_message = "One private container"
  }
  assert {
    condition = (
      azurerm_role_assignment.contributors["vm"].role_definition_name == "Storage Blob Data Contributor" &&
      azurerm_role_assignment.contributors["vm"].scope == azurerm_storage_container.this.id
    )
    error_message = "Contributors get Storage Blob Data Contributor on the container"
  }
  assert {
    condition = (
      azurerm_role_assignment.readers["operators"].role_definition_name == "Storage Blob Data Reader" &&
      azurerm_role_assignment.readers["operators"].scope == azurerm_storage_container.this.id
    )
    error_message = "Readers get Storage Blob Data Reader on the container"
  }
}

run "rejects_a_name_storage_would_refuse" {
  command = plan

  variables {
    name = "stdsv-stg02"
  }

  expect_failures = [var.name]
}

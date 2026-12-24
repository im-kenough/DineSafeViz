# The provider parses these IDs, so the mocks need real-looking ones.
mock_provider "azurerm" {
  mock_resource "azurerm_resource_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001"
    }
  }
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
  mock_resource "azurerm_key_vault" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.KeyVault/vaults/kv-dsv-stg02-cac-001"
    }
  }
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
  mock_resource "azurerm_user_assigned_identity" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-dsv-stg02-cac-001/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-dsv-stg02-cac-001"
      principal_id = "22222222-2222-2222-2222-222222222222"
    }
  }
  mock_data "azurerm_client_config" {
    defaults = {
      object_id = "11111111-1111-1111-1111-111111111111"
      tenant_id = "00000000-0000-0000-0000-00000000000a"
    }
  }
}
mock_provider "random" {}
mock_provider "azuread" {
  mock_resource "azuread_application" {
    defaults = {
      id        = "/applications/44444444-4444-4444-4444-444444444444"
      client_id = "55555555-5555-5555-5555-555555555555"
    }
  }
  mock_resource "azuread_service_principal" {
    defaults = {
      object_id = "66666666-6666-6666-6666-666666666666"
    }
  }
}
mock_provider "time" {
  # 10-infra stamps the first maintenance window from this time.
  mock_resource "time_static" {
    defaults = {
      rfc3339 = "2026-11-27T23:30:00Z"
    }
  }
}

variables {
  env                           = "stg02"
  workload                      = "dsv"
  location                      = "canadacentral"
  region_code                   = "cac"
  instance                      = "001"
  address_space                 = "10.20.0.0/16"
  subnet_prefix                 = "10.20.0.0/24"
  home_ip                       = "203.0.113.7"
  operator_group_object_id      = "33333333-3333-3333-3333-333333333333"
  rg_lock                       = false
  kv_purge_protection           = false
  kv_soft_delete_retention_days = 7
  github_repository             = "example-owner/DineSafeViz"
}

run "names_and_tags_come_from_env" {
  command = apply

  assert {
    condition     = azurerm_resource_group.this.name == "rg-dsv-stg02-cac-001"
    error_message = "RG must be rg-dsv-<env>-cac-001"
  }
  assert {
    condition     = azurerm_resource_group.this.tags == tomap({ app = "dsv", workload = "dsv", env = "stg02", managed_by = "terraform" })
    error_message = "Tags must be app, workload, env, and managed_by"
  }
  assert {
    condition     = output.key_vault_name == "kv-dsv-stg02-cac-001" && output.storage_account_name == "stdsvstg02cac001"
    error_message = "Vault and storage names follow the convention"
  }
  assert {
    condition     = azurerm_user_assigned_identity.vm.name == "id-dsv-stg02-cac-001"
    error_message = "Identity must be id-dsv-<env>-cac-001"
  }
}

run "the_app_gets_its_five_passwords" {
  command = apply

  assert {
    condition = module.key_vault.secret_names == toset([
      "dsv-db-password", "dsv-db-migrator-password", "dsv-db-app-password", "dsv-db-grafana-password",
      "dsv-analytics-admin-password",
    ])
    error_message = "scripts/fetch-secrets.sh reads exactly these five"
  }
}

run "home_ip_reaches_ssh_and_both_firewalls" {
  command = apply

  variables {
    home_ip = "198.51.100.23"
  }

  assert {
    condition = (
      module.network.ssh_source == "198.51.100.23" &&
      module.key_vault.ip_rules == toset(["198.51.100.23/32"]) &&
      module.storage.ip_rules == toset(["198.51.100.23"])
    )
    error_message = "A new home_ip must update the SSH rule and both firewalls in one apply"
  }
}

run "patching_runs_saturdays_from_the_maintenance_configuration" {
  command = apply

  assert {
    condition = (
      azurerm_maintenance_configuration.vms.name == "mc-dsv-stg02-cac-001" &&
      azurerm_maintenance_configuration.vms.scope == "InGuestPatch" &&
      azurerm_maintenance_configuration.vms.window[0].recur_every == "1Week Saturday"
    )
    error_message = "The maintenance configuration patches weekly on Saturdays"
  }
  assert {
    # Azure rejects a start in the past, so a rebuild on any day must work.
    condition     = azurerm_maintenance_configuration.vms.window[0].start_date_time == "2026-11-28 00:00"
    error_message = "The first window starts the day after the build, at 00:00"
  }
}

run "operators_manage_the_vms" {
  command = apply

  assert {
    condition = (
      azurerm_role_assignment.operators_vm_contributor.role_definition_name == "Virtual Machine Contributor" &&
      azurerm_role_assignment.operators_vm_contributor.principal_type == "Group"
    )
    error_message = "The operator group gets Virtual Machine Contributor on the RG"
  }
}

run "github_actions_power_the_vms_in_this_rg_only" {
  command = plan

  assert {
    condition     = azuread_application_federated_identity_credential.github_vm_power.subject == "repo:example-owner/DineSafeViz:environment:stg02"
    error_message = "The OIDC subject is this repo's GitHub Environment named after the env"
  }
  assert {
    condition     = endswith(azurerm_role_assignment.github_vm_power.scope, "/resourceGroups/rg-dsv-stg02-cac-001")
    error_message = "GitHub Actions gets the role on the env's RG, never the subscription"
  }
  assert {
    condition     = azurerm_role_assignment.github_vm_power.role_definition_name == "Virtual Machine Contributor"
    error_message = "GitHub Actions gets Virtual Machine Contributor to deploy with Run Command"
  }
}

run "github_actions_snapshot_prod_only" {
  command = plan

  variables {
    env = "prod01"
  }

  assert {
    condition     = azurerm_role_assignment.github_snapshots[0].role_definition_name == "Disk Snapshot Contributor"
    error_message = "On prod, GitHub Actions can snapshot the OS disk before a deploy"
  }
}

run "github_actions_no_snapshots_on_stg" {
  command = plan

  assert {
    condition     = length(azurerm_role_assignment.github_snapshots) == 0
    error_message = "stg has no backups, so GitHub Actions gets no snapshot role"
  }
}

run "lock_only_when_asked" {
  command = apply

  assert {
    condition     = length(azurerm_management_lock.rg) == 0
    error_message = "No lock when rg_lock is false"
  }
}

run "lock_when_asked" {
  command = plan

  variables {
    rg_lock = true
  }

  assert {
    condition     = length(azurerm_management_lock.rg) == 1
    error_message = "rg_lock = true locks the RG"
  }
}

# A new region or instance is a naming.conf change only; every name follows.
run "names_follow_workload_region_and_instance" {
  command = plan

  variables {
    workload    = "abc"
    location    = "canadaeast"
    region_code = "cae"
    instance    = "002"
  }

  assert {
    condition     = azurerm_resource_group.this.name == "rg-abc-stg02-cae-002" && azurerm_resource_group.this.location == "canadaeast"
    error_message = "RG must be rg-<workload>-<env>-<region_code>-<instance>, in location"
  }
  assert {
    condition     = module.storage.name == "stabcstg02cae002" && azurerm_resource_group.this.tags.workload == "abc"
    error_message = "Storage name and workload tag must use the variables"
  }
}

run "rejects_a_bad_env_name" {
  command = plan

  variables {
    env = "stg2"
  }

  expect_failures = [var.env]
}

# storage module: the raw-zone storage account and container, its lifecycle
# rules, and the data roles on the container.

# Accepted Trivy findings, so they don't show up in code scanning:
# - AZU-0057 (logging): Log Analytics costs money, and only the pipeline uses this.
# - AZU-0058 (geo-redundant copies): costs about twice as much as LRS.
# - AZU-0060 (customer-managed key): Microsoft-managed keys already encrypt it.
# - AZU-0061 (second encryption layer): can only be set at creation, so turning
#   it on would delete and rebuild the account.
#trivy:ignore:AZU-0057 trivy:ignore:AZU-0058 trivy:ignore:AZU-0060 trivy:ignore:AZU-0061
resource "azurerm_storage_account" "this" {
  name                             = var.name
  resource_group_name              = var.resource_group_name
  location                         = var.location
  account_kind                     = "StorageV2"
  account_tier                     = "Standard"
  account_replication_type         = "LRS"
  min_tls_version                  = "TLS1_2"
  https_traffic_only_enabled       = true
  shared_access_key_enabled        = false
  default_to_oauth_authentication  = true
  allow_nested_items_to_be_public  = false
  cross_tenant_replication_enabled = false
  tags                             = var.tags

  blob_properties {
    versioning_enabled = true

    # The raw zone is the only backup of the data, so a deleted blob can be
    # restored for a week. So can the whole container.
    delete_retention_policy {
      days = 7
    }
    container_delete_retention_policy {
      days = 7
    }
  }

  # Storage takes a bare address here. It rejects /31 and /32.
  network_rules {
    default_action             = "Deny"
    bypass                     = ["AzureServices"]
    ip_rules                   = [var.allowed_ip]
    virtual_network_subnet_ids = var.allowed_subnet_ids
  }
}

resource "azurerm_storage_container" "this" {
  name                  = var.container_name
  storage_account_id    = azurerm_storage_account.this.id
  container_access_type = "private"
}

resource "azurerm_storage_management_policy" "this" {
  storage_account_id = azurerm_storage_account.this.id

  rule {
    name    = "delete-old-versions"
    enabled = true

    filters {
      blob_types = ["blockBlob"]
    }

    actions {
      version {
        delete_after_days_since_creation = var.old_version_days
      }
    }
  }
}

resource "azurerm_role_assignment" "contributors" {
  for_each             = var.blob_contributors
  scope                = azurerm_storage_container.this.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = each.value.principal_id
  principal_type       = each.value.principal_type
}

resource "azurerm_role_assignment" "readers" {
  for_each             = var.blob_readers
  scope                = azurerm_storage_container.this.id
  role_definition_name = "Storage Blob Data Reader"
  principal_id         = each.value.principal_id
  principal_type       = each.value.principal_type
}

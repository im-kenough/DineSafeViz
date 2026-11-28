output "resource_group_name" {
  description = "The env's resource group."
  value       = azurerm_resource_group.this.name
}

output "key_vault_name" {
  description = "The env's Key Vault."
  value       = module.key_vault.name
}

output "storage_account_name" {
  description = "The env's storage account (the pipeline's raw zone)."
  value       = module.storage.name
}

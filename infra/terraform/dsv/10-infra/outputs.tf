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

# Not secrets, but keep them out of committed tfvars and issues.
output "github_vm_power_client_id" {
  description = "Client ID GitHub Actions logs in with (azure/login client-id)."
  value       = azuread_application.github_vm_power.client_id
}

output "tenant_id" {
  description = "The Entra tenant ID (azure/login tenant-id)."
  value       = data.azurerm_client_config.current.tenant_id
}

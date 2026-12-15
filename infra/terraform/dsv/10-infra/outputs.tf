# Outputs of the 10-infra stack. 20-vms reads them from this stack's state.

output "resource_group_name" {
  description = "The env's resource group."
  value       = azurerm_resource_group.this.name
}

output "location" {
  description = "The env's Azure region."
  value       = azurerm_resource_group.this.location
}

# 20-vms reads these four from this stack's state.
output "app_subnet_id" {
  description = "The subnet the app VMs join."
  value       = module.network.subnet_id
}

output "vm_identity_id" {
  description = "The user-assigned managed identity the app VMs use."
  value       = azurerm_user_assigned_identity.vm.id
}

output "maintenance_configuration_id" {
  description = "The maintenance configuration (patch window) the app VMs join."
  value       = azurerm_maintenance_configuration.vms.id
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

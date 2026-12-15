# Values the storage module returns to the stack that calls it.

output "name" {
  description = "Name of the storage account."
  value       = azurerm_storage_account.this.name
}

output "ip_rules" {
  description = "Public addresses the firewall allows."
  value       = azurerm_storage_account.this.network_rules[0].ip_rules
}

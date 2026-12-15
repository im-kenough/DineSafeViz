# Values the key-vault module returns to the stack that calls it.

output "id" {
  description = "ID of the vault."
  value       = azurerm_key_vault.this.id
}

output "name" {
  description = "Name of the vault."
  value       = azurerm_key_vault.this.name
}

output "ip_rules" {
  description = "Public addresses the firewall allows."
  value       = azurerm_key_vault.this.network_acls[0].ip_rules
}

output "secret_names" {
  description = "Names of the generated secrets."
  value       = toset(keys(azurerm_key_vault_secret.this))
}

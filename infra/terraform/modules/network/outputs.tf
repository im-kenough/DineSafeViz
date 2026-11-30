output "subnet_id" {
  description = "ID of the app subnet."
  value       = azurerm_subnet.app.id
}

output "ssh_source" {
  description = "The address the SSH rule allows."
  value       = azurerm_network_security_rule.ssh.source_address_prefix
}

# Values the network module returns to the stack that calls it.

output "subnet_id" {
  description = "ID of the app subnet."
  # Read from the NSG association, not the subnet, so anything using this ID
  # (Key Vault and Storage network rules) waits until the NSG is attached.
  # Azure rejects them while the attach has the subnet in "Updating" state.
  value = azurerm_subnet_network_security_group_association.app.subnet_id
}

output "ssh_source" {
  description = "The address the SSH rule allows."
  value       = azurerm_network_security_rule.ssh.source_address_prefix
}

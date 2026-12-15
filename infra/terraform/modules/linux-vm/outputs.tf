# Values the linux-vm module returns to the stack that calls it.

output "name" {
  description = "VM name."
  value       = azurerm_linux_virtual_machine.this.name
}

output "public_ip" {
  description = "VM public IP."
  value       = azurerm_public_ip.this.ip_address
}

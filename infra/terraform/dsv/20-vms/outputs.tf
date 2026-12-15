# Outputs of the 20-vms stack, printed after each apply.

output "vms" {
  description = "Public IP of each VM, by VM name."
  value       = { for m in module.vm : m.name => m.public_ip }
}

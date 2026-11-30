output "vms" {
  description = "Public IP of each VM, by VM name."
  value       = { for m in module.vm : m.name => m.public_ip }
}

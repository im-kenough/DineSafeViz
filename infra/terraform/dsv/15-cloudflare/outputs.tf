# Outputs of the 15-cloudflare stack, printed after each apply.

output "tunnel_name" {
  description = "Name of the env's tunnel."
  value       = module.tunnel.tunnel_name
}

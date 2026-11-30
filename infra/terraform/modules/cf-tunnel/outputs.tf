output "tunnel_id" {
  description = "ID of the tunnel."
  value       = cloudflare_zero_trust_tunnel_cloudflared.this.id
}

output "tunnel_name" {
  description = "Name of the tunnel."
  value       = cloudflare_zero_trust_tunnel_cloudflared.this.name
}

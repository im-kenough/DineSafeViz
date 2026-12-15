# cf-tunnel module: a Cloudflare Tunnel, its routes, and the DNS record that
# points the hostname at it.

# config_src = "cloudflare": the routes live in Cloudflare (the _config
# resource below). No tunnel_secret is set, so Cloudflare makes it and it
# never reaches the state. infra/scripts/dsv-put-tunnel-token.sh copies the
# run token to Key Vault.
resource "cloudflare_zero_trust_tunnel_cloudflared" "this" {
  account_id = var.account_id
  name       = var.name
  config_src = "cloudflare"
}

resource "cloudflare_zero_trust_tunnel_cloudflared_config" "this" {
  account_id = var.account_id
  tunnel_id  = cloudflare_zero_trust_tunnel_cloudflared.this.id

  config = {
    ingress = [
      {
        hostname = var.hostname
        service  = var.service
      },
      {
        service = "http_status:404"
      },
    ]
  }
}

resource "cloudflare_dns_record" "this" {
  zone_id = var.zone_id
  name    = var.hostname
  type    = "CNAME"
  content = "${cloudflare_zero_trust_tunnel_cloudflared.this.id}.cfargotunnel.com"
  proxied = true
  ttl     = 1
  comment = "Cloudflare Tunnel ${var.name}. Managed by Terraform (15-cloudflare)."
}

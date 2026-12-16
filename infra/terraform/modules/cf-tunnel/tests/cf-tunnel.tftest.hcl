mock_provider "cloudflare" {}

variables {
  account_id = "0123456789abcdef0123456789abcdef"
  zone_id    = "fedcba9876543210fedcba9876543210"
  name       = "tunnel-dsv-stg02-cac-001"
  hostname   = "stg02.dinesafeviz.com"
}

run "tunnel_secret_never_reaches_state" {
  command = apply

  assert {
    condition     = cloudflare_zero_trust_tunnel_cloudflared.this.config_src == "cloudflare"
    error_message = "The tunnel's config must live in Cloudflare"
  }
  assert {
    condition     = cloudflare_zero_trust_tunnel_cloudflared.this.tunnel_secret == null
    error_message = "No tunnel_secret: Cloudflare makes it, and state never holds it"
  }
}

run "hostname_goes_to_nginx_and_the_rest_gets_404" {
  command = apply

  assert {
    condition = (
      cloudflare_zero_trust_tunnel_cloudflared_config.this.config.ingress[0].hostname == "stg02.dinesafeviz.com" &&
      cloudflare_zero_trust_tunnel_cloudflared_config.this.config.ingress[0].service == "http://dsv-nginx:80"
    )
    error_message = "The hostname routes to dsv-nginx on port 80"
  }
  assert {
    condition     = cloudflare_zero_trust_tunnel_cloudflared_config.this.config.ingress[1].service == "http_status:404"
    error_message = "The last rule is a 404 catch-all"
  }
}

run "dns_points_at_the_tunnel" {
  command = apply

  assert {
    condition = (
      cloudflare_dns_record.this.type == "CNAME" &&
      cloudflare_dns_record.this.proxied &&
      cloudflare_dns_record.this.name == "stg02.dinesafeviz.com" &&
      cloudflare_dns_record.this.content == "${cloudflare_zero_trust_tunnel_cloudflared.this.id}.cfargotunnel.com"
    )
    error_message = "A proxied CNAME from the hostname to <tunnel-id>.cfargotunnel.com"
  }
}

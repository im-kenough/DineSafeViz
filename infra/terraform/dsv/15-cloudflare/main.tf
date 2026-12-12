data "cloudflare_zone" "this" {
  filter = {
    name = var.zone_name
  }
}

# Creates:
# - a Cloudflare Tunnel for the DSV environment.
# - a DNS record for the tunnel in the Cloudflare zone.
module "tunnel" {
  source     = "../../modules/cf-tunnel"
  account_id = var.cloudflare_account_id
  zone_id    = data.cloudflare_zone.this.id
  name       = "tunnel-${var.workload}-${var.env}-${var.region_code}-${var.instance}"
  hostname   = var.hostname
}

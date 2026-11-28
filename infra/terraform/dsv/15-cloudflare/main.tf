data "cloudflare_zone" "this" {
  filter = {
    name = var.zone_name
  }
}

module "tunnel" {
  source     = "../../modules/cf-tunnel"
  account_id = var.cloudflare_account_id
  zone_id    = data.cloudflare_zone.this.id
  name       = "tunnel-dsv-${var.env}"
  hostname   = var.hostname
}

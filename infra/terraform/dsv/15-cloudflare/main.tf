# 15-cloudflare stack: the env's Cloudflare Tunnel and its DNS record, plus
# the www redirect for envs that set www_redirect.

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

# ---------------------------------------------------------------------------
# www redirect (envs with www_redirect = true, like prod01)
# ---------------------------------------------------------------------------

# A proxied record, so requests for www reach Cloudflare and the redirect
# rule below. The redirect answers them, so the target never gets traffic.
resource "cloudflare_dns_record" "www" {
  count   = var.www_redirect ? 1 : 0
  zone_id = data.cloudflare_zone.this.id
  name    = "www.${var.hostname}"
  type    = "CNAME"
  content = var.hostname
  proxied = true
  ttl     = 1
  comment = "Redirects to ${var.hostname}. Managed by Terraform (15-cloudflare)."
}

# Sends www.<hostname>/<path>?<query> to https://<hostname>/<path>?<query>
# with a 301 (permanent). This is the zone's Single Redirects ruleset: a zone
# has only one, so a ruleset made in the dashboard must be deleted first.
resource "cloudflare_ruleset" "www_redirect" {
  count   = var.www_redirect ? 1 : 0
  zone_id = data.cloudflare_zone.this.id
  name    = "dsv www redirect"
  kind    = "zone"
  phase   = "http_request_dynamic_redirect"

  rules = [
    {
      description = "www.${var.hostname} to ${var.hostname}. Managed by Terraform (15-cloudflare)."
      expression  = "(http.host eq \"www.${var.hostname}\")"
      action      = "redirect"
      action_parameters = {
        from_value = {
          status_code           = 301
          preserve_query_string = true
          target_url = {
            expression = "concat(\"https://${var.hostname}\", http.request.uri.path)"
          }
        }
      }
    },
  ]
}

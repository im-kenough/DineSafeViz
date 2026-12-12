mock_provider "cloudflare" {
  mock_data "cloudflare_zone" {
    defaults = {
      id = "fedcba9876543210fedcba9876543210"
    }
  }
}

variables {
  env                   = "stg02"
  workload              = "dsv"
  region_code           = "cac"
  instance              = "001"
  cloudflare_account_id = "0123456789abcdef0123456789abcdef"
  zone_name             = "dinesafeviz.com"
  hostname              = "stg02.dinesafeviz.com"
}

run "tunnel_is_named_for_the_env" {
  command = apply

  assert {
    condition     = output.tunnel_name == "tunnel-dsv-stg02-cac-001"
    error_message = "dsv-put-tunnel-token.sh finds the tunnel as tunnel-dsv-<env>"
  }
}

run "rejects_a_hostname_outside_the_zone" {
  command = plan

  variables {
    hostname = "stg02.example.com"
  }

  expect_failures = [var.hostname]
}

run "no_www_redirect_by_default" {
  command = plan

  assert {
    condition     = length(cloudflare_dns_record.www) == 0 && length(cloudflare_ruleset.www_redirect) == 0
    error_message = "only envs that set www_redirect get the www record and redirect"
  }
}

run "www_redirects_to_the_hostname" {
  command = plan

  variables {
    hostname     = "dinesafeviz.com"
    www_redirect = true
  }

  assert {
    condition     = cloudflare_dns_record.www[0].name == "www.dinesafeviz.com" && cloudflare_dns_record.www[0].proxied
    error_message = "www needs a proxied record, so Cloudflare sees its requests"
  }

  assert {
    condition     = cloudflare_ruleset.www_redirect[0].rules[0].expression == "(http.host eq \"www.dinesafeviz.com\")"
    error_message = "the rule matches only www"
  }

  assert {
    condition     = cloudflare_ruleset.www_redirect[0].rules[0].action_parameters.from_value.status_code == 301
    error_message = "the redirect is permanent"
  }
}

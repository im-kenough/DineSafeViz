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

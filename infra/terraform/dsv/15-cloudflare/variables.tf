# Inputs for the 15-cloudflare stack. Each env sets them in envs/<env>/15-cloudflare.tfvars.

variable "env" {
  description = "Environment name, like stg01. dsv-env.sh sets it as TF_VAR_env."
  type        = string

  validation {
    condition     = can(regex("^(stg|prod)[0-9]{2}$", var.env))
    error_message = "env must be stg or prod plus two digits, like stg02."
  }
}

# CAF naming: {type}-{workload}-{env}-{region}-{instance}, like rg-dsv-stg01-cac-001.
# docs/ref/naming/naming-convention.md
variable "workload" {
  description = "Workload name in resource names, like dsv. From envs/<env>/naming.conf (TF_VAR_workload)."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]+$", var.workload))
    error_message = "workload must be lowercase letters and digits only (storage account names allow nothing else)."
  }
}

variable "region_code" {
  description = "Short region name in resource names, like cac for canadacentral. From envs/<env>/naming.conf (TF_VAR_region_code)."
  type        = string
}

variable "instance" {
  description = "Three-digit instance number at the end of resource names. From envs/<env>/naming.conf (TF_VAR_instance)."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{3}$", var.instance))
    error_message = "instance must be three digits, like 001."
  }
}

variable "cloudflare_account_id" {
  description = "Cloudflare account ID. TF_VAR_cloudflare_account_id, from ~/.config/dsv/<env>.env."
  type        = string
}

variable "zone_name" {
  description = "The domain, like dinesafeviz.com."
  type        = string
}

variable "hostname" {
  description = "The env's public hostname, inside zone_name."
  type        = string

  validation {
    condition     = var.hostname == var.zone_name || endswith(var.hostname, ".${var.zone_name}")
    error_message = "hostname must be in zone_name."
  }
}

variable "www_redirect" {
  description = "Redirect www.<hostname> to https://<hostname> with a 301. For the apex hostname (prod)."
  type        = bool
  default     = false
}

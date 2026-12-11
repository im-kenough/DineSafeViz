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
variable "region_code" {
  description = "Short region name in resource names, like cac for canadacentral."
  type        = string
  default     = "cac"
}

variable "instance" {
  description = "Three-digit instance number at the end of resource names."
  type        = string
  default     = "001"

  validation {
    condition     = can(regex("^[0-9]{3}$", var.instance))
    error_message = "instance must be three digits, like 001."
  }
}

variable "location" {
  description = "Azure region."
  type        = string
  default     = "canadacentral"
}

variable "address_space" {
  description = "The VNet's range."
  type        = string
}

variable "subnet_prefix" {
  description = "The app subnet's range."
  type        = string
}

variable "home_ip" {
  description = "Your public IPv4 address. TF_VAR_home_ip, from ~/.config/dsv/<env>.env."
  type        = string
}

variable "operator_group_object_id" {
  description = "Object ID of the env's hand-made operator group. TF_VAR_operator_group_object_id."
  type        = string
}

variable "rg_lock" {
  description = "Put a CanNotDelete lock on the RG. The Terraform SP needs rights to manage locks first; Contributor has none."
  type        = bool
}

variable "kv_purge_protection" {
  description = "Turn on Key Vault purge protection. Off for stg, so a destroyed vault can be purged and rebuilt."
  type        = bool
}

variable "kv_soft_delete_retention_days" {
  description = "Days a deleted vault is kept (7 to 90)."
  type        = number
  default     = 90
}

variable "secret_versions" {
  description = "Raise a secret's number to rotate it, like { \"dsv-db-password\" = 2 }."
  type        = map(number)
  default     = {}
}

variable "maintenance_recur" {
  description = "How often the window repeats."
  type        = string
  default     = "1Week Saturday"
}

variable "github_repository" {
  description = "The GitHub repo whose Actions may power the VMs, like <owner>/DineSafeViz."
  type        = string

  validation {
    condition     = can(regex("^[^/]+/[^/]+$", var.github_repository))
    error_message = "github_repository must be <owner>/<repo>."
  }
}

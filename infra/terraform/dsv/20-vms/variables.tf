# Inputs for the 20-vms stack. Each env sets them in envs/<env>/20-vms.tfvars.

variable "env" {
  description = "Environment name, like stg01. dsv-env.sh sets it as TF_VAR_env."
  type        = string

  validation {
    condition     = can(regex("^(stg|prod)[0-9]{2}$", var.env))
    error_message = "env must be stg or prod plus two digits, like stg02."
  }
}

# CAF naming: {type}-{workload}-{env}-{region}-{instance}, like vm-dsv-stg01-cac-001.
# Each VM's key in var.vms is its instance.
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

variable "admin_username" {
  description = "Admin user on every VM. The Ansible inventory's ansible_user must match."
  type        = string
}

variable "admin_ssh_public_key" {
  description = "The env's Ed25519 public key. TF_VAR_admin_ssh_public_key, from DSV_SSH_KEY.pub."
  type        = string
}

variable "trusted_launch" {
  description = "Secure boot and vTPM on every VM."
  type        = bool
}

variable "vms" {
  description = "The env's VMs, by instance number (001, 002, ...)."
  type = map(object({
    size            = string
    os_disk_size_gb = number
    os_disk_type    = string
  }))

  validation {
    condition     = alltrue([for k in keys(var.vms) : can(regex("^[0-9]{3}$", k))])
    error_message = "vms keys must be three digits, like 001."
  }
}

# The Terraform state backend, from envs/<env>/backend.hcl (dsv-tf.sh passes
# it as a var file). Used to read 10-infra's state.
variable "resource_group_name" {
  description = "The Terraform state backend's resource group (not the app's), from envs/<env>/backend.hcl."
  type        = string
}

variable "storage_account_name" {
  description = "The Terraform state backend's storage account, from envs/<env>/backend.hcl."
  type        = string
}

variable "container_name" {
  description = "The Terraform state backend's blob container, from envs/<env>/backend.hcl."
  type        = string
}

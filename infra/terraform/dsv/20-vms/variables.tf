variable "env" {
  description = "Environment name, like stg02. dsv-env.sh sets it as TF_VAR_env."
  type        = string

  validation {
    condition     = can(regex("^(stg|prod)[0-9]{2}$", var.env))
    error_message = "env must be stg or prod plus two digits, like stg02."
  }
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
  description = "The env's VMs, by short name (vm01, vm02, ...)."
  type = map(object({
    size            = string
    os_disk_size_gb = number
    os_disk_type    = string
  }))

  validation {
    condition     = alltrue([for k in keys(var.vms) : can(regex("^vm[0-9]{2}$", k))])
    error_message = "vms keys must be vm plus two digits, like vm01."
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

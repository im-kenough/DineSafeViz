# Inputs for the linux-vm module.

variable "vm_name" {
  description = "VM and host name, like vm01-dsv-stg02."
  type        = string
}

variable "nic_name" {
  description = "NIC name, like nic-dsv-stg02-vm01."
  type        = string
}

variable "pip_name" {
  description = "Public IP name, like pip-dsv-stg02-vm01."
  type        = string
}

variable "os_disk_name" {
  description = "OS disk name, like osdisk-vm01-dsv-stg02."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the VM."
  type        = string
}

variable "subnet_id" {
  description = "Subnet for the NIC."
  type        = string
}

variable "size" {
  description = "VM size, like Standard_B2ats_v2."
  type        = string
}

variable "admin_username" {
  description = "The admin user that Azure creates."
  type        = string
}

variable "admin_ssh_public_key" {
  description = "The admin user's Ed25519 public key (TF_VAR_admin_ssh_public_key)."
  type        = string

  validation {
    condition     = startswith(var.admin_ssh_public_key, "ssh-ed25519 ")
    error_message = "admin_ssh_public_key must be an Ed25519 key (ssh-ed25519 ...)."
  }
}

variable "identity_id" {
  description = "The user-assigned managed identity to attach."
  type        = string
}

variable "maintenance_configuration_id" {
  description = "Maintenance configuration that schedules patching."
  type        = string
}

variable "trusted_launch" {
  description = "Secure boot and vTPM. The size must support Trusted Launch."
  type        = bool
}

variable "os_disk_size_gb" {
  description = "OS disk size."
  type        = number
}

variable "os_disk_type" {
  description = "OS disk SKU, like Premium_LRS."
  type        = string
}

variable "tags" {
  description = "Tags for every resource. Ansible finds VMs by app and env."
  type        = map(string)
}

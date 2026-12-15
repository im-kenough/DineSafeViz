# Inputs for the network module.

variable "name" {
  description = "Name stem, like dsv-stg01-cac-001. Makes vnet-<name>, snet-<name>, and nsg-<name>."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the network."
  type        = string
}

variable "address_space" {
  description = "The VNet's range, like 10.20.0.0/16."
  type        = string
}

variable "subnet_prefix" {
  description = "The app subnet's range, inside address_space."
  type        = string
}

variable "ssh_source_ip" {
  description = "The one IPv4 address allowed to SSH in (your home IP)."
  type        = string

  validation {
    condition     = can(regex("^(\\d{1,3}\\.){3}\\d{1,3}$", var.ssh_source_ip))
    error_message = "ssh_source_ip must be one IPv4 address, with no /mask."
  }
}

variable "tags" {
  description = "Tags for every resource."
  type        = map(string)
}

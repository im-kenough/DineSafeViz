# Inputs for the key-vault module.

variable "name" {
  description = "Vault name, like kv-dsv-stg02."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the vault."
  type        = string
}

variable "tenant_id" {
  description = "Entra tenant ID."
  type        = string
}

variable "purge_protection_enabled" {
  description = "Off for stg, so destroy can purge the vault and the name is free again. On for prod."
  type        = bool
}

variable "soft_delete_retention_days" {
  description = "Days a deleted vault is kept (7 to 90). Can't change after creation."
  type        = number
}

variable "allowed_ip" {
  description = "The one public IPv4 address, with no /mask, the firewall allows (your home IP)."
  type        = string

  validation {
    condition     = can(regex("^(\\d{1,3}\\.){3}\\d{1,3}$", var.allowed_ip))
    error_message = "allowed_ip must be one IPv4 address, with no /mask."
  }
}

variable "allowed_subnet_ids" {
  description = "Subnets the firewall allows, through their Key Vault service endpoint."
  type        = list(string)
}

variable "secret_names" {
  description = "Secrets to create with a random value."
  type        = list(string)
}

variable "secret_versions" {
  description = "Raise a secret's number to write a new random value (rotate it). Missing names are version 1."
  type        = map(number)
  default     = {}
}

variable "secret_officers" {
  description = "Principals that get Key Vault Secrets Officer on the vault, by a fixed key."
  type = map(object({
    principal_id   = string
    principal_type = string
  }))
  default = {}
}

variable "secret_users" {
  description = "Principals that get Key Vault Secrets User on the vault, by a fixed key."
  type = map(object({
    principal_id   = string
    principal_type = string
  }))
  default = {}
}

variable "tags" {
  description = "Tags for the vault."
  type        = map(string)
}

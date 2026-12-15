# Inputs for the storage module.

variable "name" {
  description = "Storage account name, like stdsvstg02: 3 to 24 lowercase letters and digits, globally unique."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]{3,24}$", var.name))
    error_message = "name must be 3 to 24 lowercase letters and digits."
  }
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the account."
  type        = string
}

variable "container_name" {
  description = "The one blob container, the pipeline's raw zone."
  type        = string
}

variable "allowed_ip" {
  description = "The one public IPv4 address the firewall allows (your home IP)."
  type        = string
}

variable "allowed_subnet_ids" {
  description = "Subnets the firewall allows, through their Storage service endpoint."
  type        = list(string)
}

variable "old_version_days" {
  description = "Delete a blob's old versions this many days after they're made."
  type        = number
  default     = 30
}

variable "blob_contributors" {
  description = "Principals that get Storage Blob Data Contributor on the container."
  type = map(object({
    principal_id   = string
    principal_type = string
  }))
  default = {}
}

variable "blob_readers" {
  description = "Principals that get Storage Blob Data Reader on the container."
  type = map(object({
    principal_id   = string
    principal_type = string
  }))
  default = {}
}

variable "tags" {
  description = "Tags for the account."
  type        = map(string)
}

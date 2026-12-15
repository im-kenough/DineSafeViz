# Inputs for the cf-tunnel module.

variable "account_id" {
  description = "Cloudflare account ID."
  type        = string
}

variable "zone_id" {
  description = "Cloudflare zone ID of the hostname's domain."
  type        = string
}

variable "name" {
  description = "Tunnel name, like tunnel-dsv-stg02."
  type        = string
}

variable "hostname" {
  description = "Public hostname, like stg02.dinesafeviz.com."
  type        = string
}

variable "service" {
  description = "Where cloudflared sends the hostname's traffic, as cloudflared sees it."
  type        = string
  default     = "http://dsv-nginx:80"
}

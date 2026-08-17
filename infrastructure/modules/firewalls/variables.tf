variable "cluster_name" {
  type     = string
  nullable = false
}

variable "deployment_name" {
  type     = string
  nullable = false
}

variable "identity_tags" {
  type     = list(string)
  nullable = false
  validation {
    condition = length(var.identity_tags) == 2 && sort(distinct(var.identity_tags)) == sort([
      "nomad-cluster:${var.cluster_name}",
      "nomad-deployment:${var.deployment_name}",
    ])
    error_message = "identity_tags must be the exact logical-cluster and deployment identity pair."
  }
}

variable "management_ipv4_cidrs" {
  type     = list(string)
  nullable = false
  validation {
    condition     = try(length(var.management_ipv4_cidrs) > 0 && length(distinct(var.management_ipv4_cidrs)) <= 255 && alltrue([for cidr in var.management_ipv4_cidrs : cidr != null && can(cidrhost(cidr, 0)) && length(split(".", cidrhost(cidr, 0))) == 4 && split("/", cidr)[0] == cidrhost(cidr, 0) && tonumber(split("/", cidr)[1]) > 0]), false)
    error_message = "management_ipv4_cidrs must contain 1-255 distinct canonical IPv4 CIDRs and must not include /0."
  }
}

variable "vault_ipv4_cidrs" {
  type     = list(string)
  nullable = false
  validation {
    condition     = try(length(var.vault_ipv4_cidrs) > 0 && length(distinct(var.vault_ipv4_cidrs)) <= 255 && alltrue([for cidr in var.vault_ipv4_cidrs : cidr != null && can(cidrhost(cidr, 0)) && length(split(".", cidrhost(cidr, 0))) == 4 && split("/", cidr)[0] == cidrhost(cidr, 0) && tonumber(split("/", cidr)[1]) > 0]), false)
    error_message = "vault_ipv4_cidrs must contain 1-255 distinct canonical IPv4 CIDRs and must not include /0."
  }
}

variable "vpc_ipv4_cidr" {
  type     = string
  nullable = false
  validation {
    condition     = try(can(cidrhost(var.vpc_ipv4_cidr, 0)) && length(split(".", cidrhost(var.vpc_ipv4_cidr, 0))) == 4 && split("/", var.vpc_ipv4_cidr)[0] == cidrhost(var.vpc_ipv4_cidr, 0) && tonumber(split("/", var.vpc_ipv4_cidr)[1]) > 0, false)
    error_message = "vpc_ipv4_cidr must be a canonical IPv4 CIDR and must not include /0."
  }
}

variable "server_vpc_ipv4_cidrs" {
  type     = list(string)
  nullable = false
  validation {
    condition     = try(length(var.server_vpc_ipv4_cidrs) > 0 && length(distinct(var.server_vpc_ipv4_cidrs)) <= 255 && alltrue([for cidr in var.server_vpc_ipv4_cidrs : cidr != null && can(cidrhost(cidr, 0)) && length(split(".", cidrhost(cidr, 0))) == 4 && split("/", cidr)[0] == cidrhost(cidr, 0) && tonumber(split("/", cidr)[1]) == 32]), false)
    error_message = "server_vpc_ipv4_cidrs must contain 1-255 distinct canonical IPv4 /32 CIDRs."
  }
}

variable "general_client_vpc_ipv4_cidrs" {
  type     = list(string)
  nullable = false
  validation {
    condition     = try(length(distinct(var.general_client_vpc_ipv4_cidrs)) <= 1024 && alltrue([for cidr in var.general_client_vpc_ipv4_cidrs : cidr != null && can(cidrhost(cidr, 0)) && length(split(".", cidrhost(cidr, 0))) == 4 && split("/", cidr)[0] == cidrhost(cidr, 0) && tonumber(split("/", cidr)[1]) == 32]), false)
    error_message = "general_client_vpc_ipv4_cidrs must contain at most 1024 distinct canonical IPv4 /32 CIDRs."
  }
}

variable "nodebalancer_backend_source_cidr" {
  type     = string
  nullable = false
  validation {
    condition     = try(can(cidrhost(var.nodebalancer_backend_source_cidr, 0)) && length(split(".", cidrhost(var.nodebalancer_backend_source_cidr, 0))) == 4 && split("/", var.nodebalancer_backend_source_cidr)[0] == cidrhost(var.nodebalancer_backend_source_cidr, 0) && tonumber(split("/", var.nodebalancer_backend_source_cidr)[1]) > 0, false)
    error_message = "nodebalancer_backend_source_cidr must be a canonical IPv4 CIDR and must not include /0."
  }
}

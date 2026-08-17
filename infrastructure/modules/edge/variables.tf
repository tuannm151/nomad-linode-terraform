variable "cluster_name" {
  type     = string
  nullable = false
}

variable "deployment_name" {
  type     = string
  nullable = false
}

variable "region" {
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

variable "client_subnet_id" {
  type     = number
  nullable = false
  validation {
    condition     = try(floor(var.client_subnet_id) == var.client_subnet_id && var.client_subnet_id > 0, false)
    error_message = "client_subnet_id must be a positive integer."
  }
}

variable "general_nodes" {
  type = map(object({
    id           = number
    label        = string
    role         = string
    pool         = string
    instance_key = string
    subnet_id    = number
    vpc_ipv4     = string
    private_ipv4 = string
  }))
  nullable = false
  validation {
    condition = try(
      length(var.general_nodes) >= 2 && length(var.general_nodes) <= 5 &&
      toset(keys(var.general_nodes)) == toset([
        for index in range(length(var.general_nodes)) : "general-${index + 1}"
      ]) &&
      alltrue([for key, node in var.general_nodes :
        floor(node.id) == node.id && node.id > 0 &&
        node.label == "${var.deployment_name}-${key}" &&
        node.role == "client" && node.pool == "general" && node.instance_key == key &&
        floor(node.subnet_id) == node.subnet_id && node.subnet_id == var.client_subnet_id &&
        length(split(".", node.vpc_ipv4)) == 4 && cidrhost("${node.vpc_ipv4}/32", 0) == node.vpc_ipv4 &&
        length(split(".", node.private_ipv4)) == 4 && cidrhost("${node.private_ipv4}/32", 0) == node.private_ipv4
      ]),
      false,
    )
    error_message = "general_nodes must be two to five sequential general clients with typed IDs, the shared client subnet, and private VPC and Linode IPv4 addresses."
  }
}

variable "nodebalancer_backend_mode" {
  type     = string
  nullable = false
  validation {
    condition     = contains(["vpc", "private_ipv4"], var.nodebalancer_backend_mode)
    error_message = "nodebalancer_backend_mode must be either vpc or private_ipv4."
  }
}

variable "nodebalancer_backend_source_cidr" {
  type     = string
  nullable = false
  validation {
    condition = try(
      can(cidrhost(var.nodebalancer_backend_source_cidr, 0)) &&
      length(split(".", cidrhost(var.nodebalancer_backend_source_cidr, 0))) == 4 &&
      split("/", var.nodebalancer_backend_source_cidr)[0] == cidrhost(var.nodebalancer_backend_source_cidr, 0) &&
      tonumber(split("/", var.nodebalancer_backend_source_cidr)[1]) > 0,
      false,
    )
    error_message = "nodebalancer_backend_source_cidr must be a canonical IPv4 CIDR and must not include /0."
  }
}

variable "nodebalancer_vpc_ipv4_cidr" {
  type     = string
  nullable = true
  validation {
    condition = var.nodebalancer_backend_mode == "vpc" ? try(
      var.nodebalancer_vpc_ipv4_cidr != null &&
      can(cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0)) &&
      length(split(".", cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0))) == 4 &&
      split("/", var.nodebalancer_vpc_ipv4_cidr)[0] == cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0) &&
      tonumber(split("/", var.nodebalancer_vpc_ipv4_cidr)[1]) == 30 &&
      var.nodebalancer_backend_source_cidr == var.nodebalancer_vpc_ipv4_cidr,
      false,
      ) : (
      var.nodebalancer_vpc_ipv4_cidr == null &&
      var.nodebalancer_backend_source_cidr == "192.168.255.0/24"
    )
    error_message = "VPC mode requires the exact backend-source /30; private_ipv4 mode requires a null VPC range and the fixed 192.168.255.0/24 source."
  }
}

variable "dns_records" {
  type     = map(object({ zone_id = string, name = string }))
  nullable = false
  validation {
    condition = try(
      alltrue([for key, record in var.dns_records :
        trimspace(key) != "" && trimspace(record.zone_id) != "" && trimspace(record.name) != ""
      ]) &&
      length(distinct([for record in values(var.dns_records) :
        jsonencode([record.zone_id, lower(record.name)])
      ])) == length(var.dns_records),
      false,
    )
    error_message = "dns_records must use non-blank stable keys and unique zone/name pairs."
  }
}

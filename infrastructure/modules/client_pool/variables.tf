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

variable "authorized_keys" {
  type     = list(string)
  nullable = false
}

variable "firewall_id" {
  type     = number
  nullable = false

  validation {
    condition     = try(var.firewall_id != null && floor(var.firewall_id) == var.firewall_id && var.firewall_id > 0, false)
    error_message = "firewall_id must be a positive integer."
  }
}

variable "identity_tags" {
  type     = list(string)
  nullable = false

  validation {
    condition = length(var.identity_tags) == 2 && sort(distinct(var.identity_tags)) == sort([
      "nomad-cluster:${var.cluster_name}",
      "nomad-deployment:${var.deployment_name}",
    ])
    error_message = "identity_tags must contain exactly the logical cluster and deployment identity tags."
  }
}

variable "pool_name" {
  type     = string
  nullable = false

  validation {
    condition     = contains(["general", "worker"], var.pool_name)
    error_message = "pool_name must be general or worker."
  }
}

variable "client_nodes" {
  type = map(object({
    count         = number
    type          = string
    image         = string
    host_offset   = number
    label         = string
    role          = string
    pool          = string
    instance_key  = string
    subnet_id     = number
    vpc_ipv4      = string
    vpc_ipv4_cidr = string
  }))
  nullable = false

  validation {
    condition = try(
      alltrue([
        for key, node in var.client_nodes :
        can(regex("^${var.pool_name}-[1-9][0-9]*$", key)) &&
        node.count == length(var.client_nodes) &&
        node.type == (var.pool_name == "general" ? "g6-dedicated-4" : "g6-dedicated-8") &&
        node.image == "linode/ubuntu24.04" &&
        node.label == "${var.deployment_name}-${key}" &&
        node.role == "client" && node.pool == var.pool_name && node.instance_key == key &&
        node.subnet_id != null && floor(node.subnet_id) == node.subnet_id && node.subnet_id > 0 &&
        node.vpc_ipv4 == cidrhost(node.vpc_ipv4_cidr, 0) &&
        tonumber(split("/", node.vpc_ipv4_cidr)[1]) == 32
      ]),
      false,
    )
    error_message = "client_nodes must be the selected general or worker Ubuntu 24.04 client topology with stable pool keys and fixed VPC /32 addresses."
  }
}

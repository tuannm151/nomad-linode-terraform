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
}

variable "identity_tags" {
  type     = list(string)
  nullable = false

  validation {
    condition = sort(distinct(var.identity_tags)) == sort([
      "nomad-cluster:${var.cluster_name}",
      "nomad-deployment:${var.deployment_name}",
    ])
    error_message = "identity_tags must be the exact logical-cluster and deployment identity pair."
  }
}

variable "server_nodes" {
  type = map(object({
    count           = number
    type            = string
    image           = string
    host_offset     = number
    data_volume_gib = number
    label           = string
    role            = string
    pool            = string
    instance_key    = string
    subnet_id       = number
    vpc_ipv4        = string
    vpc_ipv4_cidr   = string
  }))
  nullable = false

  validation {
    condition = try(
      toset(keys(var.server_nodes)) == toset(["server-1", "server-2", "server-3"]) &&
      alltrue([for key, node in var.server_nodes :
        node.count == 3 &&
        node.type == "g6-standard-2" &&
        node.image == "linode/ubuntu24.04" &&
        node.data_volume_gib >= 50 && floor(node.data_volume_gib) == node.data_volume_gib &&
        node.label == "${var.deployment_name}-${key}" &&
        node.role == "server" && node.pool == "server" && node.instance_key == key &&
        node.subnet_id > 0 &&
        node.vpc_ipv4 == cidrhost(node.vpc_ipv4_cidr, 0) &&
        tonumber(split("/", node.vpc_ipv4_cidr)[1]) == 32
      ]),
      false,
    )
    error_message = "server_nodes must be the three validated server-1 through server-3 Ubuntu 24.04 g6-standard-2 topology objects with fixed VPC /32 addresses and integer data volumes of at least 50 GiB."
  }
}

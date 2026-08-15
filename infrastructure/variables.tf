variable "cluster_name" {
  type     = string
  nullable = false

  validation {
    condition = (
      can(regex("^[a-z](?:[a-z0-9-]{0,16}[a-z0-9])?$", var.cluster_name)) &&
      !strcontains(var.cluster_name, "--")
    )
    error_message = "cluster_name must be 1-18 lowercase letters, digits, or single hyphens, start with a letter, and end alphanumeric."
  }
}

variable "deployment_name" {
  type     = string
  nullable = false

  validation {
    condition = (
      can(regex("^[a-z](?:[a-z0-9-]{0,16}[a-z0-9])?$", var.deployment_name)) &&
      !strcontains(var.deployment_name, "--")
    )
    error_message = "deployment_name must be 1-18 lowercase letters, digits, or single hyphens, start with a letter, and end alphanumeric."
  }

  validation {
    condition = alltrue([
      length("${var.deployment_name}-server-3-data") <= 32,
      length("${var.deployment_name}-server-fw") <= 32,
      length("${var.deployment_name}-general-fw") <= 32,
      length("${var.deployment_name}-worker-fw") <= 32,
      length("${var.deployment_name}-edge-fw") <= 32,
      length("${var.deployment_name}-ingress") <= 32,
    ])
    error_message = "deployment_name makes one or more derived provider labels exceed 32 characters."
  }
}

variable "region" {
  type     = string
  nullable = false

  validation {
    condition     = can(regex("^[a-z0-9]+(?:-[a-z0-9]+)+$", var.region))
    error_message = "region must be a lowercase provider region slug such as us-ord."
  }
}

variable "authorized_keys" {
  type     = list(string)
  nullable = false

  validation {
    condition = try(
      length(var.authorized_keys) > 0 &&
      alltrue([
        for key in var.authorized_keys :
        try(key != null && trimspace(key) != "", false)
      ]) &&
      length(distinct(var.authorized_keys)) == length(var.authorized_keys),
      false
    )
    error_message = "authorized_keys must be non-empty and contain unique, non-blank SSH public keys."
  }
}

variable "management_ipv4_cidrs" {
  type     = list(string)
  nullable = false

  validation {
    condition = try(
      length(var.management_ipv4_cidrs) > 0 &&
      length(distinct(var.management_ipv4_cidrs)) <= 255 &&
      alltrue([
        for cidr in var.management_ipv4_cidrs :
        try(
          cidr != null &&
          can(cidrhost(cidr, 0)) &&
          length(split(".", cidrhost(cidr, 0))) == 4 &&
          split("/", cidr)[0] == cidrhost(cidr, 0) &&
          tonumber(split("/", cidr)[1]) > 0,
          false
        )
      ]),
      false
    )
    error_message = "management_ipv4_cidrs must contain 1-255 distinct canonical IPv4 CIDRs and must not include /0."
  }
}

variable "vault_ipv4_cidrs" {
  type     = list(string)
  nullable = false

  validation {
    condition = try(
      length(var.vault_ipv4_cidrs) > 0 &&
      length(distinct(var.vault_ipv4_cidrs)) <= 255 &&
      alltrue([
        for cidr in var.vault_ipv4_cidrs :
        try(
          cidr != null &&
          can(cidrhost(cidr, 0)) &&
          length(split(".", cidrhost(cidr, 0))) == 4 &&
          split("/", cidr)[0] == cidrhost(cidr, 0) &&
          tonumber(split("/", cidr)[1]) > 0,
          false
        )
      ]),
      false
    )
    error_message = "vault_ipv4_cidrs must contain 1-255 distinct canonical IPv4 CIDRs and must not include /0."
  }
}

variable "vpc_cidr" {
  type     = string
  nullable = false

  validation {
    condition = try(
      can(cidrhost(var.vpc_cidr, 0)) &&
      length(split(".", cidrhost(var.vpc_cidr, 0))) == 4 &&
      split("/", var.vpc_cidr)[0] == cidrhost(var.vpc_cidr, 0),
      false
    )
    error_message = "vpc_cidr must be a canonical IPv4 network CIDR."
  }

  validation {
    condition = try(
      (
        167772160 <= sum([for position, octet in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(octet) * pow(256, 3 - position)]) &&
        sum([for position, octet in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(octet) * pow(256, 3 - position)]) <= 184549375
      ) ||
      (
        2886729728 <= sum([for position, octet in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(octet) * pow(256, 3 - position)]) &&
        sum([for position, octet in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(octet) * pow(256, 3 - position)]) <= 2887778303
      ) ||
      (
        3232235520 <= sum([for position, octet in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(octet) * pow(256, 3 - position)]) &&
        sum([for position, octet in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(octet) * pow(256, 3 - position)]) <= 3232301055
      ),
      false
    )
    error_message = "vpc_cidr must fit wholly within one RFC1918 private IPv4 range."
  }
}

variable "server_subnet_cidr" {
  type     = string
  nullable = false

  validation {
    condition = try(
      can(cidrhost(var.server_subnet_cidr, 0)) &&
      length(split(".", cidrhost(var.server_subnet_cidr, 0))) == 4 &&
      split("/", var.server_subnet_cidr)[0] == cidrhost(var.server_subnet_cidr, 0),
      false
    )
    error_message = "server_subnet_cidr must be a canonical IPv4 network CIDR."
  }

  validation {
    condition = (
      !try(
        can(cidrhost(var.vpc_cidr, 0)) &&
        length(split(".", cidrhost(var.vpc_cidr, 0))) == 4 &&
        split("/", var.vpc_cidr)[0] == cidrhost(var.vpc_cidr, 0) &&
        (
          (167772160 <= sum([for p, o in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) && sum([for p, o in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) <= 184549375) ||
          (2886729728 <= sum([for p, o in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) && sum([for p, o in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) <= 2887778303) ||
          (3232235520 <= sum([for p, o in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) && sum([for p, o in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) <= 3232301055)
        ),
        false
      ) ||
      !try(
        can(cidrhost(var.server_subnet_cidr, 0)) &&
        length(split(".", cidrhost(var.server_subnet_cidr, 0))) == 4 &&
        split("/", var.server_subnet_cidr)[0] == cidrhost(var.server_subnet_cidr, 0),
        false
      ) ||
      try(
        sum([for p, o in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) <= sum([for p, o in split(".", cidrhost(var.server_subnet_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) &&
        sum([for p, o in split(".", cidrhost(var.server_subnet_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) <= sum([for p, o in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]),
        false
      )
    )
    error_message = "server_subnet_cidr must be contained by vpc_cidr."
  }
}

variable "client_subnet_cidr" {
  type     = string
  nullable = false

  validation {
    condition = try(
      can(cidrhost(var.client_subnet_cidr, 0)) &&
      length(split(".", cidrhost(var.client_subnet_cidr, 0))) == 4 &&
      split("/", var.client_subnet_cidr)[0] == cidrhost(var.client_subnet_cidr, 0),
      false
    )
    error_message = "client_subnet_cidr must be a canonical IPv4 network CIDR."
  }

  validation {
    condition = (
      !try(
        can(cidrhost(var.vpc_cidr, 0)) &&
        length(split(".", cidrhost(var.vpc_cidr, 0))) == 4 &&
        split("/", var.vpc_cidr)[0] == cidrhost(var.vpc_cidr, 0) &&
        (
          (167772160 <= sum([for p, o in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) && sum([for p, o in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) <= 184549375) ||
          (2886729728 <= sum([for p, o in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) && sum([for p, o in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) <= 2887778303) ||
          (3232235520 <= sum([for p, o in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) && sum([for p, o in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) <= 3232301055)
        ),
        false
      ) ||
      !try(
        can(cidrhost(var.client_subnet_cidr, 0)) &&
        length(split(".", cidrhost(var.client_subnet_cidr, 0))) == 4 &&
        split("/", var.client_subnet_cidr)[0] == cidrhost(var.client_subnet_cidr, 0),
        false
      ) ||
      try(
        sum([for p, o in split(".", cidrhost(var.vpc_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) <= sum([for p, o in split(".", cidrhost(var.client_subnet_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) &&
        sum([for p, o in split(".", cidrhost(var.client_subnet_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) <= sum([for p, o in split(".", cidrhost(var.vpc_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]),
        false
      )
    )
    error_message = "client_subnet_cidr must be contained by vpc_cidr."
  }

  validation {
    condition = (
      !try(can(cidrhost(var.server_subnet_cidr, 0)) && length(split(".", cidrhost(var.server_subnet_cidr, 0))) == 4 && split("/", var.server_subnet_cidr)[0] == cidrhost(var.server_subnet_cidr, 0), false) ||
      !try(can(cidrhost(var.client_subnet_cidr, 0)) && length(split(".", cidrhost(var.client_subnet_cidr, 0))) == 4 && split("/", var.client_subnet_cidr)[0] == cidrhost(var.client_subnet_cidr, 0), false) ||
      try(
        sum([for p, o in split(".", cidrhost(var.server_subnet_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) < sum([for p, o in split(".", cidrhost(var.client_subnet_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) ||
        sum([for p, o in split(".", cidrhost(var.client_subnet_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) < sum([for p, o in split(".", cidrhost(var.server_subnet_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]),
        false
      )
    )
    error_message = "client_subnet_cidr must not overlap server_subnet_cidr."
  }
}

variable "nodebalancer_vpc_ipv4_cidr" {
  type     = string
  nullable = true

  validation {
    condition = (
      !contains(["vpc", "private_ipv4"], var.nodebalancer_backend_mode) ? true :
      var.nodebalancer_backend_mode == "vpc" ?
      (
        !try(
          can(cidrhost(var.client_subnet_cidr, 0)) &&
          length(split(".", cidrhost(var.client_subnet_cidr, 0))) == 4 &&
          split("/", var.client_subnet_cidr)[0] == cidrhost(var.client_subnet_cidr, 0),
          false
        ) ||
        try(
          var.nodebalancer_vpc_ipv4_cidr != null &&
          can(cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0)) &&
          length(split(".", cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0))) == 4 &&
          split("/", var.nodebalancer_vpc_ipv4_cidr)[0] == cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0) &&
          tonumber(split("/", var.nodebalancer_vpc_ipv4_cidr)[1]) == 30 &&
          sum([for p, o in split(".", cidrhost(var.client_subnet_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) <= sum([for p, o in split(".", cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) &&
          sum([for p, o in split(".", cidrhost(var.nodebalancer_vpc_ipv4_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) <= sum([for p, o in split(".", cidrhost(var.client_subnet_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]),
          false
        )
      ) :
      var.nodebalancer_vpc_ipv4_cidr == null
    )
    error_message = "nodebalancer_vpc_ipv4_cidr must be a canonical client-subnet /30 in VPC mode and null in private_ipv4 mode."
  }
}

variable "server_pool" {
  type = object({
    count           = number
    type            = string
    image           = string
    host_offset     = number
    data_volume_gib = number
  })
  nullable = false

  validation {
    condition = try(
      var.server_pool.count != null &&
      floor(var.server_pool.count) == var.server_pool.count &&
      var.server_pool.count == 3 &&
      var.server_pool.type != null &&
      var.server_pool.type == "g6-standard-2" &&
      var.server_pool.image != null &&
      var.server_pool.image == "linode/ubuntu24.04" &&
      var.server_pool.host_offset != null &&
      floor(var.server_pool.host_offset) == var.server_pool.host_offset &&
      var.server_pool.host_offset >= 1 &&
      var.server_pool.data_volume_gib != null &&
      floor(var.server_pool.data_volume_gib) == var.server_pool.data_volume_gib &&
      var.server_pool.data_volume_gib >= 50,
      false
    )
    error_message = "server_pool must define exactly three g6-standard-2 Ubuntu 24.04 servers with an integer positive offset and at least 50 GiB of data."
  }

  validation {
    condition = (
      !try(
        var.server_pool.count != null &&
        floor(var.server_pool.count) == var.server_pool.count &&
        var.server_pool.count == 3 &&
        var.server_pool.host_offset != null &&
        floor(var.server_pool.host_offset) == var.server_pool.host_offset &&
        var.server_pool.host_offset >= 1,
        false
      ) ||
      !try(
        can(cidrhost(var.server_subnet_cidr, 0)) &&
        length(split(".", cidrhost(var.server_subnet_cidr, 0))) == 4 &&
        split("/", var.server_subnet_cidr)[0] == cidrhost(var.server_subnet_cidr, 0),
        false
      ) ||
      try(
        can(cidrhost(var.server_subnet_cidr, var.server_pool.host_offset + var.server_pool.count - 1)) &&
        cidrhost(var.server_subnet_cidr, var.server_pool.host_offset + var.server_pool.count - 1) != cidrhost(var.server_subnet_cidr, -1),
        false
      )
    )
    error_message = "server_pool offsets must remain representable and must not use the subnet final address."
  }
}

variable "client_pools" {
  type = map(object({
    count       = number
    type        = string
    image       = string
    host_offset = number
  }))
  nullable = false

  validation {
    condition = try(
      toset(keys(var.client_pools)) == toset(["general", "worker"]) &&
      alltrue([
        for pool_name, pool in var.client_pools :
        pool.count != null &&
        floor(pool.count) == pool.count &&
        pool.count >= 0 &&
        pool.count <= 1024 &&
        pool.type != null &&
        pool.image != null &&
        pool.image == "linode/ubuntu24.04" &&
        pool.host_offset != null &&
        floor(pool.host_offset) == pool.host_offset &&
        pool.host_offset >= 1
      ]) &&
      var.client_pools["general"].type == "g6-dedicated-4" &&
      var.client_pools["worker"].type == "g6-dedicated-8",
      false
    )
    error_message = "client_pools must contain exactly valid general and worker pools with the required shapes, images, types, counts, and offsets."
  }

  validation {
    condition = (
      !try(
        toset(keys(var.client_pools)) == toset(["general", "worker"]) &&
        alltrue([
          for pool_name, pool in var.client_pools :
          pool.count != null &&
          floor(pool.count) == pool.count &&
          pool.count >= 0 &&
          pool.count <= 1024 &&
          pool.type != null &&
          pool.image != null &&
          pool.image == "linode/ubuntu24.04" &&
          pool.host_offset != null &&
          floor(pool.host_offset) == pool.host_offset &&
          pool.host_offset >= 1
        ]) &&
        var.client_pools["general"].type == "g6-dedicated-4" &&
        var.client_pools["worker"].type == "g6-dedicated-8",
        false
      ) ||
      try(
        var.recovery_only ? (
          var.client_pools["general"].count == 0 &&
          var.client_pools["worker"].count == 0
        ) : var.client_pools["general"].count >= 2,
        false
      )
    )
    error_message = "Production requires at least two general clients; recovery requires both client pools to be empty."
  }

  validation {
    condition = (
      !try(
        toset(keys(var.client_pools)) == toset(["general", "worker"]) &&
        alltrue([
          for pool_name, pool in var.client_pools :
          pool.count != null &&
          floor(pool.count) == pool.count &&
          pool.count >= 0 &&
          pool.count <= 1024 &&
          pool.type != null &&
          pool.image != null &&
          pool.image == "linode/ubuntu24.04" &&
          pool.host_offset != null &&
          floor(pool.host_offset) == pool.host_offset &&
          pool.host_offset >= 1
        ]) &&
        var.client_pools["general"].type == "g6-dedicated-4" &&
        var.client_pools["worker"].type == "g6-dedicated-8",
        false
      ) ||
      !try(
        can(cidrhost(var.client_subnet_cidr, 0)) &&
        length(split(".", cidrhost(var.client_subnet_cidr, 0))) == 4 &&
        split("/", var.client_subnet_cidr)[0] == cidrhost(var.client_subnet_cidr, 0),
        false
      ) ||
      try(
        alltrue([
          for pool_name, pool in var.client_pools :
          pool.count == 0 ? true : (
            can(cidrhost(var.client_subnet_cidr, pool.host_offset + pool.count - 1)) &&
            cidrhost(var.client_subnet_cidr, pool.host_offset + pool.count - 1) != cidrhost(var.client_subnet_cidr, -1)
          )
        ]),
        false
      )
    )
    error_message = "Every non-empty client pool must remain representable and must not use the subnet final address."
  }

  validation {
    condition = (
      !try(
        toset(keys(var.client_pools)) == toset(["general", "worker"]) &&
        alltrue([
          for pool_name, pool in var.client_pools :
          pool.count != null &&
          floor(pool.count) == pool.count &&
          pool.count >= 0 &&
          pool.count <= 1024 &&
          pool.type != null &&
          pool.image != null &&
          pool.image == "linode/ubuntu24.04" &&
          pool.host_offset != null &&
          floor(pool.host_offset) == pool.host_offset &&
          pool.host_offset >= 1
        ]) &&
        var.client_pools["general"].type == "g6-dedicated-4" &&
        var.client_pools["worker"].type == "g6-dedicated-8",
        false
      ) ||
      !try(
        can(cidrhost(var.client_subnet_cidr, 0)) &&
        length(split(".", cidrhost(var.client_subnet_cidr, 0))) == 4 &&
        split("/", var.client_subnet_cidr)[0] == cidrhost(var.client_subnet_cidr, 0),
        false
      ) ||
      try(
        length(concat(
          [
            for index in try(range(var.client_pools["general"].count), []) :
            cidrhost(var.client_subnet_cidr, var.client_pools["general"].host_offset + index)
          ],
          [
            for index in try(range(var.client_pools["worker"].count), []) :
            cidrhost(var.client_subnet_cidr, var.client_pools["worker"].host_offset + index)
          ]
          )) == length(distinct(concat(
            [
              for index in try(range(var.client_pools["general"].count), []) :
              cidrhost(var.client_subnet_cidr, var.client_pools["general"].host_offset + index)
            ],
            [
              for index in try(range(var.client_pools["worker"].count), []) :
              cidrhost(var.client_subnet_cidr, var.client_pools["worker"].host_offset + index)
            ]
        ))),
        false
      )
    )
    error_message = "Generated client IPv4 addresses must be unique across general and worker pools."
  }

  validation {
    condition = (
      !try(
        var.nodebalancer_backend_mode == "vpc" &&
        var.nodebalancer_vpc_ipv4_cidr != null &&
        can(cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0)) &&
        length(split(".", cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0))) == 4 &&
        split("/", var.nodebalancer_vpc_ipv4_cidr)[0] == cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0) &&
        tonumber(split("/", var.nodebalancer_vpc_ipv4_cidr)[1]) == 30 &&
        can(cidrhost(var.client_subnet_cidr, 0)) &&
        length(split(".", cidrhost(var.client_subnet_cidr, 0))) == 4 &&
        split("/", var.client_subnet_cidr)[0] == cidrhost(var.client_subnet_cidr, 0) &&
        sum([for p, o in split(".", cidrhost(var.client_subnet_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) <= sum([for p, o in split(".", cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) &&
        sum([for p, o in split(".", cidrhost(var.nodebalancer_vpc_ipv4_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]) <= sum([for p, o in split(".", cidrhost(var.client_subnet_cidr, -1)) : tonumber(o) * pow(256, 3 - p)]),
        false
      ) ||
      try(alltrue(flatten([
        for pool_name, pool in var.client_pools : [
          for index in try(range(pool.count), []) :
          sum([for p, o in split(".", cidrhost(var.client_subnet_cidr, pool.host_offset + index)) : tonumber(o) * pow(256, 3 - p)]) < sum([for p, o in split(".", cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0)) : tonumber(o) * pow(256, 3 - p)]) ||
          sum([for p, o in split(".", cidrhost(var.client_subnet_cidr, pool.host_offset + index)) : tonumber(o) * pow(256, 3 - p)]) > sum([for p, o in split(".", cidrhost(var.nodebalancer_vpc_ipv4_cidr, -1)) : tonumber(o) * pow(256, 3 - p)])
        ]
      ])), false)
    )
    error_message = "Generated client IPv4 addresses must remain outside the NodeBalancer VPC /30."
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

variable "dns_records" {
  type = map(object({
    zone_id = string
    name    = string
  }))
  default  = {}
  nullable = false

  validation {
    condition = try(
      alltrue([
        for record_key, record in var.dns_records :
        try(
          record != null &&
          record.zone_id != null &&
          trimspace(record.zone_id) != "" &&
          record.name != null &&
          trimspace(record.name) != "",
          false
        )
      ]),
      false
    )
    error_message = "Every dns_records value must have non-blank zone_id and name fields."
  }
}

variable "recovery_only" {
  type     = bool
  default  = false
  nullable = false

  validation {
    condition = (
      !var.recovery_only ? true :
      !try(
        var.server_pool.count != null &&
        floor(var.server_pool.count) == var.server_pool.count &&
        var.server_pool.count == 3 &&
        var.server_pool.type != null &&
        var.server_pool.type == "g6-standard-2" &&
        var.server_pool.image != null &&
        var.server_pool.image == "linode/ubuntu24.04" &&
        var.server_pool.host_offset != null &&
        floor(var.server_pool.host_offset) == var.server_pool.host_offset &&
        var.server_pool.host_offset >= 1 &&
        var.server_pool.data_volume_gib != null &&
        floor(var.server_pool.data_volume_gib) == var.server_pool.data_volume_gib &&
        var.server_pool.data_volume_gib >= 50,
        false
      ) ? true :
      try(
        var.server_pool.count == 3 &&
        length(var.dns_records) == 0,
        false
      )
    )
    error_message = "Recovery deployments require three servers and no DNS records."
  }
}

variable "linode_api_version" {
  type     = string
  nullable = false

  validation {
    condition     = contains(["v4", "v4beta"], var.linode_api_version)
    error_message = "linode_api_version must be either v4 or v4beta."
  }

  validation {
    condition = try(
      !contains(["vpc", "private_ipv4"], var.nodebalancer_backend_mode) ||
      var.nodebalancer_backend_mode != "vpc" ||
      var.linode_api_version == "v4beta",
      false
    )
    error_message = "VPC NodeBalancer backends require linode_api_version v4beta."
  }
}

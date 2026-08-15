locals {
  identity_tags = sort([
    "nomad-cluster:${var.cluster_name}",
    "nomad-deployment:${var.deployment_name}",
  ])

  nodebalancer_private_source_cidr = "192.168.255.0/24"

  nodebalancer_backend_source_cidr = (
    var.nodebalancer_backend_mode == "vpc" ?
    try(
      var.nodebalancer_vpc_ipv4_cidr != null &&
      can(cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0)) ?
      var.nodebalancer_vpc_ipv4_cidr :
      local.nodebalancer_private_source_cidr,
      local.nodebalancer_private_source_cidr,
    ) :
    local.nodebalancer_private_source_cidr
  )

  derived_label_contract = {
    server_volume    = { value = "${var.deployment_name}-server-3-data", max = 32 }
    server_firewall  = { value = "${var.deployment_name}-server-fw", max = 32 }
    general_firewall = { value = "${var.deployment_name}-general-fw", max = 32 }
    worker_firewall  = { value = "${var.deployment_name}-worker-fw", max = 32 }
    edge_firewall    = { value = "${var.deployment_name}-edge-fw", max = 32 }
    nodebalancer     = { value = "${var.deployment_name}-ingress", max = 32 }
  }

  server_nodes = {
    for index in try(range(var.server_pool.count), []) :
    "server-${index + 1}" => merge(var.server_pool, {
      label         = "${var.deployment_name}-server-${index + 1}"
      role          = "server"
      pool          = "server"
      instance_key  = "server-${index + 1}"
      subnet_id     = module.fabric.subnets.server.id
      vpc_ipv4      = try(cidrhost(var.server_subnet_cidr, var.server_pool.host_offset + index), null)
      vpc_ipv4_cidr = try("${cidrhost(var.server_subnet_cidr, var.server_pool.host_offset + index)}/32", null)
    })
  }

  client_nodes = merge([
    for pool_name in sort(keys(var.client_pools)) : {
      for index in try(range(var.client_pools[pool_name].count), []) :
      "${pool_name}-${index + 1}" => merge(var.client_pools[pool_name], {
        label         = "${var.deployment_name}-${pool_name}-${index + 1}"
        role          = "client"
        pool          = pool_name
        instance_key  = "${pool_name}-${index + 1}"
        subnet_id     = module.fabric.subnets.client.id
        vpc_ipv4      = try(cidrhost(var.client_subnet_cidr, var.client_pools[pool_name].host_offset + index), null)
        vpc_ipv4_cidr = try("${cidrhost(var.client_subnet_cidr, var.client_pools[pool_name].host_offset + index)}/32", null)
      })
    }
  ]...)

  server_vpc_ipv4_cidrs = sort(distinct(compact([
    for node_key in sort(keys(local.server_nodes)) :
    try(local.server_nodes[node_key].vpc_ipv4_cidr, null)
  ])))

  general_client_vpc_ipv4_cidrs = sort(distinct(compact([
    for node_key in sort(keys(local.client_nodes)) :
    try(local.client_nodes[node_key].vpc_ipv4_cidr, null)
    if try(local.client_nodes[node_key].pool == "general", false)
  ])))
}

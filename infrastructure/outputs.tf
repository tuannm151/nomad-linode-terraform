output "cluster" {
  value = {
    cluster_name                     = var.cluster_name
    deployment_name                  = var.deployment_name
    region                           = var.region
    recovery_only                    = var.recovery_only
    identity_tags                    = local.identity_tags
    vpc                              = module.fabric.vpc
    subnets                          = module.fabric.subnets
    nodebalancer_backend_mode        = var.nodebalancer_backend_mode
    nodebalancer_backend_source_cidr = local.nodebalancer_backend_source_cidr
    edge = {
      cloudflare_trust = {
        ipv4_cidrs = coalesce(
          try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null),
          tolist([]),
        )
        ipv6_cidrs = coalesce(
          try(one(values(module.edge)).cloudflare_trust.ipv6_cidrs, null),
          tolist([]),
        )
      }
      listener_endpoints = coalesce(
        try(one(values(module.edge)).listener_endpoints, null),
        tomap({}),
      )
      backend_endpoints = coalesce(
        try(one(values(module.edge)).backend_endpoints, null),
        tomap({}),
      )
    }
  }
}

output "nodes" {
  value = merge(
    module.server_pool.server_nodes,
    {
      for key, node in module.client_pools["general"].client_nodes : key => merge(node, {
        ingress_bind_ip = var.nodebalancer_backend_mode == "vpc" ? node.vpc_ipv4 : node.private_ipv4
      })
    },
    module.client_pools["worker"].client_nodes,
  )
}

output "nodebalancer" {
  value = {
    present = length(module.edge) == 1
    value   = try(one(values(module.edge)).nodebalancer, null)
  }
}

output "dns_records" {
  value = coalesce(
    try(one(values(module.edge)).dns_records, null),
    tomap({}),
  )
}

output "firewall_ids" {
  value = {
    server  = module.firewalls.firewall_ids.server
    general = module.firewalls.firewall_ids.general
    worker  = module.firewalls.firewall_ids.worker
    edge    = try(one(values(module.edge)).nodebalancer.firewall_id, null)
  }
}

output "placement_group_ids" {
  value = {
    server  = module.server_pool.placement_group.id
    general = module.client_pools["general"].placement_group.id
    worker  = module.client_pools["worker"].placement_group.id
  }
}

output "ansible_inventory" {
  value = {
    all = {
      vars = {
        cluster_name                     = var.cluster_name
        deployment_name                  = var.deployment_name
        region                           = var.region
        recovery_only                    = var.recovery_only
        vpc_cidr                         = var.vpc_cidr
        server_subnet_cidr               = var.server_subnet_cidr
        client_subnet_cidr               = var.client_subnet_cidr
        management_ipv4_cidrs            = var.management_ipv4_cidrs
        vault_ipv4_cidrs                 = var.vault_ipv4_cidrs
        nodebalancer_backend_mode        = var.nodebalancer_backend_mode
        nodebalancer_backend_source_cidr = local.nodebalancer_backend_source_cidr
        nodebalancer_vpc_ipv4_cidr       = var.nodebalancer_vpc_ipv4_cidr

        cloudflare_ipv4_cidrs = coalesce(
          try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null),
          tolist([]),
        )
        cloudflare_ipv6_cidrs = coalesce(
          try(one(values(module.edge)).cloudflare_trust.ipv6_cidrs, null),
          tolist([]),
        )
      }
      children = {
        nomad_servers = {
          hosts = {
            for key, node in module.server_pool.server_nodes : key => {
              ansible_host    = node.vpc_ipv4
              node_private_ip = node.vpc_ipv4
              linode_id       = node.id
              linode_label    = node.label
              instance_key    = node.instance_key
              nomad_role      = node.role
              nomad_pool      = node.pool
              data_volume     = node.volume
            }
          }
        }
        nomad_clients = {
          children = {
            general = {
              hosts = {
                for key, node in module.client_pools["general"].client_nodes : key => {
                  ansible_host    = node.vpc_ipv4
                  node_private_ip = node.vpc_ipv4
                  linode_id       = node.id
                  linode_label    = node.label
                  instance_key    = node.instance_key
                  nomad_role      = node.role
                  nomad_pool      = node.pool
                  ingress_bind_ip = var.nodebalancer_backend_mode == "vpc" ? node.vpc_ipv4 : node.private_ipv4
                }
              }
            }
            worker = {
              hosts = {
                for key, node in module.client_pools["worker"].client_nodes : key => {
                  ansible_host    = node.vpc_ipv4
                  node_private_ip = node.vpc_ipv4
                  linode_id       = node.id
                  linode_label    = node.label
                  instance_key    = node.instance_key
                  nomad_role      = node.role
                  nomad_pool      = node.pool
                }
              }
            }
          }
        }
      }
    }
  }
}

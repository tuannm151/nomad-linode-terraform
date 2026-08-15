output "identity_tags" {
  value = local.identity_tags
}

output "placement_group" {
  value = {
    id                     = tonumber(linode_placement_group.pool.id)
    label                  = linode_placement_group.pool.label
    region                 = var.region
    placement_group_type   = "anti_affinity:local"
    placement_group_policy = "strict"
    cluster_name           = var.cluster_name
    deployment_name        = var.deployment_name
    pool                   = var.pool_name
  }
}

output "client_nodes" {
  value = {
    for key, node in var.client_nodes : key => {
      id           = tonumber(linode_instance.client[key].id)
      label        = linode_instance.client[key].label
      role         = node.role
      pool         = node.pool
      instance_key = node.instance_key
      subnet_id    = node.subnet_id
      vpc_ipv4     = node.vpc_ipv4
      private_ipv4 = linode_instance.client[key].private_ip_address
    }
  }
}

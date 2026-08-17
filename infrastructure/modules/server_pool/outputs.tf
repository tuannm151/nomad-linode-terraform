output "identity_tags" {
  value = local.identity_tags
}

output "placement_group" {
  value = {
    id                     = tonumber(linode_placement_group.server.id)
    label                  = linode_placement_group.server.label
    region                 = var.region
    placement_group_type   = "anti_affinity:local"
    placement_group_policy = "strict"
    cluster_name           = var.cluster_name
    deployment_name        = var.deployment_name
  }
}

output "server_nodes" {
  value = {
    for key, node in var.server_nodes : key => {
      id           = tonumber(linode_instance.server[key].id)
      label        = linode_instance.server[key].label
      role         = node.role
      pool         = node.pool
      instance_key = node.instance_key
      vpc_ipv4     = node.vpc_ipv4
      private_ipv4 = linode_instance.server[key].private_ip_address
      volume = {
        id                   = tonumber(linode_volume.server_data[key].id)
        label                = linode_volume.server_data[key].label
        size                 = linode_volume.server_data[key].size
        encryption           = linode_volume.server_data[key].encryption
        attached_instance_id = linode_volume.server_data[key].linode_id
      }
    }
  }
}

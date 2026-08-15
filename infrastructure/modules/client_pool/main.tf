resource "linode_placement_group" "pool" {
  label                  = "${var.deployment_name}-${var.pool_name}"
  region                 = var.region
  placement_group_type   = "anti_affinity:local"
  placement_group_policy = "strict"
}

resource "linode_instance" "client" {
  for_each = var.client_nodes

  label                = each.value.label
  region               = var.region
  type                 = each.value.type
  image                = each.value.image
  authorized_keys      = var.authorized_keys
  tags                 = local.identity_tags
  firewall_id          = var.firewall_id
  private_ip           = true
  interface_generation = "legacy_config"

  interface {
    purpose = "public"
  }
  interface {
    purpose   = "vpc"
    subnet_id = each.value.subnet_id
    ipv4 { vpc = each.value.vpc_ipv4 }
  }
  placement_group {
    id = tonumber(linode_placement_group.pool.id)
  }
}

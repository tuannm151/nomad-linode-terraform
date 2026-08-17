resource "linode_placement_group" "server" {
  label                  = "${var.deployment_name}-server"
  region                 = var.region
  placement_group_type   = "anti_affinity:local"
  placement_group_policy = "strict"
}

resource "linode_instance" "server" {
  for_each = var.server_nodes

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

    ipv4 {
      vpc = each.value.vpc_ipv4
    }
  }

  placement_group {
    id = tonumber(linode_placement_group.server.id)
  }
}

resource "linode_volume" "server_data" {
  for_each = var.server_nodes

  label      = "${var.deployment_name}-${each.key}-data"
  region     = var.region
  size       = each.value.data_volume_gib
  linode_id  = tonumber(linode_instance.server[each.key].id)
  tags       = local.identity_tags
  encryption = "enabled"
}

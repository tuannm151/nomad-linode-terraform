data "linode_region" "selected" {
  id = var.region

  lifecycle {
    postcondition {
      condition = try(
        self.status == "ok" &&
        (
          setintersection(
            toset(self.capabilities),
            toset(["Placement Group", "Placement Groups"]),
          ) == toset(["Placement Group"]) ||
          setintersection(
            toset(self.capabilities),
            toset(["Placement Group", "Placement Groups"]),
          ) == toset(["Placement Groups"])
        ) &&
        length(self.placement_group_limits) == 1 &&
        self.placement_group_limits[0].maximum_linodes_per_pg >= 5 &&
        (
          self.placement_group_limits[0].maximum_pgs_per_customer == 0 ||
          self.placement_group_limits[0].maximum_pgs_per_customer >= 3
        ),
        false,
      )
      error_message = "region must be operational, advertise one exact compatible Placement Group capability, expose one placement-group limit object, allow at least five Linodes per group, and allow unlimited (0) or at least three placement groups per customer."
    }
  }
}

module "fabric" {
  source = "./modules/fabric"

  cluster_name       = var.cluster_name
  deployment_name    = var.deployment_name
  identity_tags      = local.identity_tags
  region             = var.region
  vpc_cidr           = var.vpc_cidr
  server_subnet_cidr = var.server_subnet_cidr
  client_subnet_cidr = var.client_subnet_cidr
}

module "firewalls" {
  source = "./modules/firewalls"

  cluster_name                     = var.cluster_name
  deployment_name                  = var.deployment_name
  identity_tags                    = local.identity_tags
  management_ipv4_cidrs            = var.management_ipv4_cidrs
  vault_ipv4_cidrs                 = var.vault_ipv4_cidrs
  vpc_ipv4_cidr                    = var.vpc_cidr
  server_vpc_ipv4_cidrs            = local.server_vpc_ipv4_cidrs
  general_client_vpc_ipv4_cidrs    = local.general_client_vpc_ipv4_cidrs
  nodebalancer_backend_source_cidr = local.nodebalancer_backend_source_cidr
}

module "server_pool" {
  source = "./modules/server_pool"

  cluster_name    = var.cluster_name
  deployment_name = var.deployment_name
  identity_tags   = local.identity_tags
  region          = var.region
  authorized_keys = var.authorized_keys
  firewall_id     = module.firewalls.firewall_ids.server
  server_nodes    = local.server_nodes
}

module "client_pools" {
  source   = "./modules/client_pool"
  for_each = var.client_pools

  cluster_name    = var.cluster_name
  deployment_name = var.deployment_name
  identity_tags   = local.identity_tags
  region          = var.region
  authorized_keys = var.authorized_keys
  firewall_id     = module.firewalls.firewall_ids[each.key]
  pool_name       = each.key
  client_nodes = {
    for key, node in local.client_nodes : key => node
    if node.pool == each.key
  }
}

module "edge" {
  source   = "./modules/edge"
  for_each = var.recovery_only ? {} : { production = true }

  cluster_name                     = var.cluster_name
  deployment_name                  = var.deployment_name
  identity_tags                    = local.identity_tags
  region                           = var.region
  client_subnet_id                 = module.fabric.subnets.client.id
  general_nodes                    = module.client_pools["general"].client_nodes
  nodebalancer_backend_mode        = var.nodebalancer_backend_mode
  nodebalancer_backend_source_cidr = local.nodebalancer_backend_source_cidr
  nodebalancer_vpc_ipv4_cidr       = var.nodebalancer_vpc_ipv4_cidr
  dns_records                      = var.dns_records
}

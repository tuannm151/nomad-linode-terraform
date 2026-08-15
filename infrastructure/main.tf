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

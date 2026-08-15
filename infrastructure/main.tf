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

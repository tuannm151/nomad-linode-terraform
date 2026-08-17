resource "linode_vpc" "main" {
  label       = "${var.deployment_name}-vpc"
  region      = var.region
  description = "${var.identity_tags[0]}; ${var.identity_tags[1]}"
}

resource "linode_vpc_subnet" "server" {
  vpc_id = tonumber(linode_vpc.main.id)
  label  = "${var.deployment_name}-server-subnet"
  ipv4   = var.server_subnet_cidr
}

resource "linode_vpc_subnet" "client" {
  vpc_id = tonumber(linode_vpc.main.id)
  label  = "${var.deployment_name}-client-subnet"
  ipv4   = var.client_subnet_cidr
}

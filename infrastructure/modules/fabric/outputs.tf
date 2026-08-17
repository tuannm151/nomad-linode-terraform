output "vpc" {
  value = {
    id              = tonumber(linode_vpc.main.id)
    label           = linode_vpc.main.label
    cidr            = var.vpc_cidr
    cluster_name    = var.cluster_name
    deployment_name = var.deployment_name
  }
}

output "subnets" {
  value = {
    server = {
      id              = tonumber(linode_vpc_subnet.server.id)
      label           = linode_vpc_subnet.server.label
      cidr            = linode_vpc_subnet.server.ipv4
      cluster_name    = var.cluster_name
      deployment_name = var.deployment_name
    }
    client = {
      id              = tonumber(linode_vpc_subnet.client.id)
      label           = linode_vpc_subnet.client.label
      cidr            = linode_vpc_subnet.client.ipv4
      cluster_name    = var.cluster_name
      deployment_name = var.deployment_name
    }
  }
}

output "identity_tags" {
  value = var.identity_tags
}

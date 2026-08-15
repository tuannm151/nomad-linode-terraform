locals {
  identity_tags         = sort(distinct(var.identity_tags))
  management_ipv4       = sort(distinct(var.management_ipv4_cidrs))
  vault_ipv4            = sort(distinct(var.vault_ipv4_cidrs))
  server_ipv4           = sort(distinct(var.server_vpc_ipv4_cidrs))
  general_ipv4          = sort(distinct(var.general_client_vpc_ipv4_cidrs))
  general_backup_chunks = chunklist(local.general_ipv4, 255)

  server_inbound = concat(
    [
      { label = "management-apis", action = "ACCEPT", protocol = "TCP", ports = "22,4646,8501", ipv4 = local.management_ipv4 },
      { label = "vault-apis", action = "ACCEPT", protocol = "TCP", ports = "4646,8501", ipv4 = local.vault_ipv4 },
      { label = "nomad-peer-jwks", action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = local.server_ipv4 },
    ],
    [
      for chunk_index, source_chunk in local.general_backup_chunks :
      { label = format("nomad-backup-api-%02d", chunk_index + 1), action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = source_chunk }
    ],
    [
      { label = "cluster-tcp", action = "ACCEPT", protocol = "TCP", ports = "4647-4648,8300-8302", ipv4 = [var.vpc_ipv4_cidr] },
      { label = "cluster-udp", action = "ACCEPT", protocol = "UDP", ports = "4648,8301-8302", ipv4 = [var.vpc_ipv4_cidr] },
    ],
  )

  client_private_inbound = [
    { label = "management-ssh", action = "ACCEPT", protocol = "TCP", ports = "22", ipv4 = local.management_ipv4 },
    { label = "private-tcp", action = "ACCEPT", protocol = "TCP", ports = "8301,20000-32000", ipv4 = [var.vpc_ipv4_cidr] },
    { label = "private-udp", action = "ACCEPT", protocol = "UDP", ports = "8301,20000-32000", ipv4 = [var.vpc_ipv4_cidr] },
  ]

  firewall_contract = {
    server = {
      label = "${var.deployment_name}-server-fw", tags = local.identity_tags, inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = local.server_inbound
    }
    general = {
      label = "${var.deployment_name}-general-fw", tags = local.identity_tags, inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = concat(local.client_private_inbound, [{ label = "ingress", action = "ACCEPT", protocol = "TCP", ports = "80,443", ipv4 = [var.nodebalancer_backend_source_cidr] }])
    }
    worker = {
      label = "${var.deployment_name}-worker-fw", tags = local.identity_tags, inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = local.client_private_inbound
    }
  }
}

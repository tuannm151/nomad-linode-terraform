data "cloudflare_ip_ranges" "current" {}

resource "linode_firewall" "edge" {
  label           = "${var.deployment_name}-edge-fw"
  tags            = local.identity_tags
  inbound_policy  = "DROP"
  outbound_policy = "ACCEPT"

  inbound {
    label    = "cloudflare-ingress"
    action   = "ACCEPT"
    protocol = "TCP"
    ports    = "80,443"
    ipv4     = local.cloudflare_ipv4_cidrs
    ipv6     = local.cloudflare_ipv6_cidrs
  }
}

resource "linode_nodebalancer" "ingress" {
  label       = "${var.deployment_name}-ingress"
  region      = var.region
  tags        = local.identity_tags
  firewall_id = tonumber(linode_firewall.edge.id)
  vpcs = var.nodebalancer_backend_mode == "vpc" ? [{
    subnet_id  = var.client_subnet_id
    ipv4_range = var.nodebalancer_vpc_ipv4_cidr
  }] : []
}

resource "linode_nodebalancer_config" "listener" {
  for_each = local.listeners

  nodebalancer_id = tonumber(linode_nodebalancer.ingress.id)
  port            = each.value.port
  protocol        = "tcp"
  proxy_protocol  = "v2"
  algorithm       = "roundrobin"
  stickiness      = "none"
  check           = "connection"
  check_passive   = true
  check_interval  = 5
  check_timeout   = 3
  check_attempts  = 3
}

resource "linode_nodebalancer_node" "backend" {
  for_each = local.backends

  nodebalancer_id = tonumber(linode_nodebalancer.ingress.id)
  config_id       = tonumber(linode_nodebalancer_config.listener[each.value.listener_key].id)
  label           = "${var.deployment_name}-${each.value.node_key}-${each.value.listener_port}"
  address         = "${each.value.address}:${each.value.listener_port}"
  mode            = "accept"
  subnet_id       = each.value.subnet_id
}

resource "cloudflare_dns_record" "ingress" {
  for_each = var.dns_records

  zone_id = each.value.zone_id
  name    = each.value.name
  type    = "A"
  content = linode_nodebalancer.ingress.ipv4
  proxied = true
  ttl     = 1
}

output "identity_tags" {
  value = local.identity_tags
}

output "nodebalancer" {
  value = {
    id                       = tonumber(linode_nodebalancer.ingress.id)
    label                    = linode_nodebalancer.ingress.label
    region                   = var.region
    hostname                 = linode_nodebalancer.ingress.hostname
    ipv4                     = linode_nodebalancer.ingress.ipv4
    ipv6                     = linode_nodebalancer.ingress.ipv6
    tags                     = local.identity_tags
    firewall_id              = tonumber(linode_firewall.edge.id)
    firewall_label           = linode_firewall.edge.label
    backend_mode             = var.nodebalancer_backend_mode
    backend_source_ipv4_cidr = var.nodebalancer_backend_source_cidr
    vpc_subnet_id            = var.nodebalancer_backend_mode == "vpc" ? var.client_subnet_id : null
    vpc_ipv4_cidr            = var.nodebalancer_vpc_ipv4_cidr
  }
}

output "dns_records" {
  value = {
    for key, record in var.dns_records : key => {
      id      = cloudflare_dns_record.ingress[key].id
      zone_id = record.zone_id
      name    = record.name
      type    = "A"
      content = linode_nodebalancer.ingress.ipv4
      proxied = true
      ttl     = 1
    }
  }
}

output "cloudflare_trust" {
  value = {
    ipv4_cidrs = local.cloudflare_ipv4_cidrs
    ipv6_cidrs = local.cloudflare_ipv6_cidrs
  }
}

output "listener_endpoints" {
  value = {
    for key, listener in local.listeners : key => {
      id             = tonumber(linode_nodebalancer_config.listener[key].id)
      port           = listener.port
      protocol       = "tcp"
      proxy_protocol = "v2"
      algorithm      = "roundrobin"
      stickiness     = "none"
      check          = "connection"
      check_passive  = true
      check_interval = 5
      check_timeout  = 3
      check_attempts = 3
    }
  }
}

output "backend_endpoints" {
  value = {
    for key, backend in local.backends : key => {
      id            = tonumber(linode_nodebalancer_node.backend[key].id)
      label         = linode_nodebalancer_node.backend[key].label
      instance_id   = backend.node.id
      node_key      = backend.node_key
      listener_port = backend.listener_port
      address       = "${backend.address}:${backend.listener_port}"
      subnet_id     = backend.subnet_id
      mode          = "accept"
    }
  }
}

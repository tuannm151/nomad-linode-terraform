locals {
  identity_tags         = sort(distinct(var.identity_tags))
  cloudflare_ipv4_cidrs = sort(distinct(data.cloudflare_ip_ranges.current.ipv4_cidrs))
  cloudflare_ipv6_cidrs = sort(distinct(data.cloudflare_ip_ranges.current.ipv6_cidrs))
  listeners = {
    "80"  = { port = 80 }
    "443" = { port = 443 }
  }
  backends = merge([
    for listener_key in sort(keys(local.listeners)) : {
      for node_key in sort(keys(var.general_nodes)) :
      "${listener_key}/${node_key}" => {
        listener_key  = listener_key
        listener_port = local.listeners[listener_key].port
        node_key      = node_key
        node          = var.general_nodes[node_key]
        address       = var.nodebalancer_backend_mode == "vpc" ? var.general_nodes[node_key].vpc_ipv4 : var.general_nodes[node_key].private_ipv4
        subnet_id     = var.nodebalancer_backend_mode == "vpc" ? var.general_nodes[node_key].subnet_id : null
      }
    }
  ]...)
}

mock_provider "linode" {
  override_during = plan

  mock_resource "linode_firewall" {
    defaults = { id = "3000" }
  }

  mock_resource "linode_placement_group" {
    defaults = { id = "4000", is_compliant = true, members = [] }
  }

  mock_resource "linode_instance" {
    defaults = { id = "5000", private_ip_address = "192.168.128.10" }
  }

  mock_resource "linode_volume" {
    defaults = { id = "6000", io_ready = true, encryption = "enabled" }
  }

  mock_resource "linode_nodebalancer" {
    defaults = {
      id       = "7000"
      hostname = "example-nomad.us-ord.nodebalancer.linode.com"
      ipv4     = "203.0.113.80"
      ipv6     = "2001:db8::80"
    }
  }

  mock_resource "linode_nodebalancer_config" {
    defaults = { id = "7100" }
  }

  mock_resource "linode_nodebalancer_node" {
    defaults = { id = "7200", status = "UP", vpc_config_id = 7300 }
  }

  mock_data "linode_region" {
    defaults = {
      status       = "ok"
      capabilities = ["Placement Group"]
      placement_group_limits = [{
        maximum_linodes_per_pg   = 5
        maximum_pgs_per_customer = 3
      }]
    }
  }
}

override_data {
  target = data.linode_region.selected
  values = {
    status       = "ok"
    capabilities = ["Placement Group"]
    placement_group_limits = [{
      maximum_linodes_per_pg   = 5
      maximum_pgs_per_customer = 3
    }]
  }
}

mock_provider "cloudflare" {
  override_during = plan

  mock_data "cloudflare_ip_ranges" {
    defaults = {
      etag       = "edge-test-etag"
      ipv4_cidrs = ["103.21.244.0/22", "173.245.48.0/20"]
      ipv6_cidrs = ["2400:cb00::/32", "2606:4700::/32"]
    }
  }

  mock_resource "cloudflare_dns_record" {
    defaults = { id = "dns-record-test", proxiable = true }
  }
}

override_resource {
  target = module.fabric.linode_vpc.main
  values = { id = "1001" }
}

override_resource {
  target = module.fabric.linode_vpc_subnet.server
  values = { id = "2001" }
}

override_resource {
  target = module.fabric.linode_vpc_subnet.client
  values = { id = "2002" }
}

override_resource {
  target = module.client_pools["general"].linode_placement_group.pool
  values = { id = "4101", is_compliant = true, members = [] }
}

override_resource {
  target = module.client_pools["worker"].linode_placement_group.pool
  values = { id = "4102", is_compliant = true, members = [] }
}

override_resource {
  target = module.client_pools["general"].linode_instance.client["general-1"]
  values = { id = "5101", private_ip_address = "192.168.128.11" }
}

override_resource {
  target = module.client_pools["general"].linode_instance.client["general-2"]
  values = { id = "5102", private_ip_address = "192.168.128.12" }
}

variables {
  cluster_name               = "example-nomad"
  deployment_name            = "example-nomad"
  region                     = "us-ord"
  authorized_keys            = ["ssh-ed25519 AAAATEST operator@example"]
  management_ipv4_cidrs      = ["198.51.100.10/32"]
  vault_ipv4_cidrs           = ["10.91.0.0/16"]
  vpc_cidr                   = "10.82.0.0/16"
  server_subnet_cidr         = "10.82.10.0/24"
  client_subnet_cidr         = "10.82.120.64/26"
  nodebalancer_vpc_ipv4_cidr = "10.82.120.64/30"
  server_pool                = { count = 3, type = "g6-standard-2", image = "linode/ubuntu24.04", host_offset = 10, data_volume_gib = 50 }
  client_pools = {
    general = { count = 2, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }
    worker  = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 }
  }
  nodebalancer_backend_mode = "vpc"
  dns_records               = { app = { zone_id = "zone-test", name = "nomad.example.com" } }
  recovery_only             = false
  linode_api_version        = "v4beta"
}

run "edge_vpc_contract" {
  command = plan

  override_resource {
    target = module.edge["production"].linode_firewall.edge
    values = { id = "3100" }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer.ingress
    values = {
      id       = "7001"
      hostname = "example-nomad.us-ord.nodebalancer.linode.com"
      ipv4     = "203.0.113.80"
      ipv6     = "2001:db8::80"
    }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_config.listener["80"]
    values = { id = "7101" }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_config.listener["443"]
    values = { id = "7102" }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["80/general-1"]
    values = { id = "7201", status = "UP", vpc_config_id = 7300 }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["80/general-2"]
    values = { id = "7202", status = "UP", vpc_config_id = 7300 }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["443/general-1"]
    values = { id = "7203", status = "UP", vpc_config_id = 7300 }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["443/general-2"]
    values = { id = "7204", status = "UP", vpc_config_id = 7300 }
  }

  assert {
    condition = (
      toset(keys(module.edge)) == toset(["production"]) &&
      module.edge["production"].nodebalancer == {
        id = 7001, label = "example-nomad-ingress", region = "us-ord", hostname = "example-nomad.us-ord.nodebalancer.linode.com", ipv4 = "203.0.113.80", ipv6 = "2001:db8::80", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], firewall_id = 3100, firewall_label = "example-nomad-edge-fw", backend_mode = "vpc", backend_source_ipv4_cidr = "10.82.120.64/30", vpc_subnet_id = 2002, vpc_ipv4_cidr = "10.82.120.64/30"
      } &&
      module.edge["production"].listener_endpoints == {
        "80"  = { id = 7101, port = 80, protocol = "tcp", proxy_protocol = "v2", algorithm = "roundrobin", stickiness = "none", check = "connection", check_passive = true, check_interval = 5, check_timeout = 3, check_attempts = 3 }
        "443" = { id = 7102, port = 443, protocol = "tcp", proxy_protocol = "v2", algorithm = "roundrobin", stickiness = "none", check = "connection", check_passive = true, check_interval = 5, check_timeout = 3, check_attempts = 3 }
      } &&
      module.edge["production"].backend_endpoints == {
        "80/general-1"  = { id = 7201, label = "example-nomad-general-1-80", instance_id = 5101, node_key = "general-1", listener_port = 80, address = "10.82.120.70:80", subnet_id = 2002, mode = "accept" }
        "80/general-2"  = { id = 7202, label = "example-nomad-general-2-80", instance_id = 5102, node_key = "general-2", listener_port = 80, address = "10.82.120.71:80", subnet_id = 2002, mode = "accept" }
        "443/general-1" = { id = 7203, label = "example-nomad-general-1-443", instance_id = 5101, node_key = "general-1", listener_port = 443, address = "10.82.120.70:443", subnet_id = 2002, mode = "accept" }
        "443/general-2" = { id = 7204, label = "example-nomad-general-2-443", instance_id = 5102, node_key = "general-2", listener_port = 443, address = "10.82.120.71:443", subnet_id = 2002, mode = "accept" }
      } &&
      module.edge["production"].cloudflare_trust == {
        ipv4_cidrs = ["103.21.244.0/22", "173.245.48.0/20"]
        ipv6_cidrs = ["2400:cb00::/32", "2606:4700::/32"]
      } &&
      module.edge["production"].dns_records == {
        app = { id = "dns-record-test", zone_id = "zone-test", name = "nomad.example.com", type = "A", content = "203.0.113.80", proxied = true, ttl = 1 }
      }
    )
    error_message = "The VPC edge must retain one typed Cloudflare-restricted NodeBalancer, two TCP/v2 listeners, four private subnet backends, and proxied A DNS."
  }
}

run "edge_private_ipv4_contract" {
  command = plan

  variables {
    nodebalancer_backend_mode  = "private_ipv4"
    nodebalancer_vpc_ipv4_cidr = null
    linode_api_version         = "v4"
  }

  override_resource {
    target = module.edge["production"].linode_firewall.edge
    values = { id = "3100" }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer.ingress
    values = {
      id       = "7001"
      hostname = "example-nomad.us-ord.nodebalancer.linode.com"
      ipv4     = "203.0.113.80"
      ipv6     = "2001:db8::80"
    }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_config.listener["80"]
    values = { id = "7101" }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_config.listener["443"]
    values = { id = "7102" }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["80/general-1"]
    values = { id = "7201", status = "UP", vpc_config_id = 7300 }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["80/general-2"]
    values = { id = "7202", status = "UP", vpc_config_id = 7300 }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["443/general-1"]
    values = { id = "7203", status = "UP", vpc_config_id = 7300 }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["443/general-2"]
    values = { id = "7204", status = "UP", vpc_config_id = 7300 }
  }

  assert {
    condition = (
      module.edge["production"].nodebalancer == {
        id = 7001, label = "example-nomad-ingress", region = "us-ord", hostname = "example-nomad.us-ord.nodebalancer.linode.com", ipv4 = "203.0.113.80", ipv6 = "2001:db8::80", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], firewall_id = 3100, firewall_label = "example-nomad-edge-fw", backend_mode = "private_ipv4", backend_source_ipv4_cidr = "192.168.255.0/24", vpc_subnet_id = null, vpc_ipv4_cidr = null
      } &&
      module.client_pools["general"].client_nodes["general-1"].vpc_ipv4 == "10.82.120.70" &&
      module.client_pools["general"].client_nodes["general-2"].vpc_ipv4 == "10.82.120.71" &&
      module.edge["production"].backend_endpoints == {
        "80/general-1"  = { id = 7201, label = "example-nomad-general-1-80", instance_id = 5101, node_key = "general-1", listener_port = 80, address = "192.168.128.11:80", subnet_id = null, mode = "accept" }
        "80/general-2"  = { id = 7202, label = "example-nomad-general-2-80", instance_id = 5102, node_key = "general-2", listener_port = 80, address = "192.168.128.12:80", subnet_id = null, mode = "accept" }
        "443/general-1" = { id = 7203, label = "example-nomad-general-1-443", instance_id = 5101, node_key = "general-1", listener_port = 443, address = "192.168.128.11:443", subnet_id = null, mode = "accept" }
        "443/general-2" = { id = 7204, label = "example-nomad-general-2-443", instance_id = 5102, node_key = "general-2", listener_port = 443, address = "192.168.128.12:443", subnet_id = null, mode = "accept" }
      }
    )
    error_message = "Private IPv4 mode must omit NodeBalancer VPC assignment while preserving VPC handoff data and selecting only Linode private backend addresses."
  }
}

run "edge_multiple_dns_records_contract" {
  command = plan

  variables {
    dns_records = {
      app    = { zone_id = "zone-test", name = "nomad.example.com" }
      api    = { zone_id = "zone-test", name = "api.example.com" }
      status = { zone_id = "zone-other", name = "status.example.net" }
    }
  }

  override_resource {
    target = module.edge["production"].linode_firewall.edge
    values = { id = "3100" }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer.ingress
    values = {
      id       = "7001"
      hostname = "example-nomad.us-ord.nodebalancer.linode.com"
      ipv4     = "203.0.113.80"
      ipv6     = "2001:db8::80"
    }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_config.listener["80"]
    values = { id = "7101" }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_config.listener["443"]
    values = { id = "7102" }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["80/general-1"]
    values = { id = "7201", status = "UP", vpc_config_id = 7300 }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["80/general-2"]
    values = { id = "7202", status = "UP", vpc_config_id = 7300 }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["443/general-1"]
    values = { id = "7203", status = "UP", vpc_config_id = 7300 }
  }

  override_resource {
    target = module.edge["production"].linode_nodebalancer_node.backend["443/general-2"]
    values = { id = "7204", status = "UP", vpc_config_id = 7300 }
  }

  assert {
    condition = (
      toset(keys(module.edge["production"].dns_records)) == toset(["app", "api", "status"]) &&
      alltrue([for record in values(module.edge["production"].dns_records) :
        record.type == "A" && record.content == "203.0.113.80" && record.proxied && record.ttl == 1
      ]) &&
      module.edge["production"].dns_records["app"].zone_id == "zone-test" &&
      module.edge["production"].dns_records["app"].name == "nomad.example.com" &&
      module.edge["production"].dns_records["api"].zone_id == "zone-test" &&
      module.edge["production"].dns_records["api"].name == "api.example.com" &&
      module.edge["production"].dns_records["status"].zone_id == "zone-other" &&
      module.edge["production"].dns_records["status"].name == "status.example.net" &&
      !can(module.edge["production"].nodebalancer.certificate) &&
      !can(module.edge["production"].nodebalancer.private_key) &&
      !can(module.edge["production"].dns_records["app"].ssl_setting)
    )
    error_message = "Every keyed DNS record must remain a secret-free proxied automatic-TTL A record to the one NodeBalancer IPv4."
  }
}

run "edge_recovery_absent" {
  command = plan

  variables {
    deployment_name       = "example-recovery"
    management_ipv4_cidrs = ["198.51.100.20/32"]
    vault_ipv4_cidrs      = ["10.92.0.0/16"]
    client_pools = {
      general = { count = 0, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }
      worker  = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 }
    }
    dns_records   = {}
    recovery_only = true
  }

  assert {
    condition     = length(module.edge) == 0 && !can(module.edge["production"])
    error_message = "Recovery must instantiate no edge module, NodeBalancer, edge firewall, listener, backend, DNS record, or Cloudflare resource."
  }
}

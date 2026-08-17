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
  target = module.server_pool.linode_instance.server["server-1"]
  values = { id = "5001", private_ip_address = "192.168.128.11" }
}

override_resource {
  target = module.server_pool.linode_instance.server["server-2"]
  values = { id = "5002", private_ip_address = "192.168.128.12" }
}

override_resource {
  target = module.server_pool.linode_instance.server["server-3"]
  values = { id = "5003", private_ip_address = "192.168.128.13" }
}

override_resource {
  target = module.server_pool.linode_volume.server_data["server-1"]
  values = { id = "6001", encryption = "enabled" }
}

override_resource {
  target = module.server_pool.linode_volume.server_data["server-2"]
  values = { id = "6002", encryption = "enabled" }
}

override_resource {
  target = module.server_pool.linode_volume.server_data["server-3"]
  values = { id = "6003", encryption = "enabled" }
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

run "server_pool_vpc_contract" {
  command = plan

  assert {
    condition = (
      module.server_pool.identity_tags == ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"] &&
      module.server_pool.placement_group == {
        id = 4000, label = "example-nomad-server", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-nomad"
      } &&
      module.server_pool.server_nodes == {
        server-1 = { id = 5001, label = "example-nomad-server-1", role = "server", pool = "server", instance_key = "server-1", vpc_ipv4 = "10.82.10.10", private_ipv4 = "192.168.128.11", volume = { id = 6001, label = "example-nomad-server-1-data", size = 50, encryption = "enabled", attached_instance_id = 5001 } }
        server-2 = { id = 5002, label = "example-nomad-server-2", role = "server", pool = "server", instance_key = "server-2", vpc_ipv4 = "10.82.10.11", private_ipv4 = "192.168.128.12", volume = { id = 6002, label = "example-nomad-server-2-data", size = 50, encryption = "enabled", attached_instance_id = 5002 } }
        server-3 = { id = 5003, label = "example-nomad-server-3", role = "server", pool = "server", instance_key = "server-3", vpc_ipv4 = "10.82.10.12", private_ipv4 = "192.168.128.13", volume = { id = 6003, label = "example-nomad-server-3-data", size = 50, encryption = "enabled", attached_instance_id = 5003 } }
      }
    )
    error_message = "The protected server pool must expose complete typed VPC, private IPv4, placement, and encrypted-volume outputs."
  }
}

run "server_pool_recovery_contract" {
  command = plan

  variables {
    deployment_name       = "example-recovery"
    management_ipv4_cidrs = ["198.51.100.20/32"]
    vault_ipv4_cidrs      = ["10.92.0.0/16"]
    client_pools          = { general = { count = 0, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }, worker = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 } }
    dns_records           = {}
    recovery_only         = true
  }

  assert {
    condition = (
      toset(keys(module.server_pool.server_nodes)) == toset(["server-1", "server-2", "server-3"]) &&
      alltrue([for node in values(module.server_pool.server_nodes) : startswith(node.label, "example-recovery-server-") && startswith(node.volume.label, "example-recovery-server-")]) &&
      module.server_pool.placement_group.cluster_name == "example-nomad" &&
      module.server_pool.placement_group.deployment_name == "example-recovery"
    )
    error_message = "Recovery must retain all protected servers and volumes while preserving logical and deployment identities."
  }
}

run "server_pool_volume_size_51_contract" {
  command = plan

  variables {
    server_pool = { count = 3, type = "g6-standard-2", image = "linode/ubuntu24.04", host_offset = 10, data_volume_gib = 51 }
  }

  assert {
    condition = (
      module.server_pool.server_nodes == {
        server-1 = { id = 5001, label = "example-nomad-server-1", role = "server", pool = "server", instance_key = "server-1", vpc_ipv4 = "10.82.10.10", private_ipv4 = "192.168.128.11", volume = { id = 6001, label = "example-nomad-server-1-data", size = 51, encryption = "enabled", attached_instance_id = 5001 } }
        server-2 = { id = 5002, label = "example-nomad-server-2", role = "server", pool = "server", instance_key = "server-2", vpc_ipv4 = "10.82.10.11", private_ipv4 = "192.168.128.12", volume = { id = 6002, label = "example-nomad-server-2-data", size = 51, encryption = "enabled", attached_instance_id = 5002 } }
        server-3 = { id = 5003, label = "example-nomad-server-3", role = "server", pool = "server", instance_key = "server-3", vpc_ipv4 = "10.82.10.12", private_ipv4 = "192.168.128.13", volume = { id = 6003, label = "example-nomad-server-3-data", size = 51, encryption = "enabled", attached_instance_id = 5003 } }
      }
    )
    error_message = "A valid 51 GiB data-volume topology must retain stable server and volume identities."
  }
}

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

override_resource {
  target = module.client_pools["worker"].linode_instance.client["worker-1"]
  values = { id = "5201", private_ip_address = "192.168.128.21" }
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

run "client_pools_baseline_contract" {
  command = plan

  assert {
    condition = (
      data.linode_region.selected.status == "ok" &&
      toset(data.linode_region.selected.capabilities) == toset(["Placement Group"]) &&
      data.linode_region.selected.placement_group_limits == tolist([{ maximum_linodes_per_pg = 5, maximum_pgs_per_customer = 3 }]) &&
      module.client_pools["general"].identity_tags == ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"] &&
      module.client_pools["general"].placement_group == {
        id = 4101, label = "example-nomad-general", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-nomad", pool = "general"
      } &&
      module.client_pools["worker"].placement_group == {
        id = 4102, label = "example-nomad-worker", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-nomad", pool = "worker"
      } &&
      module.client_pools["general"].client_nodes == {
        general-1 = { id = 5101, label = "example-nomad-general-1", role = "client", pool = "general", instance_key = "general-1", subnet_id = 2002, vpc_ipv4 = "10.82.120.70", private_ipv4 = "192.168.128.11" }
        general-2 = { id = 5102, label = "example-nomad-general-2", role = "client", pool = "general", instance_key = "general-2", subnet_id = 2002, vpc_ipv4 = "10.82.120.71", private_ipv4 = "192.168.128.12" }
      } &&
      module.client_pools["worker"].client_nodes == {}
    )
    error_message = "The baseline client pools must retain complete keyed node and unconditional placement-group handoffs."
  }
}

run "client_pools_worker_contract" {
  command = plan

  variables {
    client_pools = {
      general = { count = 2, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }
      worker  = { count = 1, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 }
    }
  }

  override_data {
    target = data.linode_region.selected
    values = {
      status       = "ok"
      capabilities = ["Placement Groups"]
      placement_group_limits = [{
        maximum_linodes_per_pg   = 5
        maximum_pgs_per_customer = 0
      }]
    }
  }

  assert {
    condition = (
      data.linode_region.selected.status == "ok" &&
      toset(data.linode_region.selected.capabilities) == toset(["Placement Groups"]) &&
      data.linode_region.selected.placement_group_limits == tolist([{ maximum_linodes_per_pg = 5, maximum_pgs_per_customer = 0 }]) &&
      length(module.client_pools["general"].client_nodes) == 2 &&
      module.client_pools["worker"].placement_group == {
        id = 4102, label = "example-nomad-worker", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-nomad", pool = "worker"
      } &&
      module.client_pools["worker"].client_nodes == {
        worker-1 = { id = 5201, label = "example-nomad-worker-1", role = "client", pool = "worker", instance_key = "worker-1", subnet_id = 2002, vpc_ipv4 = "10.82.120.96", private_ipv4 = "192.168.128.21" }
      }
    )
    error_message = "A first worker must keep its dedicated shape, stable key, fixed VPC IP, private fallback IP, and unlimited-region placement contract."
  }
}

run "client_pools_recovery_contract" {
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
      data.linode_region.selected.status == "ok" &&
      toset(data.linode_region.selected.capabilities) == toset(["Placement Group"]) &&
      data.linode_region.selected.placement_group_limits == tolist([{ maximum_linodes_per_pg = 5, maximum_pgs_per_customer = 3 }]) &&
      module.client_pools["general"].identity_tags == ["nomad-cluster:example-nomad", "nomad-deployment:example-recovery"] &&
      module.client_pools["general"].client_nodes == {} &&
      module.client_pools["worker"].client_nodes == {} &&
      module.client_pools["general"].placement_group == {
        id = 4101, label = "example-recovery-general", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-recovery", pool = "general"
      } &&
      module.client_pools["worker"].placement_group == {
        id = 4102, label = "example-recovery-worker", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-recovery", pool = "worker"
      }
    )
    error_message = "Recovery must plan zero client addresses while preserving both unconditional placement groups and split identities."
  }
}

run "client_pools_private_ipv4_handoff" {
  command = plan

  variables {
    nodebalancer_backend_mode  = "private_ipv4"
    nodebalancer_vpc_ipv4_cidr = null
    linode_api_version         = "v4"
  }

  assert {
    condition = (
      data.linode_region.selected.status == "ok" &&
      toset(data.linode_region.selected.capabilities) == toset(["Placement Group"]) &&
      data.linode_region.selected.placement_group_limits == tolist([{ maximum_linodes_per_pg = 5, maximum_pgs_per_customer = 3 }]) &&
      module.client_pools["general"].client_nodes["general-1"].vpc_ipv4 == "10.82.120.70" &&
      module.client_pools["general"].client_nodes["general-1"].private_ipv4 == "192.168.128.11" &&
      module.firewalls.firewall_contract.general.inbound[3].ipv4 == ["192.168.255.0/24"]
    )
    error_message = "Private IPv4 mode must retain both private handoff addresses and the fixed firewall fallback source."
  }
}

run "client_pools_region_group_limit_fails" {
  command = plan

  override_data {
    target = data.linode_region.selected
    values = {
      status       = "ok"
      capabilities = ["Placement Group"]
      placement_group_limits = [{
        maximum_linodes_per_pg   = 5
        maximum_pgs_per_customer = 2
      }]
    }
  }

  expect_failures = [data.linode_region.selected]
}

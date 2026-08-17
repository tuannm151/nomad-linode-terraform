mock_provider "linode" {
  override_during = plan

  mock_resource "linode_firewall" {
    defaults = {
      id = "3000"
    }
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

run "vpc_firewall_contract" {
  command = plan
  assert {
    condition     = module.firewalls.firewall_ids == { server = 3000, general = 3000, worker = 3000 }
    error_message = "All role firewall IDs must be numeric values with the exact role keys."
  }
  assert {
    condition = module.firewalls.firewall_contract == {
      server = { label = "example-nomad-server-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
        { label = "management-apis", action = "ACCEPT", protocol = "TCP", ports = "22,4646,8501", ipv4 = ["198.51.100.10/32"] },
        { label = "vault-apis", action = "ACCEPT", protocol = "TCP", ports = "4646,8501", ipv4 = ["10.91.0.0/16"] },
        { label = "nomad-peer-jwks", action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = ["10.82.10.10/32", "10.82.10.11/32", "10.82.10.12/32"] },
        { label = "nomad-backup-api-01", action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = ["10.82.120.70/32", "10.82.120.71/32"] },
        { label = "cluster-tcp", action = "ACCEPT", protocol = "TCP", ports = "4647-4648,8300-8302", ipv4 = ["10.82.0.0/16"] },
        { label = "cluster-udp", action = "ACCEPT", protocol = "UDP", ports = "4648,8301-8302", ipv4 = ["10.82.0.0/16"] },
      ] }
      general = { label = "example-nomad-general-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
        { label = "management-ssh", action = "ACCEPT", protocol = "TCP", ports = "22", ipv4 = ["198.51.100.10/32"] },
        { label = "private-tcp", action = "ACCEPT", protocol = "TCP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
        { label = "private-udp", action = "ACCEPT", protocol = "UDP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
        { label = "ingress", action = "ACCEPT", protocol = "TCP", ports = "80,443", ipv4 = ["10.82.120.64/30"] },
      ] }
      worker = { label = "example-nomad-worker-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
        { label = "management-ssh", action = "ACCEPT", protocol = "TCP", ports = "22", ipv4 = ["198.51.100.10/32"] },
        { label = "private-tcp", action = "ACCEPT", protocol = "TCP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
        { label = "private-udp", action = "ACCEPT", protocol = "UDP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
      ] }
    }
    error_message = "The VPC firewall matrix must be the exact ordered least-privilege contract."
  }
}

run "private_ipv4_firewall_contract" {
  command = plan
  variables {
    nodebalancer_backend_mode  = "private_ipv4"
    nodebalancer_vpc_ipv4_cidr = null
    linode_api_version         = "v4"
  }
  assert {
    condition     = module.firewalls.firewall_contract.general.inbound[3].ipv4 == ["192.168.255.0/24"]
    error_message = "Private IPv4 mode must use the fixed fallback source."
  }
}

run "recovery_firewall_contract" {
  command = plan
  variables {
    deployment_name       = "recovery-nomad"
    management_ipv4_cidrs = ["198.51.100.20/32"]
    vault_ipv4_cidrs      = ["10.92.0.0/16"]
    client_pools          = { general = { count = 0, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }, worker = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 } }
    recovery_only         = true
  }
  assert {
    condition = (
      module.firewalls.firewall_ids == { server = 3000, general = 3000, worker = 3000 } &&
      module.firewalls.firewall_contract == {
        server = { label = "recovery-nomad-server-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:recovery-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
          { label = "management-apis", action = "ACCEPT", protocol = "TCP", ports = "22,4646,8501", ipv4 = ["198.51.100.20/32"] },
          { label = "vault-apis", action = "ACCEPT", protocol = "TCP", ports = "4646,8501", ipv4 = ["10.92.0.0/16"] },
          { label = "nomad-peer-jwks", action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = ["10.82.10.10/32", "10.82.10.11/32", "10.82.10.12/32"] },
          { label = "cluster-tcp", action = "ACCEPT", protocol = "TCP", ports = "4647-4648,8300-8302", ipv4 = ["10.82.0.0/16"] },
          { label = "cluster-udp", action = "ACCEPT", protocol = "UDP", ports = "4648,8301-8302", ipv4 = ["10.82.0.0/16"] },
        ] }
        general = { label = "recovery-nomad-general-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:recovery-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
          { label = "management-ssh", action = "ACCEPT", protocol = "TCP", ports = "22", ipv4 = ["198.51.100.20/32"] },
          { label = "private-tcp", action = "ACCEPT", protocol = "TCP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
          { label = "private-udp", action = "ACCEPT", protocol = "UDP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
          { label = "ingress", action = "ACCEPT", protocol = "TCP", ports = "80,443", ipv4 = ["10.82.120.64/30"] },
        ] }
        worker = { label = "recovery-nomad-worker-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:recovery-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
          { label = "management-ssh", action = "ACCEPT", protocol = "TCP", ports = "22", ipv4 = ["198.51.100.20/32"] },
          { label = "private-tcp", action = "ACCEPT", protocol = "TCP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
          { label = "private-udp", action = "ACCEPT", protocol = "UDP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
        ] }
      } &&
      alltrue([for role in values(module.firewalls.firewall_contract) : alltrue([for rule in role.inbound : length(rule.ipv4) > 0])])
    )
    error_message = "Recovery must retain all complete role contracts, numeric IDs, and non-empty source lists while omitting backup rules."
  }
}

run "normalized_duplicate_sources" {
  command = plan
  variables {
    management_ipv4_cidrs = ["198.51.100.11/32", "198.51.100.10/32", "198.51.100.11/32"]
    vault_ipv4_cidrs      = ["10.91.1.0/24", "10.91.0.0/16", "10.91.1.0/24"]
  }
  assert {
    condition = module.firewalls.firewall_contract == {
      server = { label = "example-nomad-server-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
        { label = "management-apis", action = "ACCEPT", protocol = "TCP", ports = "22,4646,8501", ipv4 = ["198.51.100.10/32", "198.51.100.11/32"] },
        { label = "vault-apis", action = "ACCEPT", protocol = "TCP", ports = "4646,8501", ipv4 = ["10.91.0.0/16", "10.91.1.0/24"] },
        { label = "nomad-peer-jwks", action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = ["10.82.10.10/32", "10.82.10.11/32", "10.82.10.12/32"] },
        { label = "nomad-backup-api-01", action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = ["10.82.120.70/32", "10.82.120.71/32"] },
        { label = "cluster-tcp", action = "ACCEPT", protocol = "TCP", ports = "4647-4648,8300-8302", ipv4 = ["10.82.0.0/16"] },
        { label = "cluster-udp", action = "ACCEPT", protocol = "UDP", ports = "4648,8301-8302", ipv4 = ["10.82.0.0/16"] },
      ] }
      general = { label = "example-nomad-general-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
        { label = "management-ssh", action = "ACCEPT", protocol = "TCP", ports = "22", ipv4 = ["198.51.100.10/32", "198.51.100.11/32"] },
        { label = "private-tcp", action = "ACCEPT", protocol = "TCP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
        { label = "private-udp", action = "ACCEPT", protocol = "UDP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
        { label = "ingress", action = "ACCEPT", protocol = "TCP", ports = "80,443", ipv4 = ["10.82.120.64/30"] },
      ] }
      worker = { label = "example-nomad-worker-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
        { label = "management-ssh", action = "ACCEPT", protocol = "TCP", ports = "22", ipv4 = ["198.51.100.10/32", "198.51.100.11/32"] },
        { label = "private-tcp", action = "ACCEPT", protocol = "TCP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
        { label = "private-udp", action = "ACCEPT", protocol = "UDP", ports = "8301,20000-32000", ipv4 = ["10.82.0.0/16"] },
      ] }
    }
    error_message = "Duplicate management and Vault sources must normalize without changing any role rule."
  }
}

run "backup_sources_are_complete_at_max_client_pool_size" {
  command = plan
  variables {
    vpc_cidr                   = "10.80.0.0/15"
    server_subnet_cidr         = "10.80.10.0/24"
    client_subnet_cidr         = "10.81.0.0/16"
    nodebalancer_vpc_ipv4_cidr = "10.81.0.0/30"
    client_pools               = { general = { count = 5, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 4 }, worker = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 } }
  }
  assert {
    condition = (
      module.firewalls.firewall_contract.server == { label = "example-nomad-server-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
        { label = "management-apis", action = "ACCEPT", protocol = "TCP", ports = "22,4646,8501", ipv4 = ["198.51.100.10/32"] },
        { label = "vault-apis", action = "ACCEPT", protocol = "TCP", ports = "4646,8501", ipv4 = ["10.91.0.0/16"] },
        { label = "nomad-peer-jwks", action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = ["10.80.10.10/32", "10.80.10.11/32", "10.80.10.12/32"] },
        { label = "nomad-backup-api-01", action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = ["10.81.0.4/32", "10.81.0.5/32", "10.81.0.6/32", "10.81.0.7/32", "10.81.0.8/32"] },
        { label = "cluster-tcp", action = "ACCEPT", protocol = "TCP", ports = "4647-4648,8300-8302", ipv4 = ["10.80.0.0/15"] },
        { label = "cluster-udp", action = "ACCEPT", protocol = "UDP", ports = "4648,8301-8302", ipv4 = ["10.80.0.0/15"] },
      ] } &&
      module.firewalls.firewall_contract.general == { label = "example-nomad-general-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
        { label = "management-ssh", action = "ACCEPT", protocol = "TCP", ports = "22", ipv4 = ["198.51.100.10/32"] },
        { label = "private-tcp", action = "ACCEPT", protocol = "TCP", ports = "8301,20000-32000", ipv4 = ["10.80.0.0/15"] },
        { label = "private-udp", action = "ACCEPT", protocol = "UDP", ports = "8301,20000-32000", ipv4 = ["10.80.0.0/15"] },
        { label = "ingress", action = "ACCEPT", protocol = "TCP", ports = "80,443", ipv4 = ["10.81.0.0/30"] },
      ] } &&
      module.firewalls.firewall_contract.worker == { label = "example-nomad-worker-fw", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = [
        { label = "management-ssh", action = "ACCEPT", protocol = "TCP", ports = "22", ipv4 = ["198.51.100.10/32"] },
        { label = "private-tcp", action = "ACCEPT", protocol = "TCP", ports = "8301,20000-32000", ipv4 = ["10.80.0.0/15"] },
        { label = "private-udp", action = "ACCEPT", protocol = "UDP", ports = "8301,20000-32000", ipv4 = ["10.80.0.0/15"] },
      ] } &&
      [for rule in module.firewalls.firewall_contract.server.inbound : rule if startswith(rule.label, "nomad-backup-api-")] == [
        { label = "nomad-backup-api-01", action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = ["10.81.0.4/32", "10.81.0.5/32", "10.81.0.6/32", "10.81.0.7/32", "10.81.0.8/32"] },
      ] &&
      flatten([for rule in module.firewalls.firewall_contract.server.inbound : rule.ipv4 if startswith(rule.label, "nomad-backup-api-")]) == sort([for index in range(5) : "${cidrhost("10.81.0.0/16", index + 4)}/32"]) &&
      length(distinct(flatten([for rule in module.firewalls.firewall_contract.server.inbound : rule.ipv4 if startswith(rule.label, "nomad-backup-api-")]))) == 5
    )
    error_message = "Five general clients must produce one complete lexical backup rule without changing any other role rule."
  }
}

run "management_255_sources_is_valid" {
  command = plan
  variables {
    management_ipv4_cidrs = [for index in range(255) : "198.51.100.${index}/32"]
  }
  assert {
    condition = (
      module.firewalls.firewall_contract.server.inbound[0] == {
        label    = "management-apis"
        action   = "ACCEPT"
        protocol = "TCP"
        ports    = "22,4646,8501"
        ipv4     = sort([for index in range(255) : "198.51.100.${index}/32"])
      } &&
      module.firewalls.firewall_contract.general.inbound[0] == {
        label    = "management-ssh"
        action   = "ACCEPT"
        protocol = "TCP"
        ports    = "22"
        ipv4     = sort([for index in range(255) : "198.51.100.${index}/32"])
      } &&
      module.firewalls.firewall_contract.worker.inbound[0] == {
        label    = "management-ssh"
        action   = "ACCEPT"
        protocol = "TCP"
        ports    = "22"
        ipv4     = sort([for index in range(255) : "198.51.100.${index}/32"])
      }
    )
    error_message = "Exactly 255 normalized management sources must remain complete role-specific management rules."
  }
}

run "management_256_sources_fails" {
  command = plan
  variables {
    management_ipv4_cidrs = [for index in range(256) : "198.51.${floor(index / 256)}.${index % 256}/32"]
  }
  expect_failures = [var.management_ipv4_cidrs]
}

run "vault_256_sources_fails" {
  command = plan
  variables {
    vault_ipv4_cidrs = [for index in range(256) : "10.91.${floor(index / 256)}.${index % 256}/32"]
  }
  expect_failures = [var.vault_ipv4_cidrs]
}

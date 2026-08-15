mock_provider "linode" {
  override_during = plan

  mock_resource "linode_firewall" {
    defaults = {
      id = "3000"
    }
  }
}

mock_provider "cloudflare" {
  override_during = plan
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
    condition     = length(module.firewalls.firewall_contract.server.inbound) == 5 && !contains([for rule in module.firewalls.firewall_contract.server.inbound : rule.label], "nomad-backup-api-01")
    error_message = "Recovery must retain three firewalls while omitting empty backup rules."
  }
}

run "normalized_duplicate_sources" {
  command = plan
  variables {
    management_ipv4_cidrs = ["198.51.100.11/32", "198.51.100.10/32", "198.51.100.11/32"]
    vault_ipv4_cidrs      = ["10.91.1.0/24", "10.91.0.0/16", "10.91.1.0/24"]
  }
  assert {
    condition     = module.firewalls.firewall_contract.server.inbound[0].ipv4 == ["198.51.100.10/32", "198.51.100.11/32"] && module.firewalls.firewall_contract.server.inbound[1].ipv4 == ["10.91.0.0/16", "10.91.1.0/24"]
    error_message = "Management and Vault sources must be sorted and distinct."
  }
}

run "backup_sources_are_chunked_at_255" {
  command = plan
  variables {
    vpc_cidr                   = "10.80.0.0/15"
    server_subnet_cidr         = "10.80.10.0/24"
    client_subnet_cidr         = "10.81.0.0/16"
    nodebalancer_vpc_ipv4_cidr = "10.81.0.0/30"
    client_pools               = { general = { count = 256, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 4 }, worker = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 300 } }
  }
  assert {
    condition = (
      [for rule in module.firewalls.firewall_contract.server.inbound : rule.label] == ["management-apis", "vault-apis", "nomad-peer-jwks", "nomad-backup-api-01", "nomad-backup-api-02", "cluster-tcp", "cluster-udp"] &&
      [for rule in module.firewalls.firewall_contract.server.inbound : length(rule.ipv4) if startswith(rule.label, "nomad-backup-api-")] == [255, 1] &&
      flatten([for rule in module.firewalls.firewall_contract.server.inbound : rule.ipv4 if startswith(rule.label, "nomad-backup-api-")]) == [for index in range(256) : "${cidrhost("10.81.0.0/16", index + 4)}/32"] &&
      length(distinct(flatten([for rule in module.firewalls.firewall_contract.server.inbound : rule.ipv4 if startswith(rule.label, "nomad-backup-api-")]))) == 256
    )
    error_message = "256 general clients must become ordered 255-source and one-source backup rules."
  }
}

run "management_255_sources_is_valid" {
  command = plan
  variables {
    management_ipv4_cidrs = [for index in range(255) : "198.51.100.${index}/32"]
  }
  assert {
    condition     = length(module.firewalls.firewall_contract.server.inbound[0].ipv4) == 255
    error_message = "A management rule may contain exactly 255 sources."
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

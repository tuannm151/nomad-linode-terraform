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
  values = {
    id = "1001"
  }
}

override_resource {
  target = module.fabric.linode_vpc_subnet.server
  values = {
    id = "2001"
  }
}

override_resource {
  target = module.fabric.linode_vpc_subnet.client
  values = {
    id = "2002"
  }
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
  server_pool = {
    count           = 3
    type            = "g6-standard-2"
    image           = "linode/ubuntu24.04"
    host_offset     = 10
    data_volume_gib = 50
  }
  client_pools = {
    general = {
      count       = 2
      type        = "g6-dedicated-4"
      image       = "linode/ubuntu24.04"
      host_offset = 6
    }
    worker = {
      count       = 0
      type        = "g6-dedicated-8"
      image       = "linode/ubuntu24.04"
      host_offset = 32
    }
  }
  nodebalancer_backend_mode = "vpc"
  dns_records = {
    app = {
      zone_id = "zone-test"
      name    = "nomad.example.com"
    }
  }
  recovery_only      = false
  linode_api_version = "v4beta"
}

run "positive_baseline" {
  command = plan

  assert {
    condition     = toset(keys(local.server_nodes)) == toset(["server-1", "server-2", "server-3"])
    error_message = "The server topology must use the three stable server keys."
  }

  assert {
    condition     = toset(keys(local.client_nodes)) == toset(["general-1", "general-2"])
    error_message = "The client topology must use stable pool-relative keys."
  }

  assert {
    condition = (
      local.server_nodes["server-1"].vpc_ipv4 == "10.82.10.10" &&
      local.server_nodes["server-2"].vpc_ipv4 == "10.82.10.11" &&
      local.server_nodes["server-3"].vpc_ipv4 == "10.82.10.12"
    )
    error_message = "Server addresses must use subnet-relative offsets 10 through 12."
  }

  assert {
    condition = (
      local.client_nodes["general-1"].vpc_ipv4 == "10.82.120.70" &&
      local.client_nodes["general-2"].vpc_ipv4 == "10.82.120.71"
    )
    error_message = "Client offsets must be relative to the /26 network address."
  }

  assert {
    condition = (
      local.server_nodes["server-1"].vpc_ipv4_cidr == "10.82.10.10/32" &&
      local.client_nodes["general-1"].vpc_ipv4_cidr == "10.82.120.70/32"
    )
    error_message = "Topology objects must expose host routes for VPC assignments."
  }

  assert {
    condition = (
      module.fabric.vpc.id == 1001 &&
      module.fabric.subnets.server.id == 2001 &&
      module.fabric.subnets.client.id == 2002
    )
    error_message = "Fabric provider string IDs must cross the module boundary as numbers."
  }

  assert {
    condition = (
      module.fabric.vpc.cidr == "10.82.0.0/16" &&
      module.fabric.subnets.server.cidr == "10.82.10.0/24" &&
      module.fabric.subnets.client.cidr == "10.82.120.64/26"
    )
    error_message = "Fabric outputs must retain the validated envelope and explicit subnets."
  }

  assert {
    condition = (
      module.fabric.vpc.cluster_name == "example-nomad" &&
      module.fabric.vpc.deployment_name == "example-nomad" &&
      module.fabric.subnets.server.cluster_name == "example-nomad" &&
      module.fabric.subnets.server.deployment_name == "example-nomad" &&
      module.fabric.subnets.client.cluster_name == "example-nomad" &&
      module.fabric.subnets.client.deployment_name == "example-nomad"
    )
    error_message = "Every non-taggable fabric object must carry both identities."
  }

  assert {
    condition = (
      module.fabric.vpc.label == "example-nomad-vpc" &&
      module.fabric.subnets.server.label == "example-nomad-server-subnet" &&
      module.fabric.subnets.client.label == "example-nomad-client-subnet"
    )
    error_message = "Fabric labels must derive from deployment_name."
  }

  assert {
    condition = (
      length(module.fabric.identity_tags) == 2 &&
      module.fabric.identity_tags[0] == "nomad-cluster:example-nomad" &&
      module.fabric.identity_tags[1] == "nomad-deployment:example-nomad"
    )
    error_message = "Fabric identity tags must be the exact sorted identity pair."
  }
}

run "deployment_name_18_chars_is_valid" {
  command = plan

  variables {
    deployment_name = "abcdefghijklmnopqr"
  }

  assert {
    condition = (
      length(local.derived_label_contract.server_volume.value) <= local.derived_label_contract.server_volume.max &&
      length(local.derived_label_contract.server_firewall.value) <= local.derived_label_contract.server_firewall.max &&
      length(local.derived_label_contract.general_firewall.value) <= local.derived_label_contract.general_firewall.max &&
      length(local.derived_label_contract.worker_firewall.value) <= local.derived_label_contract.worker_firewall.max &&
      length(local.derived_label_contract.edge_firewall.value) <= local.derived_label_contract.edge_firewall.max &&
      length(local.derived_label_contract.nodebalancer.value) <= local.derived_label_contract.nodebalancer.max
    )
    error_message = "Every derived label must remain within its provider bound."
  }

  assert {
    condition     = length(local.derived_label_contract.server_volume.value) == 32
    error_message = "The longest supported deployment name must yield a 32-character server volume label."
  }
}

run "deployment_name_19_chars_fails" {
  command = plan

  variables {
    deployment_name = "abcdefghijklmnopqrs"
  }

  expect_failures = [var.deployment_name]
}

run "cluster_name_trailing_hyphen_fails" {
  command = plan

  variables {
    cluster_name = "example-"
  }

  expect_failures = [var.cluster_name]
}

run "deployment_name_double_hyphen_fails" {
  command = plan

  variables {
    deployment_name = "example--nomad"
  }

  expect_failures = [var.deployment_name]
}

run "cluster_name_uppercase_fails" {
  command = plan

  variables {
    cluster_name = "Example-nomad"
  }

  expect_failures = [var.cluster_name]
}

run "deployment_name_underscore_fails" {
  command = plan

  variables {
    deployment_name = "example_nomad"
  }

  expect_failures = [var.deployment_name]
}

run "malformed_vpc_cidr_fails" {
  command = plan

  variables {
    vpc_cidr = "10.82.0.0/not-a-prefix"
  }

  expect_failures = [var.vpc_cidr]
}

run "noncanonical_client_cidr_fails" {
  command = plan

  variables {
    client_subnet_cidr = "10.82.120.70/26"
  }

  expect_failures = [var.client_subnet_cidr]
}

run "public_vpc_envelope_fails" {
  command = plan

  variables {
    vpc_cidr                   = "203.0.113.0/24"
    server_subnet_cidr         = "203.0.113.0/26"
    client_subnet_cidr         = "203.0.113.64/26"
    nodebalancer_vpc_ipv4_cidr = "203.0.113.64/30"
  }

  expect_failures = [var.vpc_cidr]
}

run "malformed_management_cidr_fails" {
  command = plan

  variables {
    management_ipv4_cidrs = ["not-a-cidr"]
  }

  expect_failures = [var.management_ipv4_cidrs]
}

run "server_count_two_fails" {
  command = plan

  variables {
    server_pool = {
      count           = 2
      type            = "g6-standard-2"
      image           = "linode/ubuntu24.04"
      host_offset     = 10
      data_volume_gib = 50
    }
  }

  expect_failures = [var.server_pool]
}

run "server_volume_under_50_fails" {
  command = plan

  variables {
    server_pool = {
      count           = 3
      type            = "g6-standard-2"
      image           = "linode/ubuntu24.04"
      host_offset     = 10
      data_volume_gib = 49
    }
  }

  expect_failures = [var.server_pool]
}

run "server_shape_fails" {
  command = plan

  variables {
    server_pool = {
      count           = 3
      type            = "g6-standard-1"
      image           = "linode/ubuntu24.04"
      host_offset     = 10
      data_volume_gib = 50
    }
  }

  expect_failures = [var.server_pool]
}

run "server_image_fails" {
  command = plan

  variables {
    server_pool = {
      count           = 3
      type            = "g6-standard-2"
      image           = "linode/ubuntu22.04"
      host_offset     = 10
      data_volume_gib = 50
    }
  }

  expect_failures = [var.server_pool]
}

run "missing_worker_pool_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 2
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "extra_client_pool_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 2
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
      gpu = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 40
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "fractional_client_count_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 2.5
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "negative_client_count_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 2
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
      worker = {
        count       = -1
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "client_count_over_placement_group_limit_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 6
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "fractional_server_offset_fails" {
  command = plan

  variables {
    server_pool = {
      count           = 3
      type            = "g6-standard-2"
      image           = "linode/ubuntu24.04"
      host_offset     = 10.5
      data_volume_gib = 50
    }
  }

  expect_failures = [var.server_pool]
}

run "zero_client_offset_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 2
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 0
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "negative_zero_count_pool_offset_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 2
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = -1
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "offset_70_out_of_range_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 2
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 70
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "offset_63_final_address_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 1
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 63
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "offset_62_count_two_crosses_final_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 2
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 62
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "generated_addresses_overlap_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 2
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
      worker = {
        count       = 1
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "generated_address_overlaps_nodebalancer_fails" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 2
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 1
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "management_catch_all_fails" {
  command = plan

  variables {
    management_ipv4_cidrs = ["0.0.0.0/0"]
  }

  expect_failures = [var.management_ipv4_cidrs]
}

run "vault_catch_all_fails" {
  command = plan

  variables {
    vault_ipv4_cidrs = ["0.0.0.0/0"]
  }

  expect_failures = [var.vault_ipv4_cidrs]
}

run "overlapping_subnets_fail" {
  command = plan

  variables {
    server_subnet_cidr = "10.82.120.64/27"
  }

  expect_failures = [var.client_subnet_cidr]
}

run "subnet_outside_vpc_fails" {
  command = plan

  variables {
    server_subnet_cidr = "10.83.10.0/24"
  }

  expect_failures = [var.server_subnet_cidr]
}

run "invalid_backend_mode_fails" {
  command = plan

  variables {
    nodebalancer_backend_mode = "auto"
  }

  expect_failures = [var.nodebalancer_backend_mode]
}

run "vpc_source_non_30_fails" {
  command = plan

  variables {
    nodebalancer_vpc_ipv4_cidr = "10.82.120.64/29"
  }

  expect_failures = [var.nodebalancer_vpc_ipv4_cidr]
}

run "vpc_mode_api_v4_fails" {
  command = plan

  variables {
    linode_api_version = "v4"
  }

  expect_failures = [var.linode_api_version]
}

run "invalid_linode_api_version_fails" {
  command = plan

  variables {
    linode_api_version = "v5"
  }

  expect_failures = [var.linode_api_version]
}

run "private_mode_requires_null_vpc_source" {
  command = plan

  variables {
    nodebalancer_backend_mode = "private_ipv4"
    linode_api_version        = "v4"
  }

  expect_failures = [var.nodebalancer_vpc_ipv4_cidr]
}

run "private_mode_null_source_is_valid" {
  command = plan

  variables {
    nodebalancer_backend_mode  = "private_ipv4"
    nodebalancer_vpc_ipv4_cidr = null
    linode_api_version         = "v4"
  }

  assert {
    condition = (
      local.client_nodes["general-1"].vpc_ipv4 == "10.82.120.70" &&
      local.client_nodes["general-2"].vpc_ipv4 == "10.82.120.71"
    )
    error_message = "Private IPv4 fallback must not change deterministic client offsets."
  }
}

run "production_requires_two_general_clients" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 1
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
  }

  expect_failures = [var.client_pools]
}

run "recovery_requires_zero_clients" {
  command = plan

  variables {
    recovery_only = true
    dns_records   = {}
  }

  expect_failures = [var.client_pools]
}

run "recovery_rejects_dns" {
  command = plan

  variables {
    client_pools = {
      general = {
        count       = 0
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
    recovery_only = true
  }

  expect_failures = [var.recovery_only]
}

run "recovery_identity_and_fabric" {
  command = plan

  variables {
    cluster_name               = "example-nomad"
    deployment_name            = "example-recovery"
    vpc_cidr                   = "10.83.0.0/16"
    server_subnet_cidr         = "10.83.10.0/24"
    client_subnet_cidr         = "10.83.120.64/26"
    nodebalancer_vpc_ipv4_cidr = "10.83.120.64/30"
    client_pools = {
      general = {
        count       = 0
        type        = "g6-dedicated-4"
        image       = "linode/ubuntu24.04"
        host_offset = 6
      }
      worker = {
        count       = 0
        type        = "g6-dedicated-8"
        image       = "linode/ubuntu24.04"
        host_offset = 32
      }
    }
    dns_records   = {}
    recovery_only = true
  }

  assert {
    condition     = toset(keys(local.server_nodes)) == toset(["server-1", "server-2", "server-3"])
    error_message = "Recovery topology must retain all three servers."
  }

  assert {
    condition     = length(local.client_nodes) == 0
    error_message = "Recovery topology must not contain clients."
  }

  assert {
    condition = (
      local.server_nodes["server-1"].label == "example-recovery-server-1" &&
      local.server_nodes["server-2"].label == "example-recovery-server-2" &&
      local.server_nodes["server-3"].label == "example-recovery-server-3"
    )
    error_message = "Recovery server labels must derive from the recovery deployment."
  }

  assert {
    condition = (
      module.fabric.vpc.label == "example-recovery-vpc" &&
      module.fabric.subnets.server.label == "example-recovery-server-subnet" &&
      module.fabric.subnets.client.label == "example-recovery-client-subnet"
    )
    error_message = "Recovery fabric labels must derive from deployment_name."
  }

  assert {
    condition = (
      module.fabric.vpc.cidr == "10.83.0.0/16" &&
      module.fabric.subnets.server.cidr == "10.83.10.0/24" &&
      module.fabric.subnets.client.cidr == "10.83.120.64/26"
    )
    error_message = "Recovery fabric must expose its own validated CIDR envelope."
  }

  assert {
    condition = (
      module.fabric.vpc.cluster_name == "example-nomad" &&
      module.fabric.vpc.deployment_name == "example-recovery" &&
      module.fabric.subnets.server.cluster_name == "example-nomad" &&
      module.fabric.subnets.server.deployment_name == "example-recovery" &&
      module.fabric.subnets.client.cluster_name == "example-nomad" &&
      module.fabric.subnets.client.deployment_name == "example-recovery"
    )
    error_message = "Recovery fabric objects must preserve logical and deployment identities."
  }

  assert {
    condition = (
      length(module.fabric.identity_tags) == 2 &&
      module.fabric.identity_tags[0] == "nomad-cluster:example-nomad" &&
      module.fabric.identity_tags[1] == "nomad-deployment:example-recovery"
    )
    error_message = "Recovery fabric must expose the exact sorted identity tags."
  }
}

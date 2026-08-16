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
  target = module.firewalls.linode_firewall.role["server"]
  values = { id = "3001" }
}

override_resource {
  target = module.firewalls.linode_firewall.role["general"]
  values = { id = "3002" }
}

override_resource {
  target = module.firewalls.linode_firewall.role["worker"]
  values = { id = "3003" }
}

override_resource {
  target = module.server_pool.linode_placement_group.server
  values = { id = "4001", is_compliant = true, members = [] }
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
  target = module.client_pools["general"].linode_instance.client["general-1"]
  values = { id = "5101", private_ip_address = "192.168.128.21" }
}

override_resource {
  target = module.client_pools["general"].linode_instance.client["general-2"]
  values = { id = "5102", private_ip_address = "192.168.128.22" }
}

override_resource {
  target = module.client_pools["worker"].linode_instance.client["worker-1"]
  values = { id = "5201", private_ip_address = "192.168.128.31" }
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

run "root_outputs_vpc_contract" {
  command = plan

  assert {
    condition = (
      output.cluster.cluster_name == "example-nomad" &&
      output.cluster.deployment_name == "example-nomad" &&
      output.cluster.region == "us-ord" &&
      output.cluster.recovery_only == false &&
      output.cluster.identity_tags == ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"] &&
      output.cluster.vpc == module.fabric.vpc &&
      output.cluster.subnets == module.fabric.subnets &&
      output.cluster.nodebalancer_backend_mode == "vpc" &&
      output.cluster.nodebalancer_backend_source_cidr == "10.82.120.64/30" &&
      output.cluster.edge.cloudflare_trust.ipv4_cidrs == ["103.21.244.0/22", "173.245.48.0/20"] &&
      output.cluster.edge.cloudflare_trust.ipv6_cidrs == ["2400:cb00::/32", "2606:4700::/32"] &&
      output.cluster.edge.listener_endpoints == module.edge["production"].listener_endpoints &&
      output.cluster.edge.backend_endpoints == module.edge["production"].backend_endpoints
    )
    error_message = "The cluster handoff must preserve direct production fabric, identity, backend-mode, trust, listener, and backend values."
  }

  assert {
    condition = (
      toset(keys(output.nodes)) == toset(["server-1", "server-2", "server-3", "general-1", "general-2"]) &&
      output.nodes["server-1"] == {
        id = 5001, label = "example-nomad-server-1", role = "server", pool = "server", instance_key = "server-1", vpc_ipv4 = "10.82.10.10", private_ipv4 = "192.168.128.11", volume = { id = 6001, label = "example-nomad-server-1-data", size = 50, encryption = "enabled", attached_instance_id = 5001 }
      } &&
      output.nodes["server-2"] == {
        id = 5002, label = "example-nomad-server-2", role = "server", pool = "server", instance_key = "server-2", vpc_ipv4 = "10.82.10.11", private_ipv4 = "192.168.128.12", volume = { id = 6002, label = "example-nomad-server-2-data", size = 50, encryption = "enabled", attached_instance_id = 5002 }
      } &&
      output.nodes["server-3"] == {
        id = 5003, label = "example-nomad-server-3", role = "server", pool = "server", instance_key = "server-3", vpc_ipv4 = "10.82.10.12", private_ipv4 = "192.168.128.13", volume = { id = 6003, label = "example-nomad-server-3-data", size = 50, encryption = "enabled", attached_instance_id = 5003 }
      } &&
      output.nodes["general-1"] == {
        id = 5101, label = "example-nomad-general-1", role = "client", pool = "general", instance_key = "general-1", subnet_id = 2002, vpc_ipv4 = "10.82.120.70", private_ipv4 = "192.168.128.21", ingress_bind_ip = "10.82.120.70"
      } &&
      output.nodes["general-2"] == {
        id = 5102, label = "example-nomad-general-2", role = "client", pool = "general", instance_key = "general-2", subnet_id = 2002, vpc_ipv4 = "10.82.120.71", private_ipv4 = "192.168.128.22", ingress_bind_ip = "10.82.120.71"
      } &&
      alltrue([for key in ["server-1", "server-2", "server-3"] : !can(output.nodes[key].ingress_bind_ip)]) &&
      alltrue([for key in ["general-1", "general-2"] : !can(output.nodes[key].volume)])
    )
    error_message = "The VPC node handoff must keep all protected servers and exactly two general clients with role-only volume and ingress fields."
  }

  assert {
    condition = (
      output.nodebalancer == { present = true, value = module.edge["production"].nodebalancer } &&
      output.dns_records == module.edge["production"].dns_records &&
      output.firewall_ids == { server = 3001, general = 3002, worker = 3003, edge = 3000 } &&
      output.placement_group_ids == { server = 4001, general = 4101, worker = 4102 }
    )
    error_message = "The production edge wrapper, DNS, firewall IDs, and total placement IDs must come directly from their child modules."
  }

  assert {
    condition = (
      output.ansible_inventory.all.children.nomad_servers.hosts == {
        server-1 = { ansible_host = "10.82.10.10", node_private_ip = "10.82.10.10", linode_id = 5001, linode_label = "example-nomad-server-1", instance_key = "server-1", nomad_role = "server", nomad_pool = "server", data_volume = { id = 6001, label = "example-nomad-server-1-data", size = 50, encryption = "enabled", attached_instance_id = 5001 } }
        server-2 = { ansible_host = "10.82.10.11", node_private_ip = "10.82.10.11", linode_id = 5002, linode_label = "example-nomad-server-2", instance_key = "server-2", nomad_role = "server", nomad_pool = "server", data_volume = { id = 6002, label = "example-nomad-server-2-data", size = 50, encryption = "enabled", attached_instance_id = 5002 } }
        server-3 = { ansible_host = "10.82.10.12", node_private_ip = "10.82.10.12", linode_id = 5003, linode_label = "example-nomad-server-3", instance_key = "server-3", nomad_role = "server", nomad_pool = "server", data_volume = { id = 6003, label = "example-nomad-server-3-data", size = 50, encryption = "enabled", attached_instance_id = 5003 } }
      } &&
      output.ansible_inventory.all.children.nomad_clients.children.general.hosts == {
        general-1 = { ansible_host = "10.82.120.70", node_private_ip = "10.82.120.70", linode_id = 5101, linode_label = "example-nomad-general-1", instance_key = "general-1", nomad_role = "client", nomad_pool = "general", ingress_bind_ip = "10.82.120.70" }
        general-2 = { ansible_host = "10.82.120.71", node_private_ip = "10.82.120.71", linode_id = 5102, linode_label = "example-nomad-general-2", instance_key = "general-2", nomad_role = "client", nomad_pool = "general", ingress_bind_ip = "10.82.120.71" }
      } &&
      output.ansible_inventory.all.children.nomad_clients.children.worker.hosts == tomap({}) &&
      output.ansible_inventory.all.vars == {
        cluster_name                     = "example-nomad"
        deployment_name                  = "example-nomad"
        region                           = "us-ord"
        recovery_only                    = false
        vpc_cidr                         = "10.82.0.0/16"
        server_subnet_cidr               = "10.82.10.0/24"
        client_subnet_cidr               = "10.82.120.64/26"
        management_ipv4_cidrs            = tolist(["198.51.100.10/32"])
        vault_ipv4_cidrs                 = tolist(["10.91.0.0/16"])
        nodebalancer_backend_mode        = "vpc"
        nodebalancer_backend_source_cidr = "10.82.120.64/30"
        nodebalancer_vpc_ipv4_cidr       = "10.82.120.64/30"
        cloudflare_ipv4_cidrs            = tolist(["103.21.244.0/22", "173.245.48.0/20"])
        cloudflare_ipv6_cidrs            = tolist(["2400:cb00::/32", "2606:4700::/32"])
      } &&
      output.ansible_inventory.all.vars.cloudflare_ipv4_cidrs == output.cluster.edge.cloudflare_trust.ipv4_cidrs &&
      output.ansible_inventory.all.vars.cloudflare_ipv6_cidrs == output.cluster.edge.cloudflare_trust.ipv6_cidrs
    )
    error_message = "The production inventory must use stable aliases, private VPC Ansible addresses, server volumes, general ingress binds, and an empty worker group."
  }
}

run "root_outputs_vpc_worker_contract" {
  command = plan

  variables {
    client_pools = {
      general = { count = 2, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }
      worker  = { count = 1, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 }
    }
  }

  assert {
    condition = (
      output.nodes["worker-1"] == {
        id = 5201, label = "example-nomad-worker-1", role = "client", pool = "worker", instance_key = "worker-1", subnet_id = 2002, vpc_ipv4 = "10.82.120.96", private_ipv4 = "192.168.128.31"
      } &&
      !can(output.nodes["worker-1"].volume) &&
      !can(output.nodes["worker-1"].ingress_bind_ip) &&
      output.nodes["general-1"].ingress_bind_ip == "10.82.120.70" &&
      output.nodes["general-2"].ingress_bind_ip == "10.82.120.71" &&
      output.placement_group_ids.general == 4101 &&
      output.placement_group_ids.worker == 4102
    )
    error_message = "The first worker must preserve its exact private shape without a server volume or ingress binding while both client placement IDs remain present."
  }

  assert {
    condition = (
      output.ansible_inventory.all.children.nomad_clients.children.worker.hosts == {
        worker-1 = { ansible_host = "10.82.120.96", node_private_ip = "10.82.120.96", linode_id = 5201, linode_label = "example-nomad-worker-1", instance_key = "worker-1", nomad_role = "client", nomad_pool = "worker" }
      } &&
      output.ansible_inventory.all.children.nomad_clients.children.general.hosts["general-1"].ingress_bind_ip == "10.82.120.70" &&
      output.ansible_inventory.all.children.nomad_clients.children.general.hosts["general-2"].ingress_bind_ip == "10.82.120.71" &&
      output.ansible_inventory.all.vars == {
        cluster_name                     = "example-nomad"
        deployment_name                  = "example-nomad"
        region                           = "us-ord"
        recovery_only                    = false
        vpc_cidr                         = "10.82.0.0/16"
        server_subnet_cidr               = "10.82.10.0/24"
        client_subnet_cidr               = "10.82.120.64/26"
        management_ipv4_cidrs            = tolist(["198.51.100.10/32"])
        vault_ipv4_cidrs                 = tolist(["10.91.0.0/16"])
        nodebalancer_backend_mode        = "vpc"
        nodebalancer_backend_source_cidr = "10.82.120.64/30"
        nodebalancer_vpc_ipv4_cidr       = "10.82.120.64/30"
        cloudflare_ipv4_cidrs            = tolist(["103.21.244.0/22", "173.245.48.0/20"])
        cloudflare_ipv6_cidrs            = tolist(["2400:cb00::/32", "2606:4700::/32"])
      } &&
      output.ansible_inventory.all.vars.cloudflare_ipv4_cidrs == output.cluster.edge.cloudflare_trust.ipv4_cidrs &&
      output.ansible_inventory.all.vars.cloudflare_ipv6_cidrs == output.cluster.edge.cloudflare_trust.ipv6_cidrs
    )
    error_message = "The worker inventory must use its stable key and VPC address while general ingress remains VPC-backed."
  }
}

run "root_outputs_private_ipv4_contract" {
  command = plan

  variables {
    nodebalancer_backend_mode  = "private_ipv4"
    nodebalancer_vpc_ipv4_cidr = null
    linode_api_version         = "v4"
    dns_records                = {}
  }

  assert {
    condition = (
      output.nodes["general-1"].ingress_bind_ip == "192.168.128.21" &&
      output.nodes["general-2"].ingress_bind_ip == "192.168.128.22" &&
      output.ansible_inventory.all.children.nomad_clients.children.general.hosts["general-1"].ansible_host == "10.82.120.70" &&
      output.ansible_inventory.all.children.nomad_clients.children.general.hosts["general-1"].ingress_bind_ip == "192.168.128.21" &&
      output.ansible_inventory.all.children.nomad_clients.children.general.hosts["general-2"].ansible_host == "10.82.120.71" &&
      output.ansible_inventory.all.children.nomad_clients.children.general.hosts["general-2"].ingress_bind_ip == "192.168.128.22" &&
      length(output.ansible_inventory.all.children.nomad_clients.children.worker.hosts) == 0 &&
      output.ansible_inventory.all.vars == {
        cluster_name                     = "example-nomad"
        deployment_name                  = "example-nomad"
        region                           = "us-ord"
        recovery_only                    = false
        vpc_cidr                         = "10.82.0.0/16"
        server_subnet_cidr               = "10.82.10.0/24"
        client_subnet_cidr               = "10.82.120.64/26"
        management_ipv4_cidrs            = tolist(["198.51.100.10/32"])
        vault_ipv4_cidrs                 = tolist(["10.91.0.0/16"])
        nodebalancer_backend_mode        = "private_ipv4"
        nodebalancer_backend_source_cidr = "192.168.255.0/24"
        nodebalancer_vpc_ipv4_cidr       = null
        cloudflare_ipv4_cidrs            = tolist(["103.21.244.0/22", "173.245.48.0/20"])
        cloudflare_ipv6_cidrs            = tolist(["2400:cb00::/32", "2606:4700::/32"])
      } &&
      output.ansible_inventory.all.vars.cloudflare_ipv4_cidrs == output.cluster.edge.cloudflare_trust.ipv4_cidrs &&
      output.ansible_inventory.all.vars.cloudflare_ipv6_cidrs == output.cluster.edge.cloudflare_trust.ipv6_cidrs &&
      output.ansible_inventory.all.children.nomad_clients.children.general.hosts["general-1"].node_private_ip == "10.82.120.70" &&
      output.ansible_inventory.all.children.nomad_clients.children.general.hosts["general-2"].node_private_ip == "10.82.120.71"
    )
    error_message = "Private fallback must affect only general ingress binding while Ansible stays on fixed VPC addresses and worker stays empty."
  }

  assert {
    condition = (
      output.cluster.nodebalancer_backend_source_cidr == "192.168.255.0/24" &&
      length(output.cluster.edge.backend_endpoints) == 4 &&
      alltrue([for backend in values(output.cluster.edge.backend_endpoints) : contains(["192.168.128.21:80", "192.168.128.22:80", "192.168.128.21:443", "192.168.128.22:443"], backend.address) && backend.subnet_id == null]) &&
      output.nodebalancer == { present = true, value = module.edge["production"].nodebalancer } &&
      output.cluster.edge.cloudflare_trust.ipv4_cidrs == ["103.21.244.0/22", "173.245.48.0/20"] &&
      output.cluster.edge.cloudflare_trust.ipv6_cidrs == ["2400:cb00::/32", "2606:4700::/32"] &&
      output.dns_records == tomap({})
    )
    error_message = "Private fallback must use the fixed source CIDR and selected private backends while keeping trust, the non-null edge wrapper, and typed empty DNS."
  }
}

run "root_outputs_recovery_contract" {
  command = plan

  variables {
    deployment_name            = "example-recovery"
    vpc_cidr                   = "10.83.0.0/16"
    server_subnet_cidr         = "10.83.10.0/24"
    client_subnet_cidr         = "10.83.120.64/26"
    nodebalancer_vpc_ipv4_cidr = "10.83.120.64/30"
    client_pools = {
      general = { count = 0, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }
      worker  = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 }
    }
    dns_records   = {}
    recovery_only = true
  }

  assert {
    condition = (
      output.cluster.cluster_name == "example-nomad" &&
      output.cluster.deployment_name == "example-recovery" &&
      output.cluster.recovery_only == true &&
      output.cluster.edge.cloudflare_trust.ipv4_cidrs == tolist([]) &&
      output.cluster.edge.cloudflare_trust.ipv6_cidrs == tolist([]) &&
      output.cluster.edge.listener_endpoints == tomap({}) &&
      output.cluster.edge.backend_endpoints == tomap({}) &&
      output.ansible_inventory.all.vars == {
        cluster_name                     = "example-nomad"
        deployment_name                  = "example-recovery"
        region                           = "us-ord"
        recovery_only                    = true
        vpc_cidr                         = "10.83.0.0/16"
        server_subnet_cidr               = "10.83.10.0/24"
        client_subnet_cidr               = "10.83.120.64/26"
        management_ipv4_cidrs            = tolist(["198.51.100.10/32"])
        vault_ipv4_cidrs                 = tolist(["10.91.0.0/16"])
        nodebalancer_backend_mode        = "vpc"
        nodebalancer_backend_source_cidr = "10.83.120.64/30"
        nodebalancer_vpc_ipv4_cidr       = "10.83.120.64/30"
        cloudflare_ipv4_cidrs            = tolist([])
        cloudflare_ipv6_cidrs            = tolist([])
      } &&
      output.ansible_inventory.all.vars.cloudflare_ipv4_cidrs == output.cluster.edge.cloudflare_trust.ipv4_cidrs &&
      output.ansible_inventory.all.vars.cloudflare_ipv6_cidrs == output.cluster.edge.cloudflare_trust.ipv6_cidrs
    )
    error_message = "Recovery must retain split identities and typed empty edge trust, listener, and backend handoffs."
  }

  assert {
    condition = (
      toset(keys(output.nodes)) == toset(["server-1", "server-2", "server-3"]) &&
      output.nodes["server-1"].vpc_ipv4 == "10.83.10.10" &&
      output.nodes["server-2"].vpc_ipv4 == "10.83.10.11" &&
      output.nodes["server-3"].vpc_ipv4 == "10.83.10.12" &&
      output.nodes["server-1"].volume.id == 6001 &&
      output.nodes["server-2"].volume.id == 6002 &&
      output.nodes["server-3"].volume.id == 6003 &&
      alltrue([for key in ["server-1", "server-2", "server-3"] : output.nodes[key].volume.encryption == "enabled" && output.nodes[key].volume.size == 50 && output.nodes[key].volume.attached_instance_id == output.nodes[key].id]) &&
      toset(keys(output.ansible_inventory.all.children.nomad_servers.hosts)) == toset(["server-1", "server-2", "server-3"]) &&
      output.ansible_inventory.all.children.nomad_servers.hosts["server-1"].ansible_host == "10.83.10.10" &&
      output.ansible_inventory.all.children.nomad_servers.hosts["server-2"].ansible_host == "10.83.10.11" &&
      output.ansible_inventory.all.children.nomad_servers.hosts["server-3"].ansible_host == "10.83.10.12" &&
      alltrue([for key in ["server-1", "server-2", "server-3"] : output.ansible_inventory.all.children.nomad_servers.hosts[key].data_volume == output.nodes[key].volume]) &&
      output.ansible_inventory.all.children.nomad_clients.children.general.hosts == tomap({}) &&
      output.ansible_inventory.all.children.nomad_clients.children.worker.hosts == tomap({}) &&
      output.ansible_inventory.all.children.nomad_servers.hosts["server-1"].node_private_ip == "10.83.10.10" &&
      output.ansible_inventory.all.children.nomad_servers.hosts["server-2"].node_private_ip == "10.83.10.11" &&
      output.ansible_inventory.all.children.nomad_servers.hosts["server-3"].node_private_ip == "10.83.10.12"
    )
    error_message = "Recovery must expose exactly three volume-backed servers and both empty client inventory groups over VPC addresses."
  }

  assert {
    condition = (
      output.nodebalancer == { present = false, value = null } &&
      output.dns_records == tomap({}) &&
      output.firewall_ids == { server = 3001, general = 3002, worker = 3003, edge = null } &&
      output.placement_group_ids == { server = 4001, general = 4101, worker = 4102 }
    )
    error_message = "Recovery must persist the absent-edge wrapper, typed empty DNS, null edge firewall, role firewalls, and all unconditional placement IDs."
  }
}

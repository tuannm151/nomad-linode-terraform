import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.repository.test_layout import ROOT, active_hcl_tokens
from tests.repository.test_topology_contract import (
    EXPECTED_ROOT_OUTPUT_HEADERS,
    _assignment_values,
    _block_entries,
    assignments,
    blocks,
    contains_sequence,
)


EXPECTED_ROOT_OUTPUTS_HCL = r'''
output "cluster" {
  value = {
    cluster_name                         = var.cluster_name
    deployment_name                      = var.deployment_name
    region                               = var.region
    recovery_only                        = var.recovery_only
    identity_tags                        = local.identity_tags
    vpc                                  = module.fabric.vpc
    subnets                              = module.fabric.subnets
    nodebalancer_backend_mode            = var.nodebalancer_backend_mode
    nodebalancer_backend_source_cidr     = local.nodebalancer_backend_source_cidr
    edge = {
      cloudflare_trust = {
        ipv4_cidrs = coalesce(
          try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null),
          tolist([]),
        )
        ipv6_cidrs = coalesce(
          try(one(values(module.edge)).cloudflare_trust.ipv6_cidrs, null),
          tolist([]),
        )
      }
      listener_endpoints = coalesce(
        try(one(values(module.edge)).listener_endpoints, null),
        tomap({}),
      )
      backend_endpoints = coalesce(
        try(one(values(module.edge)).backend_endpoints, null),
        tomap({}),
      )
    }
  }
}

output "nodes" {
  value = merge(
    module.server_pool.server_nodes,
    {
      for key, node in module.client_pools["general"].client_nodes : key => merge(node, {
        ingress_bind_ip = var.nodebalancer_backend_mode == "vpc" ? node.vpc_ipv4 : node.private_ipv4
      })
    },
    module.client_pools["worker"].client_nodes,
  )
}

output "nodebalancer" {
  value = {
    present = length(module.edge) == 1
    value   = try(one(values(module.edge)).nodebalancer, null)
  }
}

output "dns_records" {
  value = coalesce(
    try(one(values(module.edge)).dns_records, null),
    tomap({}),
  )
}

output "firewall_ids" {
  value = {
    server  = module.firewalls.firewall_ids.server
    general = module.firewalls.firewall_ids.general
    worker  = module.firewalls.firewall_ids.worker
    edge    = try(one(values(module.edge)).nodebalancer.firewall_id, null)
  }
}

output "placement_group_ids" {
  value = {
    server  = module.server_pool.placement_group.id
    general = module.client_pools["general"].placement_group.id
    worker  = module.client_pools["worker"].placement_group.id
  }
}

output "ansible_inventory" {
  value = {
    all = {
      vars = {
        cluster_name                     = var.cluster_name
        deployment_name                  = var.deployment_name
        region                           = var.region
        recovery_only                    = var.recovery_only
        vpc_cidr                         = var.vpc_cidr
        server_subnet_cidr               = var.server_subnet_cidr
        client_subnet_cidr               = var.client_subnet_cidr
        management_ipv4_cidrs            = var.management_ipv4_cidrs
        vault_ipv4_cidrs                 = var.vault_ipv4_cidrs
        nodebalancer_backend_mode        = var.nodebalancer_backend_mode
        nodebalancer_backend_source_cidr = local.nodebalancer_backend_source_cidr
        nodebalancer_vpc_ipv4_cidr       = var.nodebalancer_vpc_ipv4_cidr

        cloudflare_ipv4_cidrs = coalesce(
          try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null),
          tolist([]),
        )
        cloudflare_ipv6_cidrs = coalesce(
          try(one(values(module.edge)).cloudflare_trust.ipv6_cidrs, null),
          tolist([]),
        )
      }
      children = {
        nomad_servers = {
          hosts = {
            for key, node in module.server_pool.server_nodes : key => {
              ansible_host    = node.vpc_ipv4
              node_private_ip = node.vpc_ipv4
              linode_id       = node.id
              linode_label    = node.label
              instance_key    = node.instance_key
              nomad_role      = node.role
              nomad_pool      = node.pool
              data_volume     = node.volume
            }
          }
        }
        nomad_clients = {
          children = {
            general = {
              hosts = {
                for key, node in module.client_pools["general"].client_nodes : key => {
                  ansible_host    = node.vpc_ipv4
                  node_private_ip = node.vpc_ipv4
                  linode_id       = node.id
                  linode_label    = node.label
                  instance_key    = node.instance_key
                  nomad_role      = node.role
                  nomad_pool      = node.pool
                  ingress_bind_ip = var.nodebalancer_backend_mode == "vpc" ? node.vpc_ipv4 : node.private_ipv4
                }
              }
            }
            worker = {
              hosts = {
                for key, node in module.client_pools["worker"].client_nodes : key => {
                  ansible_host    = node.vpc_ipv4
                  node_private_ip = node.vpc_ipv4
                  linode_id       = node.id
                  linode_label    = node.label
                  instance_key    = node.instance_key
                  nomad_role      = node.role
                  nomad_pool      = node.pool
                }
              }
            }
          }
        }
      }
    }
  }
}
'''

EXPECTED_LINODE_MOCK_HCL = r'''
mock_provider "linode" {
  override_during = plan

  mock_resource "linode_firewall" { defaults = { id = "3000" } }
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
  mock_resource "linode_nodebalancer_config" { defaults = { id = "7100" } }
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
'''

EXPECTED_CLOUDFLARE_MOCK_HCL = r'''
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
'''

EXPECTED_REGION_OVERRIDE_HCL = r'''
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
'''

EXPECTED_DEFAULT_VARIABLES_HCL = r'''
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
'''


def _single_body(source, kind, labels=()):
    matching = blocks(active_hcl_tokens(source), kind, labels)
    if len(matching) != 1:
        raise AssertionError(f"expected one {kind} {tuple(labels)} block")
    return matching[0]


EXPECTED_OUTPUT_BODIES = {
    labels[0]: body
    for kind, labels, body in _block_entries(active_hcl_tokens(EXPECTED_ROOT_OUTPUTS_HCL))
    if kind == "output"
}
EXPECTED_LINODE_MOCK_BODY = _single_body(
    EXPECTED_LINODE_MOCK_HCL, "mock_provider", ("linode",)
)
EXPECTED_CLOUDFLARE_MOCK_BODY = _single_body(
    EXPECTED_CLOUDFLARE_MOCK_HCL, "mock_provider", ("cloudflare",)
)
EXPECTED_REGION_OVERRIDE_BODY = _single_body(
    EXPECTED_REGION_OVERRIDE_HCL, "override_data"
)
EXPECTED_DEFAULT_VARIABLES_BODY = _single_body(
    EXPECTED_DEFAULT_VARIABLES_HCL, "variables"
)


class RootOutputContractTest(unittest.TestCase):
    """Exact active-HCL and runtime guardrails for the public root handoff."""

    maxDiff = None

    def tokens(self, relative_path):
        path = ROOT / relative_path
        self.assertTrue(path.is_file(), f"missing required Task 7 file: {relative_path}")
        return active_hcl_tokens(path.read_text())

    def single_block(self, tokens, kind, labels=()):
        matching = blocks(tokens, kind, labels)
        self.assertEqual(len(matching), 1, f"expected one {kind} {tuple(labels)} block")
        return matching[0]

    def output_body(self, name):
        return self.single_block(
            self.tokens("infrastructure/outputs.tf"), "output", (name,)
        )

    def assert_exact_output(self, name):
        self.assertEqual(self.output_body(name), EXPECTED_OUTPUT_BODIES[name])

    def test_root_output_surface_is_exact_and_isolated(self):
        outputs = self.tokens("infrastructure/outputs.tf")
        self.assertEqual(outputs, active_hcl_tokens(EXPECTED_ROOT_OUTPUTS_HCL))
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(outputs)],
            EXPECTED_ROOT_OUTPUT_HEADERS,
        )

        for path in sorted((ROOT / "infrastructure").glob("*.tf")):
            tokens = self.tokens(path.relative_to(ROOT).as_posix())
            output_headers = [
                (kind, labels)
                for kind, labels, _ in _block_entries(tokens)
                if kind == "output"
            ]
            self.assertEqual(
                output_headers,
                EXPECTED_ROOT_OUTPUT_HEADERS if path.name == "outputs.tf" else [],
                path.name,
            )
            self.assertEqual(blocks(tokens, "resource"), [], path.name)
            self.assertEqual(blocks(tokens, "check"), [], path.name)
            self.assertEqual(blocks(tokens, "provisioner"), [], path.name)
            self.assertEqual(
                blocks(tokens, "provider", ("external",)), [], path.name
            )

        forbidden = {
            "local_file",
            "local_sensitive_file",
            "terraform_data",
            "external",
        }
        self.assertTrue(forbidden.isdisjoint(outputs))
        self.assertEqual(blocks(outputs, "data"), [])
        self.assertEqual(blocks(outputs, "module"), [])
        self.assertEqual(blocks(outputs, "provider"), [])
        self.assertEqual(blocks(outputs, "locals"), [])

    def test_cluster_handoff_is_direct_and_recovery_safe(self):
        self.assert_exact_output("cluster")
        body = self.output_body("cluster")
        for expression in (
            "var.cluster_name",
            "var.deployment_name",
            "var.region",
            "var.recovery_only",
            "local.identity_tags",
            "module.fabric.vpc",
            "module.fabric.subnets",
            "var.nodebalancer_backend_mode",
            "local.nodebalancer_backend_source_cidr",
        ):
            self.assertTrue(contains_sequence(body, active_hcl_tokens(expression)))
        for field in (
            "cloudflare_trust.ipv4_cidrs",
            "cloudflare_trust.ipv6_cidrs",
            "listener_endpoints",
            "backend_endpoints",
        ):
            self.assertTrue(
                contains_sequence(
                    body,
                    active_hcl_tokens(
                        f"try(one(values(module.edge)).{field}, null)"
                    ),
                )
            )
        self.assertNotIn('"production"', body)
        self.assertTrue({"data", "resource", "query"}.isdisjoint(body))

    def test_nodes_merge_exact_child_maps_and_role_only_fields(self):
        self.assert_exact_output("nodes")
        body = self.output_body("nodes")
        self.assertEqual(body.count("merge"), 2)
        self.assertEqual(body.count("server_nodes"), 1)
        self.assertEqual(body.count("client_nodes"), 2)
        self.assertTrue(
            contains_sequence(
                body,
                active_hcl_tokens(
                    'var.nodebalancer_backend_mode == "vpc" ? node.vpc_ipv4 : node.private_ipv4'
                ),
            )
        )
        self.assertTrue(
            {"public_ipv4", "volume", "local", "server_nodes", "client_nodes"}
            .difference({"server_nodes", "client_nodes"})
            .isdisjoint(body)
        )

    def test_optional_edge_and_identity_ids_are_direct(self):
        for name in (
            "nodebalancer",
            "dns_records",
            "firewall_ids",
            "placement_group_ids",
        ):
            with self.subTest(output=name):
                self.assert_exact_output(name)
        wrapper = self.output_body("nodebalancer")
        self.assertTrue(
            contains_sequence(wrapper, active_hcl_tokens("length(module.edge) == 1"))
        )
        self.assertTrue(
            contains_sequence(
                wrapper,
                active_hcl_tokens(
                    "try(one(values(module.edge)).nodebalancer, null)"
                ),
            )
        )
        self.assertNotEqual(_assignment_values(wrapper, "value"), [["null"]])

    def test_ansible_inventory_is_private_grouped_and_json_only(self):
        self.assert_exact_output("ansible_inventory")
        body = self.output_body("ansible_inventory")
        for name in ("nomad_servers", "nomad_clients", "general", "worker"):
            self.assertIn(name, body)
        self.assertEqual(body.count("ansible_host"), 3)
        self.assertEqual(body.count("node_private_ip"), 3)
        self.assertEqual(body.count("data_volume"), 1)
        self.assertEqual(body.count("ingress_bind_ip"), 1)
        inventory_sources = (
            "cluster_name = var.cluster_name",
            "deployment_name = var.deployment_name",
            "region = var.region",
            "recovery_only = var.recovery_only",
            "vpc_cidr = var.vpc_cidr",
            "server_subnet_cidr = var.server_subnet_cidr",
            "client_subnet_cidr = var.client_subnet_cidr",
            "management_ipv4_cidrs = var.management_ipv4_cidrs",
            "vault_ipv4_cidrs = var.vault_ipv4_cidrs",
            "nodebalancer_backend_mode = var.nodebalancer_backend_mode",
            "nodebalancer_backend_source_cidr = local.nodebalancer_backend_source_cidr",
            "nodebalancer_vpc_ipv4_cidr = var.nodebalancer_vpc_ipv4_cidr",
            "try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null)",
            "try(one(values(module.edge)).cloudflare_trust.ipv6_cidrs, null)",
            "node_private_ip = node.vpc_ipv4",
        )
        for expression in inventory_sources:
            self.assertTrue(
                contains_sequence(body, active_hcl_tokens(expression)), expression
            )
        forbidden = {
            "public_ipv4",
            "token",
            "password",
            "secret",
            "private_key",
            "certificate",
            "authorized_keys",
            "linode_api_version",
            "user_data",
            "provider_credentials",
            "backend_credentials",
            "local_file",
            "local_sensitive_file",
        }
        self.assertTrue(forbidden.isdisjoint(body))

    def test_all_six_native_suites_have_identical_complete_mocks(self):
        suites = (
            "infrastructure/tests/validation.tftest.hcl",
            "infrastructure/tests/firewalls.tftest.hcl",
            "infrastructure/tests/server_pool.tftest.hcl",
            "infrastructure/tests/client_pool.tftest.hcl",
            "infrastructure/tests/edge.tftest.hcl",
            "infrastructure/tests/outputs.tftest.hcl",
        )
        for relative_path in suites:
            native = self.tokens(relative_path)
            self.assertEqual(
                self.single_block(native, "mock_provider", ("linode",)),
                EXPECTED_LINODE_MOCK_BODY,
                relative_path,
            )
            self.assertEqual(
                self.single_block(native, "mock_provider", ("cloudflare",)),
                EXPECTED_CLOUDFLARE_MOCK_BODY,
                relative_path,
            )
            self.assertEqual(
                self.single_block(native, "override_data"),
                EXPECTED_REGION_OVERRIDE_BODY,
                relative_path,
            )

        outputs = self.tokens("infrastructure/tests/outputs.tftest.hcl")
        self.assertEqual(
            self.single_block(outputs, "variables"), EXPECTED_DEFAULT_VARIABLES_BODY
        )
        expected_override_targets = [
            "module.fabric.linode_vpc.main",
            "module.fabric.linode_vpc_subnet.server",
            "module.fabric.linode_vpc_subnet.client",
            'module.firewalls.linode_firewall.role["server"]',
            'module.firewalls.linode_firewall.role["general"]',
            'module.firewalls.linode_firewall.role["worker"]',
            "module.server_pool.linode_placement_group.server",
            'module.client_pools["general"].linode_placement_group.pool',
            'module.client_pools["worker"].linode_placement_group.pool',
            'module.server_pool.linode_instance.server["server-1"]',
            'module.server_pool.linode_instance.server["server-2"]',
            'module.server_pool.linode_instance.server["server-3"]',
            'module.client_pools["general"].linode_instance.client["general-1"]',
            'module.client_pools["general"].linode_instance.client["general-2"]',
            'module.client_pools["worker"].linode_instance.client["worker-1"]',
            'module.server_pool.linode_volume.server_data["server-1"]',
            'module.server_pool.linode_volume.server_data["server-2"]',
            'module.server_pool.linode_volume.server_data["server-3"]',
        ]
        overrides = blocks(outputs, "override_resource")
        self.assertEqual(len(overrides), len(expected_override_targets))
        self.assertEqual(
            [_assignment_values(override, "target")[0] for override in overrides],
            [active_hcl_tokens(target) for target in expected_override_targets],
        )
        expected_override_values = [
            '{ id = "1001" }',
            '{ id = "2001" }',
            '{ id = "2002" }',
            '{ id = "3001" }',
            '{ id = "3002" }',
            '{ id = "3003" }',
            '{ id = "4001", is_compliant = true, members = [] }',
            '{ id = "4101", is_compliant = true, members = [] }',
            '{ id = "4102", is_compliant = true, members = [] }',
            '{ id = "5001", private_ip_address = "192.168.128.11" }',
            '{ id = "5002", private_ip_address = "192.168.128.12" }',
            '{ id = "5003", private_ip_address = "192.168.128.13" }',
            '{ id = "5101", private_ip_address = "192.168.128.21" }',
            '{ id = "5102", private_ip_address = "192.168.128.22" }',
            '{ id = "5201", private_ip_address = "192.168.128.31" }',
            '{ id = "6001", encryption = "enabled" }',
            '{ id = "6002", encryption = "enabled" }',
            '{ id = "6003", encryption = "enabled" }',
        ]
        self.assertEqual(
            [_assignment_values(override, "values")[0] for override in overrides],
            [active_hcl_tokens(value) for value in expected_override_values],
        )
        self.assertEqual(
            [labels[0] for kind, labels, _ in _block_entries(outputs) if kind == "run"],
            [
                "root_outputs_vpc_contract",
                "root_outputs_vpc_worker_contract",
                "root_outputs_private_ipv4_contract",
                "root_outputs_recovery_contract",
            ],
        )
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(outputs)],
            [
                ("mock_provider", ("linode",)),
                ("override_data", ()),
                ("mock_provider", ("cloudflare",)),
                *[("override_resource", ())] * 18,
                ("variables", ()),
                ("run", ("root_outputs_vpc_contract",)),
                ("run", ("root_outputs_vpc_worker_contract",)),
                ("run", ("root_outputs_private_ipv4_contract",)),
                ("run", ("root_outputs_recovery_contract",)),
            ],
        )
        runs = {
            labels[0]: body
            for kind, labels, body in _block_entries(outputs)
            if kind == "run"
        }
        run_specs = {
            "root_outputs_vpc_contract": {
                "headers": [("assert", ())] * 4,
                "variables": None,
                "sequences": (
                    'output.cluster.vpc == module.fabric.vpc',
                    'output.cluster.edge.listener_endpoints == module.edge["production"].listener_endpoints',
                    'toset(keys(output.nodes)) == toset(["server-1", "server-2", "server-3", "general-1", "general-2"])',
                    'alltrue([for key in ["server-1", "server-2", "server-3"] : !can(output.nodes[key].ingress_bind_ip)])',
                    'alltrue([for key in ["general-1", "general-2"] : !can(output.nodes[key].volume)])',
                    'output.nodebalancer == { present = true, value = module.edge["production"].nodebalancer }',
                    'output.firewall_ids == { server = 3001, general = 3002, worker = 3003, edge = 3000 }',
                    'output.placement_group_ids == { server = 4001, general = 4101, worker = 4102 }',
                    'output.ansible_inventory.all.children.nomad_clients.children.worker.hosts == tomap({})',
                    '''output.ansible_inventory.all.vars == {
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
}''',
                    "output.ansible_inventory.all.vars.cloudflare_ipv4_cidrs == output.cluster.edge.cloudflare_trust.ipv4_cidrs",
                    "output.ansible_inventory.all.vars.cloudflare_ipv6_cidrs == output.cluster.edge.cloudflare_trust.ipv6_cidrs",
                    'server-1 = { ansible_host = "10.82.10.10", node_private_ip = "10.82.10.10", linode_id = 5001',
                    'server-2 = { ansible_host = "10.82.10.11", node_private_ip = "10.82.10.11", linode_id = 5002',
                    'server-3 = { ansible_host = "10.82.10.12", node_private_ip = "10.82.10.12", linode_id = 5003',
                    'general-1 = { ansible_host = "10.82.120.70", node_private_ip = "10.82.120.70", linode_id = 5101',
                    'general-2 = { ansible_host = "10.82.120.71", node_private_ip = "10.82.120.71", linode_id = 5102',
                ),
            },
            "root_outputs_vpc_worker_contract": {
                "headers": [("variables", ()), ("assert", ()), ("assert", ())],
                "variables": r'''{
  client_pools = {
    general = { count = 2, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }
    worker  = { count = 1, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 }
  }
}''',
                "sequences": (
                    'output.nodes["worker-1"] == { id = 5201',
                    '!can(output.nodes["worker-1"].volume)',
                    '!can(output.nodes["worker-1"].ingress_bind_ip)',
                    'output.placement_group_ids.general == 4101',
                    'output.placement_group_ids.worker == 4102',
                    'worker-1 = { ansible_host = "10.82.120.96", node_private_ip = "10.82.120.96", linode_id = 5201',
                    '''output.ansible_inventory.all.vars == {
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
}''',
                    "output.ansible_inventory.all.vars.cloudflare_ipv4_cidrs == output.cluster.edge.cloudflare_trust.ipv4_cidrs",
                    "output.ansible_inventory.all.vars.cloudflare_ipv6_cidrs == output.cluster.edge.cloudflare_trust.ipv6_cidrs",
                ),
            },
            "root_outputs_private_ipv4_contract": {
                "headers": [("variables", ()), ("assert", ()), ("assert", ())],
                "variables": r'''{
  nodebalancer_backend_mode  = "private_ipv4"
  nodebalancer_vpc_ipv4_cidr = null
  linode_api_version         = "v4"
  dns_records                = {}
}''',
                "sequences": (
                    'output.nodes["general-1"].ingress_bind_ip == "192.168.128.21"',
                    'hosts["general-1"].ansible_host == "10.82.120.70"',
                    'output.cluster.nodebalancer_backend_source_cidr == "192.168.255.0/24"',
                    "length(output.cluster.edge.backend_endpoints) == 4",
                    'backend.subnet_id == null',
                    'output.nodebalancer == { present = true, value = module.edge["production"].nodebalancer }',
                    'output.dns_records == tomap({})',
                    '''output.ansible_inventory.all.vars == {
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
}''',
                    "output.ansible_inventory.all.vars.cloudflare_ipv4_cidrs == output.cluster.edge.cloudflare_trust.ipv4_cidrs",
                    "output.ansible_inventory.all.vars.cloudflare_ipv6_cidrs == output.cluster.edge.cloudflare_trust.ipv6_cidrs",
                    'hosts["general-1"].node_private_ip == "10.82.120.70"',
                    'hosts["general-2"].node_private_ip == "10.82.120.71"',
                ),
            },
            "root_outputs_recovery_contract": {
                "headers": [("variables", ()), ("assert", ()), ("assert", ()), ("assert", ())],
                "variables": r'''{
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
}''',
                "sequences": (
                    'output.cluster.cluster_name == "example-nomad"',
                    'output.cluster.deployment_name == "example-recovery"',
                    'output.cluster.edge.cloudflare_trust.ipv4_cidrs == tolist([])',
                    'toset(keys(output.nodes)) == toset(["server-1", "server-2", "server-3"])',
                    'alltrue([for key in ["server-1", "server-2", "server-3"] : output.nodes[key].volume.encryption == "enabled" && output.nodes[key].volume.size == 50 && output.nodes[key].volume.attached_instance_id == output.nodes[key].id])',
                    'hosts["server-1"].ansible_host == "10.83.10.10"',
                    'alltrue([for key in ["server-1", "server-2", "server-3"] : output.ansible_inventory.all.children.nomad_servers.hosts[key].data_volume == output.nodes[key].volume])',
                    'children.general.hosts == tomap({})',
                    'children.worker.hosts == tomap({})',
                    'output.nodebalancer == { present = false, value = null }',
                    'output.firewall_ids == { server = 3001, general = 3002, worker = 3003, edge = null }',
                    'output.placement_group_ids == { server = 4001, general = 4101, worker = 4102 }',
                    '''output.ansible_inventory.all.vars == {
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
}''',
                    "output.ansible_inventory.all.vars.cloudflare_ipv4_cidrs == output.cluster.edge.cloudflare_trust.ipv4_cidrs",
                    "output.ansible_inventory.all.vars.cloudflare_ipv6_cidrs == output.cluster.edge.cloudflare_trust.ipv6_cidrs",
                    'hosts["server-1"].node_private_ip == "10.83.10.10"',
                    'hosts["server-2"].node_private_ip == "10.83.10.11"',
                    'hosts["server-3"].node_private_ip == "10.83.10.12"',
                ),
            },
        }
        for name, spec in run_specs.items():
            run = runs[name]
            self.assertEqual(assignments(run), [("command", ["plan"])], name)
            self.assertEqual(
                [(kind, labels) for kind, labels, _ in _block_entries(run)],
                spec["headers"],
                name,
            )
            self.assertEqual(blocks(run, "override_resource"), [], name)
            self.assertEqual(blocks(run, "override_data"), [], name)
            if spec["variables"] is None:
                self.assertEqual(blocks(run, "variables"), [], name)
            else:
                expected_variables = _single_body(
                    f"variables {spec['variables']}", "variables"
                )
                self.assertEqual(
                    self.single_block(run, "variables"), expected_variables, name
                )
            for assertion in blocks(run, "assert"):
                self.assertEqual(
                    [name for name, _ in assignments(assertion)],
                    ["condition", "error_message"],
                    name,
                )
            for sequence in spec["sequences"]:
                self.assertTrue(
                    contains_sequence(run, active_hcl_tokens(sequence)),
                    f"{name} is missing native behavior: {sequence}",
                )


class RootOutputRuntimeContractTest(unittest.TestCase):
    maxDiff = None

    def run_terraform(self, terraform, cwd, *arguments):
        result = subprocess.run(
            [str(terraform), *arguments],
            cwd=cwd,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"terraform {' '.join(arguments)} failed:\n{result.stderr}",
        )
        return result.stdout

    def test_provider_free_state_and_cli_keep_all_seven_outputs_in_recovery(self):
        terraform = Path("/tmp/terraform-1.15.5/terraform")
        self.assertTrue(terraform.is_file(), "Terraform 1.15.5 binary is required")
        version = subprocess.run(
            [str(terraform), "version", "-json"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertEqual(json.loads(version.stdout)["terraform_version"], "1.15.5")

        root_hcl = r'''
terraform { required_version = ">= 1.15.5, < 1.16.0" }
variable "recovery_only" { type = bool }
module "edge" {
  source   = "./edge"
  for_each = var.recovery_only ? {} : { production = true }
}
output "cluster" { value = { fixture = "provider-free" } }
output "nodes" { value = tomap({}) }
output "nodebalancer" {
  value = {
    present = length(module.edge) == 1
    value   = try(one(values(module.edge)).nodebalancer, null)
  }
}
output "dns_records" { value = tomap({}) }
output "firewall_ids" { value = { server = 1, general = 2, worker = 3, edge = null } }
output "placement_group_ids" { value = { server = 4, general = 5, worker = 6 } }
output "ansible_inventory" {
  value = {
    all = {
      children = {
        nomad_servers = { hosts = tomap({}) }
        nomad_clients = {
          children = {
            general = { hosts = tomap({}) }
            worker  = { hosts = tomap({}) }
          }
        }
      }
    }
  }
}
'''
        edge_hcl = r'''
output "nodebalancer" {
  value = { id = 7000, ipv4 = "203.0.113.80" }
}
'''
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            (fixture / "edge").mkdir()
            (fixture / "main.tf").write_text(root_hcl)
            (fixture / "edge" / "main.tf").write_text(edge_hcl)
            self.run_terraform(
                terraform, fixture, "init", "-backend=false", "-input=false"
            )
            self.run_terraform(
                terraform,
                fixture,
                "apply",
                "-auto-approve",
                "-input=false",
                "-var=recovery_only=true",
            )
            aggregate = json.loads(
                self.run_terraform(terraform, fixture, "output", "-json")
            )
            named = json.loads(
                self.run_terraform(
                    terraform, fixture, "output", "-json", "nodebalancer"
                )
            )

        self.assertEqual(
            sorted(aggregate),
            [
                "ansible_inventory",
                "cluster",
                "dns_records",
                "firewall_ids",
                "nodebalancer",
                "nodes",
                "placement_group_ids",
            ],
        )
        self.assertTrue(all(entry["sensitive"] is False for entry in aggregate.values()))
        expected = {"present": False, "value": None}
        self.assertEqual(aggregate["nodebalancer"]["value"], expected)
        self.assertEqual(named, expected)


class RootOutputMutationTest(unittest.TestCase):
    """Mutation guards prove exact expressions cannot be satisfied by decoys."""

    def source_tokens(self, relative_path):
        path = ROOT / relative_path
        if not path.is_file():
            self.skipTest(f"mutation fixture awaits Task 7 product file: {relative_path}")
        return active_hcl_tokens(path.read_text())

    def contract(self, method_name, overrides):
        contract = RootOutputContractTest(method_name)
        contract.tokens = lambda path: overrides.get(path, self.source_tokens(path))
        return contract

    def assert_rejects(self, method_name, relative_path, mutated):
        with self.assertRaises(AssertionError):
            getattr(self.contract(method_name, {relative_path: mutated}), method_name)()

    @staticmethod
    def replace_once(tokens, old, new):
        old = list(old)
        new = list(new)
        for index in range(len(tokens) - len(old) + 1):
            if tokens[index : index + len(old)] == old:
                return [*tokens[:index], *new, *tokens[index + len(old) :]]
        raise AssertionError(f"missing mutation source: {old}")

    @staticmethod
    def replace_last_once(tokens, old, new):
        old = list(old)
        new = list(new)
        for index in range(len(tokens) - len(old), -1, -1):
            if tokens[index : index + len(old)] == old:
                return [*tokens[:index], *new, *tokens[index + len(old) :]]
        raise AssertionError(f"missing mutation source: {old}")

    @staticmethod
    def replace_nth_once(tokens, old, new, occurrence, *, expected_occurrences):
        starts = [
            index
            for index in range(len(tokens) - len(old) + 1)
            if tokens[index : index + len(old)] == old
        ]
        if len(starts) != expected_occurrences:
            raise AssertionError(
                f"expected {expected_occurrences} mutation sources, found {len(starts)}: {old}"
            )
        if occurrence < 0 or occurrence >= len(starts):
            raise AssertionError(f"invalid mutation occurrence {occurrence}: {old}")
        start = starts[occurrence]
        return [*tokens[:start], *new, *tokens[start + len(old) :]]

    def test_surface_mutations_and_decoys_are_rejected(self):
        method = "test_root_output_surface_is_exact_and_isolated"
        path = "infrastructure/outputs.tf"
        source = self.source_tokens(path)
        entries = _block_entries(source)
        reordered = []
        for kind, labels, body in [entries[1], entries[0], *entries[2:]]:
            reordered.extend(
                [kind, *(f'"{label}"' for label in labels), "{", *body, "}"]
            )
        fixtures = (
            [*source, *active_hcl_tokens('output "eighth" { value = {} }')],
            [*source, *active_hcl_tokens('output "cluster" { value = {} }')],
            self.replace_once(source, ['"nodes"'], ['"machines"']),
            reordered,
            self.replace_once(
                source,
                active_hcl_tokens('output "cluster"'),
                active_hcl_tokens('output "nodes"'),
            ),
            self.replace_once(
                source,
                ["value", "=", "{"],
                ["sensitive", "=", "true", "value", "=", "{"],
            ),
            [*source, *active_hcl_tokens('resource "local_file" "inventory" {}')],
            [*source, *active_hcl_tokens('resource "local_sensitive_file" "inventory" {}')],
            [*source, *active_hcl_tokens('resource "terraform_data" "inventory" {}')],
            [*source, *active_hcl_tokens('data "linode_instances" "nodes" {}')],
            [*source, *active_hcl_tokens('module "rebuild" { source = "./modules/fabric" }')],
            [*source, *active_hcl_tokens('lifecycle { prevent_destroy = true }')],
            [*source, *active_hcl_tokens('dynamic "unsafe" { for_each = [] content {} }')],
            [*source, *active_hcl_tokens('provisioner "local-exec" { command = "true" }')],
        )
        for index, mutated in enumerate(fixtures):
            with self.subTest(mutation=index):
                self.assert_rejects(method, path, mutated)

        hidden_path = "infrastructure/backend.tf"
        hidden = [
            *self.source_tokens(hidden_path),
            *active_hcl_tokens('output "safe" { value = {} }'),
        ]
        self.assert_rejects(method, hidden_path, hidden)

        provider_path = "infrastructure/providers.tf"
        external_provider = [
            *self.source_tokens(provider_path),
            *active_hcl_tokens('provider "external" {}'),
        ]
        self.assert_rejects(method, provider_path, external_provider)

        comments = active_hcl_tokens(r'''# output "cluster" { value = "fake" }
locals { note = <<EOT
output "nodes" { value = "fake" }
EOT
}''')
        self.assertNotIn("output", comments)
        without_wrapper = self.replace_once(
            source,
            [
                "value",
                "=",
                "{",
                "present",
                "=",
                "length",
                "(",
                "module",
                ".",
                "edge",
                ")",
                "=",
                "=",
                "1",
                "value",
                "=",
                "try",
                "(",
                "one",
                "(",
                "values",
                "(",
                "module",
                ".",
                "edge",
                ")",
                ")",
                ".",
                "nodebalancer",
                ",",
                "null",
                ")",
                "}",
            ],
            ["value", "=", "null"],
        )
        fake_contract = active_hcl_tokens(r'''# value = { present = length(module.edge) == 1 value = try(one(values(module.edge)).nodebalancer, null) }
locals { note = <<EOT
value = { present = length(module.edge) == 1 value = try(one(values(module.edge)).nodebalancer, null) }
EOT
}''')
        self.assert_rejects(method, path, [*without_wrapper, *fake_contract])

    def test_cluster_optional_handoff_mutations_are_rejected(self):
        method = "test_cluster_handoff_is_direct_and_recovery_safe"
        path = "infrastructure/outputs.tf"
        source = self.source_tokens(path)
        cases = (
            ("one(values(module.edge))", "values(module.edge)"),
            ("values(module.edge)", "module.edge"),
            ("try(one(values(module.edge)).listener_endpoints, null)", "one(values(module.edge)).listener_endpoints"),
            ("try(one(values(module.edge)).backend_endpoints, null)", "try(one(values(module.edge)).backend_endpoints, {})"),
            ('module.edge', 'module.edge["production"]'),
            ("tolist([])", "[]"),
            ("tomap({})", "{}"),
            ("cloudflare_trust.ipv4_cidrs", "cloudflare_trust.ipv6_cidrs"),
            ("cloudflare_trust.ipv6_cidrs", "cloudflare_trust.ipv4_cidrs"),
            ("listener_endpoints", "listeners"),
            ("backend_endpoints", "backends"),
        )
        for old, new in cases:
            with self.subTest(old=old, new=new):
                self.assert_rejects(
                    method,
                    path,
                    self.replace_once(
                        source, active_hcl_tokens(old), active_hcl_tokens(new)
                    ),
                )
        hardcoded = self.replace_once(
            source,
            active_hcl_tokens(
                "try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null)"
            ),
            active_hcl_tokens('["0.0.0.0/0"]'),
        )
        hardcoded.extend(
            active_hcl_tokens(
                'output "decoy" { value = try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null) }'
            )
        )
        self.assert_rejects(method, path, hardcoded)

    def test_node_role_mutations_and_nested_decoys_are_rejected(self):
        method = "test_nodes_merge_exact_child_maps_and_role_only_fields"
        path = "infrastructure/outputs.tf"
        source = self.source_tokens(path)
        cases = (
            ("module.server_pool.server_nodes", "local.server_nodes"),
            ('module.client_pools["general"].client_nodes', "local.client_nodes"),
            ('module.client_pools["worker"].client_nodes', 'module.client_pools["general"].client_nodes'),
            ('node.vpc_ipv4 : node.private_ipv4', 'node.vpc_ipv4 : node.vpc_ipv4'),
            ("ingress_bind_ip", "public_ipv4"),
            ("ingress_bind_ip", "volume"),
            (
                'module.client_pools["worker"].client_nodes',
                '{ for key, node in module.client_pools["worker"].client_nodes : key => merge(node, { ingress_bind_ip = node.vpc_ipv4 }) }',
            ),
            (
                "module.server_pool.server_nodes",
                "{ for key, node in module.server_pool.server_nodes : key => merge(node, { ingress_bind_ip = node.vpc_ipv4 }) }",
            ),
        )
        for old, new in cases:
            mutated = self.replace_once(
                source, active_hcl_tokens(old), active_hcl_tokens(new)
            )
            mutated.extend(
                active_hcl_tokens(
                    'output "decoy" { value = { ingress_bind_ip = var.nodebalancer_backend_mode == "vpc" ? node.vpc_ipv4 : node.private_ipv4 } }'
                )
            )
            self.assert_rejects(method, path, mutated)

    def test_wrapper_and_direct_id_mutations_are_rejected(self):
        method = "test_optional_edge_and_identity_ids_are_direct"
        path = "infrastructure/outputs.tf"
        source = self.source_tokens(path)
        cases = (
            ('value = { present = length(module.edge) == 1 value = try(one(values(module.edge)).nodebalancer, null) }', 'value = try(one(values(module.edge)).nodebalancer, null)'),
            ("length(module.edge) == 1", "!var.recovery_only"),
            ("length(module.edge) == 1", "true"),
            ("present = length(module.edge) == 1", "available = length(module.edge) == 1"),
            ("value   = try(one(values(module.edge)).nodebalancer, null)", "value = try(one(values(module.edge)).nodebalancer, null) extra = null"),
            ("module.firewalls.firewall_ids.server", "3001"),
            ("module.server_pool.placement_group.id", "4001"),
            ('module.client_pools["general"].placement_group.id', 'module.client_pools["worker"].placement_group.id'),
        )
        for old, new in cases:
            mutated = self.replace_once(
                source, active_hcl_tokens(old), active_hcl_tokens(new)
            )
            mutated.extend(
                active_hcl_tokens(
                    'output "decoy" { value = { present = length(module.edge) == 1 id = module.server_pool.placement_group.id } }'
                )
            )
            self.assert_rejects(method, path, mutated)

    def test_inventory_hierarchy_address_field_and_secret_mutations_are_rejected(self):
        method = "test_ansible_inventory_is_private_grouped_and_json_only"
        path = "infrastructure/outputs.tf"
        source = self.source_tokens(path)
        decoy = active_hcl_tokens(r'''# Correct inventory expressions outside the owned output must not satisfy the contract.
output "inventory_decoy" {
  value = {
    cluster_name                     = var.cluster_name
    deployment_name                  = var.deployment_name
    region                           = var.region
    recovery_only                    = var.recovery_only
    vpc_cidr                         = var.vpc_cidr
    server_subnet_cidr               = var.server_subnet_cidr
    client_subnet_cidr               = var.client_subnet_cidr
    management_ipv4_cidrs            = var.management_ipv4_cidrs
    vault_ipv4_cidrs                 = var.vault_ipv4_cidrs
    nodebalancer_backend_mode        = var.nodebalancer_backend_mode
    nodebalancer_backend_source_cidr = local.nodebalancer_backend_source_cidr
    nodebalancer_vpc_ipv4_cidr       = var.nodebalancer_vpc_ipv4_cidr
    cloudflare_ipv4_cidrs = coalesce(
      try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null),
      tolist([]),
    )
    cloudflare_ipv6_cidrs = coalesce(
      try(one(values(module.edge)).cloudflare_trust.ipv6_cidrs, null),
      tolist([]),
    )
    ansible_host    = node.vpc_ipv4
    node_private_ip = node.vpc_ipv4
    linode_label    = node.label
    nomad_pool      = node.pool
    data_volume     = node.volume
  }
}
locals {
  inventory_decoy = <<EOT
cluster_name = var.cluster_name
node_private_ip = node.vpc_ipv4
EOT
}
''')

        def assert_inventory_rejects(mutated):
            self.assert_rejects(method, path, [*mutated, *decoy])

        hierarchy_cases = (
            ("nomad_servers", "servers"),
            ("nomad_clients", "clients"),
            ('for key, node in module.server_pool.server_nodes : key', 'for key, node in module.server_pool.server_nodes : node.label'),
            ("ansible_host = node.vpc_ipv4", "ansible_host = node.private_ipv4"),
            ("worker = {", "workers = {"),
            ("data_volume  = node.volume", "data_volume = null"),
            ("ingress_bind_ip", "certificate"),
            ("linode_label", "token"),
            ("instance_key", "authorized_keys"),
        )
        for old, new in hierarchy_cases:
            with self.subTest(old=old, new=new):
                mutated = self.replace_last_once(
                    source, active_hcl_tokens(old), active_hcl_tokens(new)
                )
                assert_inventory_rejects(mutated)

        inventory_cases = (
            ("cluster_name = var.cluster_name", "cluster_name = var.deployment_name"),
            ("deployment_name = var.deployment_name", "deployment_name = var.cluster_name"),
            ("region = var.region", 'region = "us-ord"'),
            ("recovery_only = var.recovery_only", "recovery_only = false"),
            ("vpc_cidr = var.vpc_cidr", 'vpc_cidr = "0.0.0.0/0"'),
            (
                "server_subnet_cidr = var.server_subnet_cidr",
                "server_subnet_cidr = var.client_subnet_cidr",
            ),
            (
                "client_subnet_cidr = var.client_subnet_cidr",
                "client_subnet_cidr = var.server_subnet_cidr",
            ),
            (
                "management_ipv4_cidrs = var.management_ipv4_cidrs",
                'management_ipv4_cidrs = ["0.0.0.0/0"]',
            ),
            (
                "vault_ipv4_cidrs = var.vault_ipv4_cidrs",
                "vault_ipv4_cidrs = var.management_ipv4_cidrs",
            ),
            (
                "nodebalancer_backend_mode = var.nodebalancer_backend_mode",
                'nodebalancer_backend_mode = "vpc"',
            ),
            (
                "nodebalancer_backend_source_cidr = local.nodebalancer_backend_source_cidr",
                "nodebalancer_backend_source_cidr = var.nodebalancer_vpc_ipv4_cidr",
            ),
            (
                "nodebalancer_vpc_ipv4_cidr = var.nodebalancer_vpc_ipv4_cidr",
                "nodebalancer_vpc_ipv4_cidr = local.nodebalancer_backend_source_cidr",
            ),
            (
                "try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null)",
                'try(module.edge["production"].cloudflare_trust.ipv4_cidrs, null)',
            ),
            (
                "try(one(values(module.edge)).cloudflare_trust.ipv6_cidrs, null)",
                "try(one(values(module.edge)).cloudflare_ipv6_cidrs, null)",
            ),
            ("node_private_ip = node.vpc_ipv4", "node_private_ip = node.private_ipv4"),
            ("node_private_ip = node.vpc_ipv4", "private_ip = node.vpc_ipv4"),
            ("linode_label = node.label", "authorized_keys = var.authorized_keys"),
            ("nomad_pool = node.pool", "server_pool = var.server_pool"),
        )
        for old, new in inventory_cases:
            with self.subTest(old=old, new=new):
                assert_inventory_rejects(
                    self.replace_last_once(
                        source, active_hcl_tokens(old), active_hcl_tokens(new)
                    )
                )

        formatted_ipv4_fallback = r'''coalesce(
  try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null),
  tolist([]),
)'''
        weakened_ipv4_fallback = r'''coalesce(
  try(one(values(module.edge)).cloudflare_trust.ipv4_cidrs, null),
  [],
)'''
        additional_cases = (
            (formatted_ipv4_fallback, weakened_ipv4_fallback),
            ("vault_ipv4_cidrs = var.vault_ipv4_cidrs", ""),
            (
                "vars = { cluster_name = var.cluster_name",
                "vars = { extra = true cluster_name = var.cluster_name",
            ),
            (
                formatted_ipv4_fallback,
                'tolist(["0.0.0.0/0"])',
            ),
            (
                r'''coalesce(
  try(one(values(module.edge)).cloudflare_trust.ipv6_cidrs, null),
  tolist([]),
)''',
                r'''coalesce(
  try(one(values(module.edge)).cloudflare_trust.ipv6_cidrs, null),
  tomap({}),
)''',
            ),
        )
        for old, new in additional_cases:
            with self.subTest(old=old, new=new):
                assert_inventory_rejects(
                    self.replace_last_once(
                        source, active_hcl_tokens(old), active_hcl_tokens(new)
                    )
                )

        node_private = active_hcl_tokens("node_private_ip = node.vpc_ipv4")
        for occurrence in range(3):
            with self.subTest(node_private_removal=occurrence):
                assert_inventory_rejects(
                    self.replace_nth_once(
                        source,
                        node_private,
                        [],
                        occurrence,
                        expected_occurrences=3,
                    )
                )

    def test_native_output_behavior_and_fixture_drift_is_rejected(self):
        method = "test_all_six_native_suites_have_identical_complete_mocks"
        path = "infrastructure/tests/outputs.tftest.hcl"
        source = self.source_tokens(path)
        cases = (
            ("command = plan", "command = apply"),
            (
                "output.cluster.vpc == module.fabric.vpc",
                "true",
            ),
            (
                'output.nodes["general-1"].ingress_bind_ip == "192.168.128.21"',
                'output.nodes["general-1"].ingress_bind_ip == "10.82.120.70"',
            ),
            (
                "output.nodebalancer == { present = false, value = null }",
                "output.nodebalancer == { present = true, value = null }",
            ),
            (
                'alltrue([for key in ["server-1", "server-2", "server-3"] : output.ansible_inventory.all.children.nomad_servers.hosts[key].data_volume == output.nodes[key].volume])',
                "true",
            ),
            (
                '{ id = "5201", private_ip_address = "192.168.128.31" }',
                '{ id = "5201", private_ip_address = "203.0.113.31" }',
            ),
        )
        for old, new in cases:
            with self.subTest(old=old):
                self.assert_rejects(
                    method,
                    path,
                    self.replace_once(
                        source, active_hcl_tokens(old), active_hcl_tokens(new)
                    ),
                )

        production_vars = active_hcl_tokens(r'''output.ansible_inventory.all.vars == {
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
}''')
        for occurrence in range(2):
            with self.subTest(production_vars=occurrence):
                self.assert_rejects(
                    method,
                    path,
                    self.replace_nth_once(
                        source,
                        production_vars,
                        active_hcl_tokens("true"),
                        occurrence,
                        expected_occurrences=2,
                    ),
                )

        native_cases = (
            (
                'output.ansible_inventory.all.children.nomad_clients.children.general.hosts["general-1"].node_private_ip == "10.82.120.70"',
                'output.ansible_inventory.all.children.nomad_clients.children.general.hosts["general-1"].node_private_ip == "192.168.128.21"',
            ),
            (
                'nodebalancer_backend_source_cidr = "10.83.120.64/30"',
                "nodebalancer_backend_source_cidr = null",
            ),
            (
                "cloudflare_ipv4_cidrs = tolist([])",
                "cloudflare_ipv4_cidrs = {}",
            ),
        )
        for old, new in native_cases:
            with self.subTest(old=old):
                self.assert_rejects(
                    method,
                    path,
                    self.replace_once(
                        source, active_hcl_tokens(old), active_hcl_tokens(new)
                    ),
                )
        self.assert_rejects(
            method,
            path,
            [*source, *active_hcl_tokens('run "fifth" { command = plan }')],
        )


if __name__ == "__main__":
    unittest.main()

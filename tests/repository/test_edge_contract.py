import json
import unittest

from tests.repository.test_layout import ROOT, active_hcl_tokens
from tests.repository.test_topology_contract import (
    EXPECTED_ROOT_OUTPUT_HEADERS,
    _assignment_values,
    _block_entries,
    assignments,
    blocks,
)


ROOT_ENTRIES = [
    ("data", ("linode_region", "selected")),
    ("module", ("fabric",)),
    ("module", ("firewalls",)),
    ("module", ("server_pool",)),
    ("module", ("client_pools",)),
    ("module", ("edge",)),
]

GENERAL_NODES_TYPE = active_hcl_tokens(
    """map(object({
  id = number
  label = string
  role = string
  pool = string
  instance_key = string
  subnet_id = number
  vpc_ipv4 = string
  private_ipv4 = string
}))"""
)

IDENTITY_TAGS_VALIDATION = active_hcl_tokens(
    '''length(var.identity_tags) == 2 && sort(distinct(var.identity_tags)) == sort([
  "nomad-cluster:${var.cluster_name}",
  "nomad-deployment:${var.deployment_name}",
])'''
)

GENERAL_NODES_VALIDATION = active_hcl_tokens(
    '''try(
  length(var.general_nodes) >= 2 && length(var.general_nodes) <= 5 &&
  toset(keys(var.general_nodes)) == toset([
    for index in range(length(var.general_nodes)) : "general-${index + 1}"
  ]) &&
  alltrue([for key, node in var.general_nodes :
    floor(node.id) == node.id && node.id > 0 &&
    node.label == "${var.deployment_name}-${key}" &&
    node.role == "client" && node.pool == "general" && node.instance_key == key &&
    floor(node.subnet_id) == node.subnet_id && node.subnet_id == var.client_subnet_id &&
    length(split(".", node.vpc_ipv4)) == 4 && cidrhost("${node.vpc_ipv4}/32", 0) == node.vpc_ipv4 &&
    length(split(".", node.private_ipv4)) == 4 && cidrhost("${node.private_ipv4}/32", 0) == node.private_ipv4
  ]),
  false,
)'''
)

BACKEND_SOURCE_VALIDATION = active_hcl_tokens(
    '''try(
  can(cidrhost(var.nodebalancer_backend_source_cidr, 0)) &&
  length(split(".", cidrhost(var.nodebalancer_backend_source_cidr, 0))) == 4 &&
  split("/", var.nodebalancer_backend_source_cidr)[0] == cidrhost(var.nodebalancer_backend_source_cidr, 0) &&
  tonumber(split("/", var.nodebalancer_backend_source_cidr)[1]) > 0,
  false,
)'''
)

VPC_CIDR_VALIDATION = active_hcl_tokens(
    '''var.nodebalancer_backend_mode == "vpc" ? try(
  var.nodebalancer_vpc_ipv4_cidr != null &&
  can(cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0)) &&
  length(split(".", cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0))) == 4 &&
  split("/", var.nodebalancer_vpc_ipv4_cidr)[0] == cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0) &&
  tonumber(split("/", var.nodebalancer_vpc_ipv4_cidr)[1]) == 30 &&
  var.nodebalancer_backend_source_cidr == var.nodebalancer_vpc_ipv4_cidr,
  false,
) : (
  var.nodebalancer_vpc_ipv4_cidr == null &&
  var.nodebalancer_backend_source_cidr == "192.168.255.0/24"
)'''
)

DNS_VALIDATION = active_hcl_tokens(
    '''try(
  alltrue([for key, record in var.dns_records :
    trimspace(key) != "" && trimspace(record.zone_id) != "" && trimspace(record.name) != ""
  ]) &&
  length(distinct([for record in values(var.dns_records) :
    jsonencode([record.zone_id, lower(record.name)])
  ])) == length(var.dns_records),
  false,
)'''
)

BACKENDS_LOCAL = active_hcl_tokens(
    '''merge([
  for listener_key in sort(keys(local.listeners)) : {
    for node_key in sort(keys(var.general_nodes)) :
    "${listener_key}/${node_key}" => {
      listener_key  = listener_key
      listener_port = local.listeners[listener_key].port
      node_key       = node_key
      node           = var.general_nodes[node_key]
      address        = var.nodebalancer_backend_mode == "vpc" ? var.general_nodes[node_key].vpc_ipv4 : var.general_nodes[node_key].private_ipv4
      subnet_id      = var.nodebalancer_backend_mode == "vpc" ? var.general_nodes[node_key].subnet_id : null
    }
  }
]...)'''
)

NODEBALANCER_OUTPUT = active_hcl_tokens(
    '''{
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
}'''
)

DNS_OUTPUT = active_hcl_tokens(
    '''{
  for key, record in var.dns_records : key => {
    id      = cloudflare_dns_record.ingress[key].id
    zone_id = record.zone_id
    name    = record.name
    type    = "A"
    content = linode_nodebalancer.ingress.ipv4
    proxied = true
    ttl     = 1
  }
}'''
)

TRUST_OUTPUT = active_hcl_tokens(
    '''{
  ipv4_cidrs = local.cloudflare_ipv4_cidrs
  ipv6_cidrs = local.cloudflare_ipv6_cidrs
}'''
)

LISTENER_OUTPUT = active_hcl_tokens(
    '''{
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
}'''
)

BACKEND_OUTPUT = active_hcl_tokens(
    '''{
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
}'''
)

VPC_NATIVE_CONDITION = active_hcl_tokens(
    '''(
  toset(keys(module.edge)) == toset(["production"]) &&
  module.edge["production"].nodebalancer == {
    id = 7001, label = "example-nomad-ingress", region = "us-ord", hostname = "example-nomad.us-ord.nodebalancer.linode.com", ipv4 = "203.0.113.80", ipv6 = "2001:db8::80", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], firewall_id = 3100, firewall_label = "example-nomad-edge-fw", backend_mode = "vpc", backend_source_ipv4_cidr = "10.82.120.64/30", vpc_subnet_id = 2002, vpc_ipv4_cidr = "10.82.120.64/30"
  } &&
  module.edge["production"].listener_endpoints == {
    "80" = { id = 7101, port = 80, protocol = "tcp", proxy_protocol = "v2", algorithm = "roundrobin", stickiness = "none", check = "connection", check_passive = true, check_interval = 5, check_timeout = 3, check_attempts = 3 }
    "443" = { id = 7102, port = 443, protocol = "tcp", proxy_protocol = "v2", algorithm = "roundrobin", stickiness = "none", check = "connection", check_passive = true, check_interval = 5, check_timeout = 3, check_attempts = 3 }
  } &&
  module.edge["production"].backend_endpoints == {
    "80/general-1" = { id = 7201, label = "example-nomad-general-1-80", instance_id = 5101, node_key = "general-1", listener_port = 80, address = "10.82.120.70:80", subnet_id = 2002, mode = "accept" }
    "80/general-2" = { id = 7202, label = "example-nomad-general-2-80", instance_id = 5102, node_key = "general-2", listener_port = 80, address = "10.82.120.71:80", subnet_id = 2002, mode = "accept" }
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
)'''
)

PRIVATE_NATIVE_CONDITION = active_hcl_tokens(
    '''(
  module.edge["production"].nodebalancer == {
    id = 7001, label = "example-nomad-ingress", region = "us-ord", hostname = "example-nomad.us-ord.nodebalancer.linode.com", ipv4 = "203.0.113.80", ipv6 = "2001:db8::80", tags = ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"], firewall_id = 3100, firewall_label = "example-nomad-edge-fw", backend_mode = "private_ipv4", backend_source_ipv4_cidr = "192.168.255.0/24", vpc_subnet_id = null, vpc_ipv4_cidr = null
  } &&
  module.client_pools["general"].client_nodes["general-1"].vpc_ipv4 == "10.82.120.70" &&
  module.client_pools["general"].client_nodes["general-2"].vpc_ipv4 == "10.82.120.71" &&
  module.edge["production"].backend_endpoints == {
    "80/general-1" = { id = 7201, label = "example-nomad-general-1-80", instance_id = 5101, node_key = "general-1", listener_port = 80, address = "192.168.128.11:80", subnet_id = null, mode = "accept" }
    "80/general-2" = { id = 7202, label = "example-nomad-general-2-80", instance_id = 5102, node_key = "general-2", listener_port = 80, address = "192.168.128.12:80", subnet_id = null, mode = "accept" }
    "443/general-1" = { id = 7203, label = "example-nomad-general-1-443", instance_id = 5101, node_key = "general-1", listener_port = 443, address = "192.168.128.11:443", subnet_id = null, mode = "accept" }
    "443/general-2" = { id = 7204, label = "example-nomad-general-2-443", instance_id = 5102, node_key = "general-2", listener_port = 443, address = "192.168.128.12:443", subnet_id = null, mode = "accept" }
  }
)'''
)

DNS_NATIVE_CONDITION = active_hcl_tokens(
    '''(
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
)'''
)

RECOVERY_NATIVE_CONDITION = active_hcl_tokens(
    'length(module.edge) == 0 && !can(module.edge["production"])'
)


class EdgeContractTest(unittest.TestCase):
    """Active-HCL guardrails for the production-only public edge."""

    maxDiff = None

    def text(self, relative_path):
        path = ROOT / relative_path
        self.assertTrue(path.is_file(), f"missing required Task 6 file: {relative_path}")
        return path.read_text()

    def tokens(self, relative_path):
        return active_hcl_tokens(self.text(relative_path))

    def single_block(self, tokens, kind, labels=()):
        matching = blocks(tokens, kind, labels)
        self.assertEqual(len(matching), 1, f"expected one {kind} {tuple(labels)} block")
        return matching[0]

    def assignment(self, body, name):
        matching = _assignment_values(body, name)
        self.assertEqual(len(matching), 1, f"expected one {name} assignment")
        return matching[0]

    @staticmethod
    def recursive_headers(tokens):
        headers = []

        def visit(body):
            for kind, labels, nested in _block_entries(body):
                headers.append((kind, labels))
                visit(nested)

        visit(tokens)
        return headers

    def module_tokens(self):
        module = ROOT / "infrastructure/modules/edge"
        tokens = []
        for path in sorted(module.glob("*.tf")):
            tokens.extend(self.tokens(path.relative_to(ROOT).as_posix()))
        return tokens

    def test_child_has_exact_file_provider_and_block_boundary(self):
        module = ROOT / "infrastructure/modules/edge"
        self.assertTrue(module.is_dir(), "missing infrastructure/modules/edge")
        self.assertEqual(
            sorted(path.name for path in module.glob("*.tf")),
            ["locals.tf", "main.tf", "outputs.tf", "variables.tf", "versions.tf"],
        )
        expected_headers = {
            "infrastructure/modules/edge/versions.tf": [
                ("terraform", ()),
                ("required_providers", ()),
            ],
            "infrastructure/modules/edge/variables.tf": [
                ("variable", ("cluster_name",)),
                ("variable", ("deployment_name",)),
                ("variable", ("region",)),
                ("variable", ("identity_tags",)),
                ("validation", ()),
                ("variable", ("client_subnet_id",)),
                ("validation", ()),
                ("variable", ("general_nodes",)),
                ("validation", ()),
                ("variable", ("nodebalancer_backend_mode",)),
                ("validation", ()),
                ("variable", ("nodebalancer_backend_source_cidr",)),
                ("validation", ()),
                ("variable", ("nodebalancer_vpc_ipv4_cidr",)),
                ("validation", ()),
                ("variable", ("dns_records",)),
                ("validation", ()),
            ],
            "infrastructure/modules/edge/locals.tf": [("locals", ())],
            "infrastructure/modules/edge/main.tf": [
                ("data", ("cloudflare_ip_ranges", "current")),
                ("resource", ("linode_firewall", "edge")),
                ("inbound", ()),
                ("resource", ("linode_nodebalancer", "ingress")),
                ("resource", ("linode_nodebalancer_config", "listener")),
                ("resource", ("linode_nodebalancer_node", "backend")),
                ("resource", ("cloudflare_dns_record", "ingress")),
            ],
            "infrastructure/modules/edge/outputs.tf": [
                ("output", ("identity_tags",)),
                ("output", ("nodebalancer",)),
                ("output", ("dns_records",)),
                ("output", ("cloudflare_trust",)),
                ("output", ("listener_endpoints",)),
                ("output", ("backend_endpoints",)),
            ],
        }
        for path, expected in expected_headers.items():
            self.assertEqual(self.recursive_headers(self.tokens(path)), expected, path)

        versions = self.tokens("infrastructure/modules/edge/versions.tf")
        terraform = self.single_block(versions, "terraform")
        self.assertEqual(self.assignment(terraform, "required_version"), ['">= 1.15.5, < 1.16.0"'])
        providers = self.single_block(terraform, "required_providers")
        self.assertEqual(
            assignments(providers),
            [
                ("linode", active_hcl_tokens('''{
  source  = "linode/linode"
  version = "= 4.2.0"
}''')),
                ("cloudflare", active_hcl_tokens('''{
  source  = "cloudflare/cloudflare"
  version = "= 5.22.0"
}''')),
            ],
        )
        self.assertEqual(len(_block_entries(versions)), 1)

    def test_variables_are_exact_validated_private_boundaries(self):
        tokens = self.tokens("infrastructure/modules/edge/variables.tf")
        names = [
            "cluster_name",
            "deployment_name",
            "region",
            "identity_tags",
            "client_subnet_id",
            "general_nodes",
            "nodebalancer_backend_mode",
            "nodebalancer_backend_source_cidr",
            "nodebalancer_vpc_ipv4_cidr",
            "dns_records",
        ]
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(tokens)],
            [("variable", (name,)) for name in names],
        )
        types = {
            "cluster_name": ["string"],
            "deployment_name": ["string"],
            "region": ["string"],
            "identity_tags": active_hcl_tokens("list(string)"),
            "client_subnet_id": ["number"],
            "general_nodes": GENERAL_NODES_TYPE,
            "nodebalancer_backend_mode": ["string"],
            "nodebalancer_backend_source_cidr": ["string"],
            "nodebalancer_vpc_ipv4_cidr": ["string"],
            "dns_records": active_hcl_tokens("map(object({ zone_id = string, name = string }))"),
        }
        for name in names:
            variable = self.single_block(tokens, "variable", (name,))
            self.assertEqual(self.assignment(variable, "type"), types[name])
            self.assertEqual(self.assignment(variable, "nullable"), ["true" if name == "nodebalancer_vpc_ipv4_cidr" else "false"])

        validations = {
            "identity_tags": (
                IDENTITY_TAGS_VALIDATION,
                '"identity_tags must be the exact logical-cluster and deployment identity pair."',
            ),
            "client_subnet_id": (
                active_hcl_tokens("try(floor(var.client_subnet_id) == var.client_subnet_id && var.client_subnet_id > 0, false)"),
                '"client_subnet_id must be a positive integer."',
            ),
            "general_nodes": (
                GENERAL_NODES_VALIDATION,
                '"general_nodes must be two to five sequential general clients with typed IDs, the shared client subnet, and private VPC and Linode IPv4 addresses."',
            ),
            "nodebalancer_backend_mode": (
                active_hcl_tokens('contains(["vpc", "private_ipv4"], var.nodebalancer_backend_mode)'),
                '"nodebalancer_backend_mode must be either vpc or private_ipv4."',
            ),
            "nodebalancer_backend_source_cidr": (
                BACKEND_SOURCE_VALIDATION,
                '"nodebalancer_backend_source_cidr must be a canonical IPv4 CIDR and must not include /0."',
            ),
            "nodebalancer_vpc_ipv4_cidr": (
                VPC_CIDR_VALIDATION,
                '"VPC mode requires the exact backend-source /30; private_ipv4 mode requires a null VPC range and the fixed 192.168.255.0/24 source."',
            ),
            "dns_records": (
                DNS_VALIDATION,
                '"dns_records must use non-blank stable keys and unique zone/name pairs."',
            ),
        }
        for name, (condition, message) in validations.items():
            validation = self.single_block(self.single_block(tokens, "variable", (name,)), "validation")
            self.assertEqual(assignments(validation), [("condition", condition), ("error_message", [message])])
        for name in ("cluster_name", "deployment_name", "region"):
            self.assertEqual(blocks(self.single_block(tokens, "variable", (name,)), "validation"), [])
        self.assertNotIn("recovery_only", tokens)
        self.assertNotIn("linode_api_version", tokens)
        self.assertNotIn("public_ipv4", tokens)

    def test_root_wiring_is_direct_production_only_with_exact_outputs(self):
        for path in sorted((ROOT / "infrastructure").glob("*.tf")):
            tokens = active_hcl_tokens(path.read_text())
            self.assertEqual(blocks(tokens, "resource"), [], path.name)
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
            self.assertEqual(blocks(tokens, "check"), [], path.name)

        main = self.tokens("infrastructure/main.tf")
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(main)], ROOT_ENTRIES)
        edge = self.single_block(main, "module", ("edge",))
        self.assertEqual(
            assignments(edge),
            [
                ("source", ['"./modules/edge"']),
                ("for_each", active_hcl_tokens("var.recovery_only ? {} : { production = true }")),
                ("cluster_name", active_hcl_tokens("var.cluster_name")),
                ("deployment_name", active_hcl_tokens("var.deployment_name")),
                ("identity_tags", active_hcl_tokens("local.identity_tags")),
                ("region", active_hcl_tokens("var.region")),
                ("client_subnet_id", active_hcl_tokens("module.fabric.subnets.client.id")),
                ("general_nodes", active_hcl_tokens('module.client_pools["general"].client_nodes')),
                ("nodebalancer_backend_mode", active_hcl_tokens("var.nodebalancer_backend_mode")),
                ("nodebalancer_backend_source_cidr", active_hcl_tokens("local.nodebalancer_backend_source_cidr")),
                ("nodebalancer_vpc_ipv4_cidr", active_hcl_tokens("var.nodebalancer_vpc_ipv4_cidr")),
                ("dns_records", active_hcl_tokens("var.dns_records")),
            ],
        )

    def test_locals_build_exact_listener_backend_and_trust_contract(self):
        tokens = self.tokens("infrastructure/modules/edge/locals.tf")
        body = self.single_block(tokens, "locals")
        self.assertEqual(
            assignments(body),
            [
                ("identity_tags", active_hcl_tokens("sort(distinct(var.identity_tags))")),
                ("cloudflare_ipv4_cidrs", active_hcl_tokens("sort(distinct(data.cloudflare_ip_ranges.current.ipv4_cidrs))")),
                ("cloudflare_ipv6_cidrs", active_hcl_tokens("sort(distinct(data.cloudflare_ip_ranges.current.ipv6_cidrs))")),
                ("listeners", active_hcl_tokens('''{
  "80"  = { port = 80 }
  "443" = { port = 443 }
}''')),
                ("backends", BACKENDS_LOCAL),
            ],
        )

    def test_resources_are_exact_private_cloudflare_restricted_edge(self):
        tokens = self.tokens("infrastructure/modules/edge/main.tf")
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(tokens)],
            [
                ("data", ("cloudflare_ip_ranges", "current")),
                ("resource", ("linode_firewall", "edge")),
                ("resource", ("linode_nodebalancer", "ingress")),
                ("resource", ("linode_nodebalancer_config", "listener")),
                ("resource", ("linode_nodebalancer_node", "backend")),
                ("resource", ("cloudflare_dns_record", "ingress")),
            ],
        )
        self.assertEqual(self.single_block(tokens, "data", ("cloudflare_ip_ranges", "current")), [])

        firewall = self.single_block(tokens, "resource", ("linode_firewall", "edge"))
        self.assertEqual(
            assignments(firewall),
            [
                ("label", ['"${var.deployment_name}-edge-fw"']),
                ("tags", active_hcl_tokens("local.identity_tags")),
                ("inbound_policy", ['"DROP"']),
                ("outbound_policy", ['"ACCEPT"']),
            ],
        )
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(firewall)], [("inbound", ())])
        self.assertEqual(
            assignments(self.single_block(firewall, "inbound")),
            [
                ("label", ['"cloudflare-ingress"']),
                ("action", ['"ACCEPT"']),
                ("protocol", ['"TCP"']),
                ("ports", ['"80,443"']),
                ("ipv4", active_hcl_tokens("local.cloudflare_ipv4_cidrs")),
                ("ipv6", active_hcl_tokens("local.cloudflare_ipv6_cidrs")),
            ],
        )

        nodebalancer = self.single_block(tokens, "resource", ("linode_nodebalancer", "ingress"))
        self.assertEqual(
            assignments(nodebalancer),
            [
                ("label", ['"${var.deployment_name}-ingress"']),
                ("region", active_hcl_tokens("var.region")),
                ("tags", active_hcl_tokens("local.identity_tags")),
                ("firewall_id", active_hcl_tokens("tonumber(linode_firewall.edge.id)")),
                ("vpcs", active_hcl_tokens('''var.nodebalancer_backend_mode == "vpc" ? [{
  subnet_id  = var.client_subnet_id
  ipv4_range = var.nodebalancer_vpc_ipv4_cidr
}] : []''')),
            ],
        )

        listener = self.single_block(tokens, "resource", ("linode_nodebalancer_config", "listener"))
        self.assertEqual(
            assignments(listener),
            [
                ("for_each", active_hcl_tokens("local.listeners")),
                ("nodebalancer_id", active_hcl_tokens("tonumber(linode_nodebalancer.ingress.id)")),
                ("port", active_hcl_tokens("each.value.port")),
                ("protocol", ['"tcp"']),
                ("proxy_protocol", ['"v2"']),
                ("algorithm", ['"roundrobin"']),
                ("stickiness", ['"none"']),
                ("check", ['"connection"']),
                ("check_passive", ["true"]),
                ("check_interval", ["5"]),
                ("check_timeout", ["3"]),
                ("check_attempts", ["3"]),
            ],
        )

        backend = self.single_block(tokens, "resource", ("linode_nodebalancer_node", "backend"))
        self.assertEqual(
            assignments(backend),
            [
                ("for_each", active_hcl_tokens("local.backends")),
                ("nodebalancer_id", active_hcl_tokens("tonumber(linode_nodebalancer.ingress.id)")),
                ("config_id", active_hcl_tokens("tonumber(linode_nodebalancer_config.listener[each.value.listener_key].id)")),
                ("label", ['"${var.deployment_name}-${each.value.node_key}-${each.value.listener_port}"']),
                ("address", ['"${each.value.address}:${each.value.listener_port}"']),
                ("mode", ['"accept"']),
                ("subnet_id", active_hcl_tokens("each.value.subnet_id")),
            ],
        )

        dns = self.single_block(tokens, "resource", ("cloudflare_dns_record", "ingress"))
        self.assertEqual(
            assignments(dns),
            [
                ("for_each", active_hcl_tokens("var.dns_records")),
                ("zone_id", active_hcl_tokens("each.value.zone_id")),
                ("name", active_hcl_tokens("each.value.name")),
                ("type", ['"A"']),
                ("content", active_hcl_tokens("linode_nodebalancer.ingress.ipv4")),
                ("proxied", ["true"]),
                ("ttl", ["1"]),
            ],
        )
        forbidden = {
            "dynamic", "lifecycle", "provisioner", "linode_firewall_device",
            '"cloudflare_zone_setting"', '"cloudflare_zone_settings_override"',
            '"cloudflare_page_rule"', '"cloudflare_ruleset"',
            '"cloudflare_custom_origin_trust_store"', "ipv4_range_auto_assign",
            "certificate", "private_key", "nomad_job", "vault", "consul",
        }
        self.assertTrue(forbidden.isdisjoint(tokens))

    def test_dns_example_is_empty_and_all_other_example_values_stay_exact(self):
        document = json.loads(self.text("infrastructure/environments/example/terraform.tfvars.json.example"))
        self.assertEqual(
            document,
            {
                "cluster_name": "example-nomad",
                "deployment_name": "example-nomad",
                "region": "us-ord",
                "authorized_keys": ["ssh-ed25519 REPLACE_WITH_OPERATOR_PUBLIC_KEY operator@example"],
                "management_ipv4_cidrs": ["198.51.100.10/32"],
                "vault_ipv4_cidrs": ["10.91.0.0/16"],
                "vpc_cidr": "10.82.0.0/16",
                "server_subnet_cidr": "10.82.10.0/24",
                "client_subnet_cidr": "10.82.120.64/26",
                "nodebalancer_vpc_ipv4_cidr": "10.82.120.64/30",
                "server_pool": {
                    "count": 3,
                    "type": "g6-standard-2",
                    "image": "linode/ubuntu24.04",
                    "host_offset": 10,
                    "data_volume_gib": 50,
                },
                "client_pools": {
                    "general": {"count": 2, "type": "g6-dedicated-4", "image": "linode/ubuntu24.04", "host_offset": 6},
                    "worker": {"count": 0, "type": "g6-dedicated-8", "image": "linode/ubuntu24.04", "host_offset": 32},
                },
                "nodebalancer_backend_mode": "vpc",
                "dns_records": {},
                "recovery_only": False,
                "linode_api_version": "v4beta",
            },
        )

    def test_outputs_are_exact_typed_and_secret_free(self):
        tokens = self.tokens("infrastructure/modules/edge/outputs.tf")
        expected = [
            ("identity_tags", active_hcl_tokens("local.identity_tags")),
            ("nodebalancer", NODEBALANCER_OUTPUT),
            ("dns_records", DNS_OUTPUT),
            ("cloudflare_trust", TRUST_OUTPUT),
            ("listener_endpoints", LISTENER_OUTPUT),
            ("backend_endpoints", BACKEND_OUTPUT),
        ]
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(tokens)],
            [("output", (name,)) for name, _ in expected],
        )
        for name, value in expected:
            self.assertEqual(self.assignment(self.single_block(tokens, "output", (name,)), "value"), value)
        forbidden = {
            "certificate", "private_key", "token", "password", "public_ipv4",
            "authorized_keys", "job", "workload", "raw", "resource",
        }
        self.assertTrue(forbidden.isdisjoint(tokens))

    def test_all_six_native_suites_share_exact_provider_mocks(self):
        linode_defaults = {
            "linode_firewall": active_hcl_tokens('{ id = "3000" }'),
            "linode_placement_group": active_hcl_tokens('{ id = "4000", is_compliant = true, members = [] }'),
            "linode_instance": active_hcl_tokens('{ id = "5000", private_ip_address = "192.168.128.10" }'),
            "linode_volume": active_hcl_tokens('{ id = "6000", io_ready = true, encryption = "enabled" }'),
            "linode_nodebalancer": active_hcl_tokens('''{
  id       = "7000"
  hostname = "example-nomad.us-ord.nodebalancer.linode.com"
  ipv4     = "203.0.113.80"
  ipv6     = "2001:db8::80"
}'''),
            "linode_nodebalancer_config": active_hcl_tokens('{ id = "7100" }'),
            "linode_nodebalancer_node": active_hcl_tokens('{ id = "7200", status = "UP", vpc_config_id = 7300 }'),
        }
        cloudflare_defaults = {
            "cloudflare_ip_ranges": active_hcl_tokens('''{
  etag       = "edge-test-etag"
  ipv4_cidrs = ["103.21.244.0/22", "173.245.48.0/20"]
  ipv6_cidrs = ["2400:cb00::/32", "2606:4700::/32"]
}'''),
            "cloudflare_dns_record": active_hcl_tokens('{ id = "dns-record-test", proxiable = true }'),
        }
        suites = (
            "infrastructure/tests/validation.tftest.hcl",
            "infrastructure/tests/firewalls.tftest.hcl",
            "infrastructure/tests/server_pool.tftest.hcl",
            "infrastructure/tests/client_pool.tftest.hcl",
            "infrastructure/tests/edge.tftest.hcl",
            "infrastructure/tests/outputs.tftest.hcl",
        )
        expected_linode_headers = [
            ("mock_resource", ("linode_firewall",)),
            ("mock_resource", ("linode_placement_group",)),
            ("mock_resource", ("linode_instance",)),
            ("mock_resource", ("linode_volume",)),
            ("mock_resource", ("linode_nodebalancer",)),
            ("mock_resource", ("linode_nodebalancer_config",)),
            ("mock_resource", ("linode_nodebalancer_node",)),
            ("mock_data", ("linode_region",)),
        ]
        for path in suites:
            native = self.tokens(path)
            linode = self.single_block(native, "mock_provider", ("linode",))
            self.assertEqual(assignments(linode), [("override_during", ["plan"])], path)
            self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(linode)], expected_linode_headers, path)
            for name, defaults in linode_defaults.items():
                self.assertEqual(self.assignment(self.single_block(linode, "mock_resource", (name,)), "defaults"), defaults, path)
            cloudflare = self.single_block(native, "mock_provider", ("cloudflare",))
            self.assertEqual(assignments(cloudflare), [("override_during", ["plan"])], path)
            self.assertEqual(
                [(kind, labels) for kind, labels, _ in _block_entries(cloudflare)],
                [("mock_data", ("cloudflare_ip_ranges",)), ("mock_resource", ("cloudflare_dns_record",))],
                path,
            )
            self.assertEqual(
                self.assignment(self.single_block(cloudflare, "mock_data", ("cloudflare_ip_ranges",)), "defaults"),
                cloudflare_defaults["cloudflare_ip_ranges"],
                path,
            )
            self.assertEqual(
                self.assignment(self.single_block(cloudflare, "mock_resource", ("cloudflare_dns_record",)), "defaults"),
                cloudflare_defaults["cloudflare_dns_record"],
                path,
            )

    def test_edge_native_suite_has_exact_runs_overrides_and_behavior(self):
        native = self.tokens("infrastructure/tests/edge.tftest.hcl")
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(native)],
            [
                ("mock_provider", ("linode",)),
                ("override_data", ()),
                ("mock_provider", ("cloudflare",)),
                *[("override_resource", ())] * 7,
                ("variables", ()),
                ("run", ("edge_vpc_contract",)),
                ("run", ("edge_private_ipv4_contract",)),
                ("run", ("edge_multiple_dns_records_contract",)),
                ("run", ("edge_recovery_absent",)),
            ],
        )
        self.assertEqual(len(blocks(native, "run")), 4)

        global_overrides = [
            (active_hcl_tokens("module.fabric.linode_vpc.main"), active_hcl_tokens('{ id = "1001" }')),
            (active_hcl_tokens("module.fabric.linode_vpc_subnet.server"), active_hcl_tokens('{ id = "2001" }')),
            (active_hcl_tokens("module.fabric.linode_vpc_subnet.client"), active_hcl_tokens('{ id = "2002" }')),
            (active_hcl_tokens('module.client_pools["general"].linode_placement_group.pool'), active_hcl_tokens('{ id = "4101", is_compliant = true, members = [] }')),
            (active_hcl_tokens('module.client_pools["worker"].linode_placement_group.pool'), active_hcl_tokens('{ id = "4102", is_compliant = true, members = [] }')),
            (active_hcl_tokens('module.client_pools["general"].linode_instance.client["general-1"]'), active_hcl_tokens('{ id = "5101", private_ip_address = "192.168.128.11" }')),
            (active_hcl_tokens('module.client_pools["general"].linode_instance.client["general-2"]'), active_hcl_tokens('{ id = "5102", private_ip_address = "192.168.128.12" }')),
        ]
        self.assertEqual(
            [assignments(override) for override in blocks(native, "override_resource")],
            [[("target", target), ("values", values)] for target, values in global_overrides],
        )
        variables = self.single_block(native, "variables")
        self.assertEqual(
            assignments(variables),
            [
                ("cluster_name", ['"example-nomad"']),
                ("deployment_name", ['"example-nomad"']),
                ("region", ['"us-ord"']),
                ("authorized_keys", active_hcl_tokens('["ssh-ed25519 AAAATEST operator@example"]')),
                ("management_ipv4_cidrs", active_hcl_tokens('["198.51.100.10/32"]')),
                ("vault_ipv4_cidrs", active_hcl_tokens('["10.91.0.0/16"]')),
                ("vpc_cidr", ['"10.82.0.0/16"']),
                ("server_subnet_cidr", ['"10.82.10.0/24"']),
                ("client_subnet_cidr", ['"10.82.120.64/26"']),
                ("nodebalancer_vpc_ipv4_cidr", ['"10.82.120.64/30"']),
                ("server_pool", active_hcl_tokens('{ count = 3, type = "g6-standard-2", image = "linode/ubuntu24.04", host_offset = 10, data_volume_gib = 50 }')),
                ("client_pools", active_hcl_tokens('''{
  general = { count = 2, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }
  worker  = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 }
}''')),
                ("nodebalancer_backend_mode", ['"vpc"']),
                ("dns_records", active_hcl_tokens('{ app = { zone_id = "zone-test", name = "nomad.example.com" } }')),
                ("recovery_only", ["false"]),
                ("linode_api_version", ['"v4beta"']),
            ],
        )

        edge_overrides = [
            (active_hcl_tokens('module.edge["production"].linode_firewall.edge'), active_hcl_tokens('{ id = "3100" }')),
            (
                active_hcl_tokens('module.edge["production"].linode_nodebalancer.ingress'),
                active_hcl_tokens('''{
  id       = "7001"
  hostname = "example-nomad.us-ord.nodebalancer.linode.com"
  ipv4     = "203.0.113.80"
  ipv6     = "2001:db8::80"
}'''),
            ),
            (active_hcl_tokens('module.edge["production"].linode_nodebalancer_config.listener["80"]'), active_hcl_tokens('{ id = "7101" }')),
            (active_hcl_tokens('module.edge["production"].linode_nodebalancer_config.listener["443"]'), active_hcl_tokens('{ id = "7102" }')),
            (active_hcl_tokens('module.edge["production"].linode_nodebalancer_node.backend["80/general-1"]'), active_hcl_tokens('{ id = "7201", status = "UP", vpc_config_id = 7300 }')),
            (active_hcl_tokens('module.edge["production"].linode_nodebalancer_node.backend["80/general-2"]'), active_hcl_tokens('{ id = "7202", status = "UP", vpc_config_id = 7300 }')),
            (active_hcl_tokens('module.edge["production"].linode_nodebalancer_node.backend["443/general-1"]'), active_hcl_tokens('{ id = "7203", status = "UP", vpc_config_id = 7300 }')),
            (active_hcl_tokens('module.edge["production"].linode_nodebalancer_node.backend["443/general-2"]'), active_hcl_tokens('{ id = "7204", status = "UP", vpc_config_id = 7300 }')),
        ]
        run_contracts = {
            "edge_vpc_contract": (
                [],
                VPC_NATIVE_CONDITION,
                '"The VPC edge must retain one typed Cloudflare-restricted NodeBalancer, two TCP/v2 listeners, four private subnet backends, and proxied A DNS."',
            ),
            "edge_private_ipv4_contract": (
                [
                    ("nodebalancer_backend_mode", ['"private_ipv4"']),
                    ("nodebalancer_vpc_ipv4_cidr", ["null"]),
                    ("linode_api_version", ['"v4"']),
                ],
                PRIVATE_NATIVE_CONDITION,
                '"Private IPv4 mode must omit NodeBalancer VPC assignment while preserving VPC handoff data and selecting only Linode private backend addresses."',
            ),
            "edge_multiple_dns_records_contract": (
                [("dns_records", active_hcl_tokens('''{
  app    = { zone_id = "zone-test", name = "nomad.example.com" }
  api    = { zone_id = "zone-test", name = "api.example.com" }
  status = { zone_id = "zone-other", name = "status.example.net" }
}'''))],
                DNS_NATIVE_CONDITION,
                '"Every keyed DNS record must remain a secret-free proxied automatic-TTL A record to the one NodeBalancer IPv4."',
            ),
        }
        for name, (run_variables, condition, message) in run_contracts.items():
            run = self.single_block(native, "run", (name,))
            self.assertEqual(assignments(run), [("command", ["plan"])])
            expected_headers = ([('variables', ())] if run_variables else []) + [
                *[("override_resource", ())] * 8,
                ("assert", ()),
            ]
            self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(run)], expected_headers)
            if run_variables:
                self.assertEqual(assignments(self.single_block(run, "variables")), run_variables)
            self.assertEqual(
                [assignments(override) for override in blocks(run, "override_resource")],
                [[("target", target), ("values", values)] for target, values in edge_overrides],
            )
            self.assertEqual(
                assignments(self.single_block(run, "assert")),
                [("condition", condition), ("error_message", [message])],
            )

        recovery = self.single_block(native, "run", ("edge_recovery_absent",))
        self.assertEqual(assignments(recovery), [("command", ["plan"])])
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(recovery)],
            [("variables", ()), ("assert", ())],
        )
        self.assertEqual(blocks(recovery, "override_resource"), [])
        self.assertEqual(
            assignments(self.single_block(recovery, "variables")),
            [
                ("deployment_name", ['"example-recovery"']),
                ("management_ipv4_cidrs", active_hcl_tokens('["198.51.100.20/32"]')),
                ("vault_ipv4_cidrs", active_hcl_tokens('["10.92.0.0/16"]')),
                ("client_pools", active_hcl_tokens('''{
  general = { count = 0, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }
  worker  = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 }
}''')),
                ("dns_records", ["{", "}"]),
                ("recovery_only", ["true"]),
            ],
        )
        self.assertEqual(
            assignments(self.single_block(recovery, "assert")),
            [
                ("condition", RECOVERY_NATIVE_CONDITION),
                ("error_message", ['"Recovery must instantiate no edge module, NodeBalancer, edge firewall, listener, backend, DNS record, or Cloudflare resource."']),
            ],
        )


class EdgeContractMutationTest(unittest.TestCase):
    """Prove each realistic edge widening is rejected in active HCL."""

    def source_tokens(self, relative_path):
        path = ROOT / relative_path
        self.assertTrue(path.is_file(), f"missing required Task 6 file: {relative_path}")
        return active_hcl_tokens(path.read_text())

    def contract(self, method_name, overrides, text_overrides=None):
        contract = EdgeContractTest(method_name)
        contract.tokens = lambda path: overrides.get(path, self.source_tokens(path))
        text_overrides = text_overrides or {}
        contract.text = lambda path: text_overrides.get(path, (ROOT / path).read_text())
        return contract

    def assert_rejects(self, method_name, relative_path, mutated):
        with self.assertRaises(AssertionError):
            getattr(self.contract(method_name, {relative_path: mutated}), method_name)()

    def assert_text_rejects(self, method_name, relative_path, mutated):
        with self.assertRaises(AssertionError):
            getattr(self.contract(method_name, {}, {relative_path: mutated}), method_name)()

    @staticmethod
    def replace_once(tokens, old, new):
        old = list(old)
        new = list(new)
        for index in range(len(tokens) - len(old) + 1):
            if tokens[index:index + len(old)] == old:
                return [*tokens[:index], *new, *tokens[index + len(old):]]
        raise AssertionError(f"missing mutation source: {old}")

    @staticmethod
    def replace_last_once(tokens, old, new):
        old = list(old)
        new = list(new)
        for index in range(len(tokens) - len(old), -1, -1):
            if tokens[index:index + len(old)] == old:
                return [*tokens[:index], *new, *tokens[index + len(old):]]
        raise AssertionError(f"missing mutation source: {old}")

    def test_root_rejects_decoys_wrong_pool_and_recovery_bypasses(self):
        path = "infrastructure/main.tf"
        source = self.source_tokens(path)
        method = "test_root_wiring_is_direct_production_only_with_exact_outputs"
        self.assertEqual(len(blocks(source, "module", ("edge",))), 1, "missing required module edge")
        mutations = (
            self.replace_once(source, active_hcl_tokens("var.recovery_only ? {} : { production = true }"), active_hcl_tokens("{ production = true }")),
            self.replace_once(source, active_hcl_tokens("for_each = var.recovery_only ? {} : { production = true }"), []),
            self.replace_once(source, active_hcl_tokens('module.client_pools["general"].client_nodes'), active_hcl_tokens('module.client_pools["worker"].client_nodes')),
            self.replace_once(source, active_hcl_tokens('module.client_pools["general"].client_nodes'), active_hcl_tokens("local.client_nodes")),
            self.replace_once(source, active_hcl_tokens("module.fabric.subnets.client.id"), ["2002"]),
            self.replace_last_once(source, active_hcl_tokens("local.nodebalancer_backend_source_cidr"), active_hcl_tokens("var.nodebalancer_vpc_ipv4_cidr")),
            [*source, *active_hcl_tokens('module "decoy" { source = "./modules/edge" }')],
            [*source, *active_hcl_tokens('resource "linode_nodebalancer" "decoy" {}')],
            [*source, *active_hcl_tokens('output "edge" { value = {} }')],
            [*source, *active_hcl_tokens('check "decoy" { assert { condition = true error_message = "unsafe" } }')],
        )
        for index, mutated in enumerate(mutations):
            with self.subTest(mutation=index):
                self.assert_rejects(method, path, mutated)

    def test_variable_rejects_extra_inputs_relaxed_counts_and_public_fields(self):
        path = "infrastructure/modules/edge/variables.tf"
        source = self.source_tokens(path)
        method = "test_variables_are_exact_validated_private_boundaries"
        mutations = (
            self.replace_once(source, active_hcl_tokens("length(var.general_nodes) >= 2"), active_hcl_tokens("length(var.general_nodes) >= 0")),
            self.replace_once(source, active_hcl_tokens("length(var.general_nodes) >= 2"), active_hcl_tokens("length(var.general_nodes) >= 1")),
            self.replace_once(source, active_hcl_tokens("length(var.general_nodes) <= 5"), active_hcl_tokens("length(var.general_nodes) <= 6")),
            self.replace_once(source, active_hcl_tokens("length(var.identity_tags) == 2"), active_hcl_tokens("length(var.identity_tags) >= 1")),
            self.replace_once(source, active_hcl_tokens('"general-${index + 1}"'), active_hcl_tokens('"client-${index + 1}"')),
            self.replace_once(source, active_hcl_tokens("node.instance_key == key"), ["true"]),
            self.replace_once(source, active_hcl_tokens("node.subnet_id == var.client_subnet_id"), ["true"]),
            self.replace_once(source, active_hcl_tokens("cidrhost(\"${node.vpc_ipv4}/32\", 0) == node.vpc_ipv4"), ["true"]),
            self.replace_once(source, active_hcl_tokens("cidrhost(\"${node.private_ipv4}/32\", 0) == node.private_ipv4"), ["true"]),
            self.replace_once(source, ["private_ipv4", "=", "string"], ["public_ipv4", "=", "string"]),
            self.replace_once(source, active_hcl_tokens('["vpc", "private_ipv4"]'), active_hcl_tokens('["vpc", "private_ipv4", "auto"]')),
            self.replace_once(source, active_hcl_tokens("tonumber(split(\"/\", var.nodebalancer_vpc_ipv4_cidr)[1]) == 30"), active_hcl_tokens("tonumber(split(\"/\", var.nodebalancer_vpc_ipv4_cidr)[1]) <= 30")),
            self.replace_once(source, active_hcl_tokens('var.nodebalancer_backend_source_cidr == "192.168.255.0/24"'), active_hcl_tokens('var.nodebalancer_backend_source_cidr == "0.0.0.0/0"')),
            [*source, *active_hcl_tokens('variable "recovery_only" { type = bool nullable = false }')],
        )
        for mutated in mutations:
            self.assert_rejects(method, path, mutated)

    def test_resource_rejects_firewall_nodebalancer_listener_and_backend_widening(self):
        path = "infrastructure/modules/edge/main.tf"
        source = self.source_tokens(path)
        method = "test_resources_are_exact_private_cloudflare_restricted_edge"
        cases = (
            (active_hcl_tokens("local.cloudflare_ipv4_cidrs"), active_hcl_tokens('["0.0.0.0/0"]')),
            (active_hcl_tokens("local.cloudflare_ipv6_cidrs"), active_hcl_tokens('["::/0"]')),
            (active_hcl_tokens("ipv4 = local.cloudflare_ipv4_cidrs"), []),
            (active_hcl_tokens("ipv6 = local.cloudflare_ipv6_cidrs"), []),
            (active_hcl_tokens("tonumber(linode_firewall.edge.id)"), active_hcl_tokens("linode_firewall.edge.id")),
            (active_hcl_tokens('''var.nodebalancer_backend_mode == "vpc" ? [{
  subnet_id  = var.client_subnet_id
  ipv4_range = var.nodebalancer_vpc_ipv4_cidr
}] : []'''), active_hcl_tokens('''var.nodebalancer_backend_mode == "vpc" ? [{
  subnet_id                 = var.client_subnet_id
  ipv4_range_auto_assign    = true
}] : [{ subnet_id = var.client_subnet_id }]''')),
            (['"tcp"'], ['"https"']),
            (['"v2"'], ['"v1"']),
            (["check_passive", "=", "true"], ["check_passive", "=", "false"]),
            (['"roundrobin"'], ['"leastconn"']),
            (['"none"'], ['"source"']),
            (['"connection"'], ['"http"']),
            (active_hcl_tokens("tonumber(linode_nodebalancer.ingress.id)"), active_hcl_tokens("linode_nodebalancer.ingress.id")),
            (active_hcl_tokens("tonumber(linode_nodebalancer_config.listener[each.value.listener_key].id)"), active_hcl_tokens("linode_nodebalancer_config.listener[each.value.listener_key].id")),
            (["check_interval", "=", "5"], ["check_interval", "=", "6"]),
            (["check_timeout", "=", "3"], ["check_timeout", "=", "4"]),
            (["check_attempts", "=", "3"], ["check_attempts", "=", "4"]),
            (active_hcl_tokens("for_each = local.backends"), active_hcl_tokens("count = length(local.backends)")),
            (['"${each.value.address}:${each.value.listener_port}"'], ['"203.0.113.80:443"']),
            (['"${each.value.address}:${each.value.listener_port}"'], ['"${each.value.node.public_ipv4}:443"']),
            (['"${each.value.address}:${each.value.listener_port}"'], ['"${each.value.address}:443"']),
            (active_hcl_tokens("each.value.subnet_id"), active_hcl_tokens("var.client_subnet_id")),
            (active_hcl_tokens("ipv4_range = var.nodebalancer_vpc_ipv4_cidr"), active_hcl_tokens("ipv4_range = var.client_subnet_cidr")),
            (active_hcl_tokens("check_passive = true"), []),
        )
        for old, new in cases:
            self.assert_rejects(method, path, self.replace_once(source, old, new))
        injected = (
            'resource "linode_firewall" "copy" { label = "unsafe" }',
            '''resource "linode_firewall" "edge-copy" {
  label = "${var.deployment_name}-edge-fw"
  tags = local.identity_tags
  inbound_policy = "DROP"
  outbound_policy = "ACCEPT"
  inbound { label = "cloudflare-ingress" action = "ACCEPT" protocol = "TCP" ports = "80,443" ipv4 = local.cloudflare_ipv4_cidrs ipv6 = local.cloudflare_ipv6_cidrs }
}''',
            'resource "linode_firewall_device" "edge" {}',
            'data "cloudflare_ip_ranges" "alias" {}',
            'data "cloudflare_ip_ranges" "current-copy" { endpoint = "unsafe" }',
            'dynamic "vpcs" { for_each = [] content {} }',
            'lifecycle { prevent_destroy = true }',
            'provisioner "local-exec" { command = "true" }',
            'resource "nomad_job" "unsafe" {}',
        )
        for snippet in injected:
            self.assert_rejects(method, path, [*source, *active_hcl_tokens(snippet)])

        rebuilt = []
        for kind, labels, body in _block_entries(source):
            if (kind, labels) == ("resource", ("linode_firewall", "edge")):
                body = [*body, *active_hcl_tokens('inbound { label = "unsafe" action = "ACCEPT" protocol = "TCP" ports = "80,443" ipv4 = ["0.0.0.0/0"] ipv6 = ["::/0"] }')]
            rebuilt.extend([kind, *(f'"{label}"' for label in labels), "{", *body, "}"])
        self.assert_rejects(method, path, rebuilt)

        without_passive = self.replace_once(source, active_hcl_tokens("check_passive = true"), [])
        decoy = active_hcl_tokens('locals { check_passive = true safe_id = tonumber(linode_nodebalancer.ingress.id) }')
        self.assert_rejects(method, path, [*without_passive, *decoy])

    def test_dns_rejects_unproxied_wrong_target_tls_and_shared_zone_resources(self):
        path = "infrastructure/modules/edge/main.tf"
        source = self.source_tokens(path)
        method = "test_resources_are_exact_private_cloudflare_restricted_edge"
        cases = (
            (['"A"'], ['"CNAME"']),
            (active_hcl_tokens("linode_nodebalancer.ingress.ipv4"), active_hcl_tokens("linode_nodebalancer.ingress.hostname")),
            (["proxied", "=", "true"], ["proxied", "=", "false"]),
            (["ttl", "=", "1"], ["ttl", "=", "300"]),
        )
        for old, new in cases:
            self.assert_rejects(method, path, self.replace_once(source, old, new))
        for resource_type in (
            "cloudflare_zone_setting",
            "cloudflare_zone_settings_override",
            "cloudflare_page_rule",
            "cloudflare_ruleset",
            "cloudflare_custom_origin_trust_store",
            "tls_private_key",
            "tls_self_signed_cert",
        ):
            mutated = [*source, *active_hcl_tokens(f'resource "{resource_type}" "unsafe" {{}}')]
            self.assert_rejects(method, path, mutated)

    def test_local_cartesian_selection_rejects_wrong_addresses_ports_and_subnets(self):
        path = "infrastructure/modules/edge/locals.tf"
        source = self.source_tokens(path)
        method = "test_locals_build_exact_listener_backend_and_trust_contract"
        cases = (
            (active_hcl_tokens('''{
  "80"  = { port = 80 }
  "443" = { port = 443 }
}'''), active_hcl_tokens('{ "443" = { port = 443 } }')),
            (active_hcl_tokens("sort(keys(local.listeners))"), active_hcl_tokens("keys(local.listeners)")),
            (active_hcl_tokens("sort(keys(var.general_nodes))"), active_hcl_tokens("keys(var.general_nodes)")),
            (['"${listener_key}/${node_key}"'], ['"${node_key}"']),
            (active_hcl_tokens('var.nodebalancer_backend_mode == "vpc" ? var.general_nodes[node_key].vpc_ipv4 : var.general_nodes[node_key].private_ipv4'), active_hcl_tokens("var.general_nodes[node_key].private_ipv4")),
            (active_hcl_tokens('var.nodebalancer_backend_mode == "vpc" ? var.general_nodes[node_key].subnet_id : null'), active_hcl_tokens("var.general_nodes[node_key].subnet_id")),
        )
        for old, new in cases:
            self.assert_rejects(method, path, self.replace_once(source, old, new))

    def test_outputs_reject_raw_ids_public_client_or_secret_leakage(self):
        path = "infrastructure/modules/edge/outputs.tf"
        source = self.source_tokens(path)
        method = "test_outputs_are_exact_typed_and_secret_free"
        cases = (
            (active_hcl_tokens("tonumber(linode_nodebalancer.ingress.id)"), active_hcl_tokens("linode_nodebalancer.ingress.id")),
            (active_hcl_tokens("tonumber(linode_firewall.edge.id)"), active_hcl_tokens("linode_firewall.edge.id")),
            (active_hcl_tokens("tonumber(linode_nodebalancer_config.listener[key].id)"), active_hcl_tokens("linode_nodebalancer_config.listener[key].id")),
            (active_hcl_tokens("tonumber(linode_nodebalancer_node.backend[key].id)"), active_hcl_tokens("linode_nodebalancer_node.backend[key].id")),
            (active_hcl_tokens("backend.node.id"), active_hcl_tokens("backend.node.public_ipv4")),
        )
        for old, new in cases:
            self.assert_rejects(method, path, self.replace_once(source, old, new))
        for snippet in (
            'output "secret" { value = var.cloudflare_api_token }',
            'output "certificate" { value = "unsafe" }',
            'output "workload" { value = {} }',
        ):
            self.assert_rejects(method, path, [*source, *active_hcl_tokens(snippet)])

    def test_example_rejects_any_pre_published_dns_record(self):
        path = "infrastructure/environments/example/terraform.tfvars.json.example"
        document = json.loads((ROOT / path).read_text())
        document["dns_records"] = {
            "app": {
                "zone_id": "REPLACE_WITH_CLOUDFLARE_ZONE_ID",
                "name": "nomad.example.com",
            }
        }
        self.assert_text_rejects(
            "test_dns_example_is_empty_and_all_other_example_values_stay_exact",
            path,
            json.dumps(document),
        )

    def test_native_suite_rejects_behavior_override_and_recovery_drift(self):
        path = "infrastructure/tests/edge.tftest.hcl"
        source = self.source_tokens(path)
        method = "test_edge_native_suite_has_exact_runs_overrides_and_behavior"
        mutations = (
            self.replace_once(source, ["check_passive", "=", "true"], ["check_passive", "=", "false"]),
            self.replace_once(source, ['"10.82.120.70:80"'], ['"203.0.113.80:80"']),
            self.replace_once(source, ['"192.168.128.11:443"'], ['"10.82.120.70:443"']),
            self.replace_once(source, ["subnet_id", "=", "null"], ["subnet_id", "=", "2002"]),
            self.replace_once(source, ["record", ".", "proxied"], ["true"]),
            self.replace_once(source, ['"7204"'], ['"7299"']),
            self.replace_once(source, RECOVERY_NATIVE_CONDITION, ["length", "(", "module", ".", "edge", ")", "=", "=", "0"]),
            [*source, *active_hcl_tokens('run "edge_extra" { command = plan }')],
        )
        for index, mutated in enumerate(mutations):
            with self.subTest(mutation=index):
                self.assert_rejects(method, path, mutated)

        marker = source.index('"edge_recovery_absent"')
        tail = source[marker:]
        old = ["command", "=", "plan"]
        injected = active_hcl_tokens('''command = plan
override_resource {
  target = module.edge["production"].linode_nodebalancer.ingress
  values = { id = "7001" }
}''')
        mutated_tail = self.replace_once(tail, old, injected)
        self.assert_rejects(method, path, [*source[:marker], *mutated_tail])

    def test_native_mock_contract_rejects_alias_partial_or_zone_level_decoys(self):
        path = "infrastructure/tests/edge.tftest.hcl"
        source = self.source_tokens(path)
        method = "test_all_six_native_suites_share_exact_provider_mocks"
        cases = (
            (['"edge-test-etag"'], ['"wrong-etag"']),
            (['"103.21.244.0/22"'], ['"0.0.0.0/0"']),
            (['"2400:cb00::/32"'], ['"::/0"']),
            (['"7000"'], ['"7999"']),
            (['"dns-record-test"'], ['"dns-other"']),
        )
        for old, new in cases:
            self.assert_rejects(method, path, self.replace_once(source, old, new))
        for snippet in (
            'mock_resource "cloudflare_zone_setting" { defaults = {} }',
            'mock_resource "cloudflare_page_rule" { defaults = {} }',
            'mock_resource "cloudflare_ruleset" { defaults = {} }',
            'mock_data "cloudflare_ip_ranges" { defaults = {} }',
        ):
            cloudflare = blocks(source, "mock_provider", ("cloudflare",))[0]
            replacement = ["mock_provider", '"cloudflare"', "{", *cloudflare, *active_hcl_tokens(snippet), "}"]
            start = source.index("mock_provider", source.index('"cloudflare"') - 1)
            opening = source.index("{", start)
            depth = 1
            end = opening + 1
            while depth:
                depth += (source[end] == "{") - (source[end] == "}")
                end += 1
            mutated = [*source[:start], *replacement, *source[end:]]
            self.assert_rejects(method, path, mutated)

    def test_comments_and_heredocs_cannot_satisfy_or_trip_active_contract(self):
        tokens = active_hcl_tokens('''# resource "linode_nodebalancer" "ingress" {}
locals { note = <<EOT
resource "cloudflare_zone_setting" "unsafe" {}
check_passive = true
tonumber(linode_nodebalancer.ingress.id)
EOT
}''')
        self.assertNotIn("linode_nodebalancer", tokens)
        self.assertNotIn("cloudflare_zone_setting", tokens)
        self.assertNotIn("check_passive", tokens)
        self.assertNotIn("tonumber", tokens)

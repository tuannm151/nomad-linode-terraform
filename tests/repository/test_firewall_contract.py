import unittest

from tests.repository.test_layout import ROOT, active_hcl_tokens
from tests.repository.test_topology_contract import (
    EXPECTED_ROOT_OUTPUT_HEADERS,
    _assignment_values,
    _block_entries,
    assignments,
    blocks,
    contains_sequence,
)


MAX_FIVE_FIREWALL_CONDITION = active_hcl_tokens(
    '''(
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
)'''
)


class FirewallContractTest(unittest.TestCase):
    """Static guardrails for the single, normalized firewall contract."""

    maxDiff = None

    def tokens(self, relative_path):
        path = ROOT / relative_path
        self.assertTrue(path.is_file(), f"missing required Task 3 file: {relative_path}")
        return active_hcl_tokens(path.read_text())

    def single_block(self, tokens, kind, labels=()):
        matching = blocks(tokens, kind, labels)
        self.assertEqual(len(matching), 1, f"expected one {kind} {tuple(labels)} block")
        return matching[0]

    def assignment(self, body, name):
        matching = _assignment_values(body, name)
        self.assertEqual(len(matching), 1, f"expected one {name} assignment")
        return matching[0]

    def child_module_tokens(self):
        module = ROOT / "infrastructure/modules/firewalls"
        tokens = []
        for path in sorted(module.glob("*.tf")):
            tokens.extend(self.tokens(path.relative_to(ROOT).as_posix()))
        return tokens

    def test_child_has_the_exact_provider_boundary(self):
        module = ROOT / "infrastructure/modules/firewalls"
        self.assertEqual(
            sorted(path.name for path in module.glob("*.tf")),
            ["locals.tf", "main.tf", "outputs.tf", "variables.tf", "versions.tf"],
        )
        tokens = self.tokens("infrastructure/modules/firewalls/versions.tf")
        terraform = blocks(tokens, "terraform")
        self.assertEqual(len(terraform), 1)
        self.assertEqual(_assignment_values(terraform[0], "required_version"), [['">= 1.15.5, < 1.16.0"']])
        providers = blocks(terraform[0], "required_providers")
        self.assertEqual(len(providers), 1)
        self.assertEqual(assignments(providers[0]), [("linode", ["{", "source", "=", '"linode/linode"', "version", "=", '"= 4.2.0"', "}"])])

    def test_root_module_boundary_and_fallback_are_exact(self):
        for path in sorted((ROOT / "infrastructure").glob("*.tf")):
            tokens = active_hcl_tokens(path.read_text())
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

        main = self.tokens("infrastructure/main.tf")
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(main)],
            [
                ("data", ("linode_region", "selected")),
                ("module", ("fabric",)),
                ("module", ("firewalls",)),
                ("module", ("server_pool",)),
                ("module", ("client_pools",)),
                ("module", ("edge",)),
            ],
        )
        firewalls = self.single_block(main, "module", ("firewalls",))
        self.assertEqual(
            assignments(firewalls),
            [
                ("source", ['"./modules/firewalls"']),
                ("cluster_name", ["var", ".", "cluster_name"]),
                ("deployment_name", ["var", ".", "deployment_name"]),
                ("identity_tags", ["local", ".", "identity_tags"]),
                ("management_ipv4_cidrs", ["var", ".", "management_ipv4_cidrs"]),
                ("vault_ipv4_cidrs", ["var", ".", "vault_ipv4_cidrs"]),
                ("vpc_ipv4_cidr", ["var", ".", "vpc_cidr"]),
                ("server_vpc_ipv4_cidrs", ["local", ".", "server_vpc_ipv4_cidrs"]),
                ("general_client_vpc_ipv4_cidrs", ["local", ".", "general_client_vpc_ipv4_cidrs"]),
                ("nodebalancer_backend_source_cidr", ["local", ".", "nodebalancer_backend_source_cidr"]),
            ],
        )
        locals_tokens = self.tokens("infrastructure/locals.tf")
        local_body = self.single_block(locals_tokens, "locals")
        expected = {
            "nodebalancer_private_source_cidr": ['"192.168.255.0/24"'],
            "nodebalancer_backend_source_cidr": active_hcl_tokens(
                '''
(
  var.nodebalancer_backend_mode == "vpc" ?
  try(
    var.nodebalancer_vpc_ipv4_cidr != null &&
    can(cidrhost(var.nodebalancer_vpc_ipv4_cidr, 0)) ?
    var.nodebalancer_vpc_ipv4_cidr :
    local.nodebalancer_private_source_cidr,
    local.nodebalancer_private_source_cidr,
  ) :
  local.nodebalancer_private_source_cidr
)
'''
            ),
            "server_nodes": active_hcl_tokens(
                '''
{
  for index in try(range(var.server_pool.count), []) :
  "server-${index + 1}" => merge(var.server_pool, {
    label         = "${var.deployment_name}-server-${index + 1}"
    role          = "server"
    pool          = "server"
    instance_key  = "server-${index + 1}"
    subnet_id     = module.fabric.subnets.server.id
    vpc_ipv4      = try(cidrhost(var.server_subnet_cidr, var.server_pool.host_offset + index), null)
    vpc_ipv4_cidr = try("${cidrhost(var.server_subnet_cidr, var.server_pool.host_offset + index)}/32", null)
  })
}
'''
            ),
            "client_nodes": active_hcl_tokens(
                '''
merge([
  for pool_name in sort(keys(var.client_pools)) : {
    for index in try(range(var.client_pools[pool_name].count), []) :
    "${pool_name}-${index + 1}" => merge(var.client_pools[pool_name], {
      label         = "${var.deployment_name}-${pool_name}-${index + 1}"
      role          = "client"
      pool          = pool_name
      instance_key  = "${pool_name}-${index + 1}"
      subnet_id     = module.fabric.subnets.client.id
      vpc_ipv4      = try(cidrhost(var.client_subnet_cidr, var.client_pools[pool_name].host_offset + index), null)
      vpc_ipv4_cidr = try("${cidrhost(var.client_subnet_cidr, var.client_pools[pool_name].host_offset + index)}/32", null)
    })
  }
]...)
'''
            ),
            "server_vpc_ipv4_cidrs": active_hcl_tokens(
                '''
sort(distinct(compact([
  for node_key in sort(keys(local.server_nodes)) :
  try(local.server_nodes[node_key].vpc_ipv4_cidr, null)
])))
'''
            ),
            "general_client_vpc_ipv4_cidrs": active_hcl_tokens(
                '''
sort(distinct(compact([
  for node_key in sort(keys(local.client_nodes)) :
  try(local.client_nodes[node_key].vpc_ipv4_cidr, null)
  if try(local.client_nodes[node_key].pool == "general", false)
])))
'''
            ),
        }
        for name, expression in expected.items():
            self.assertEqual(self.assignment(local_body, name), expression)

        for variable_tokens in (
            self.tokens("infrastructure/variables.tf"),
            self.tokens("infrastructure/modules/firewalls/variables.tf"),
        ):
            self.assertNotIn(
                ("variable", ("nodebalancer_private_source_cidr",)),
                [(kind, labels) for kind, labels, _ in _block_entries(variable_tokens)],
            )

    def test_resource_renders_the_single_exported_contract_without_attachments(self):
        tokens = self.child_module_tokens()
        resources = [entry for entry in _block_entries(tokens) if entry[0] == "resource"]
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in resources],
            [("resource", ("linode_firewall", "role"))],
        )
        body = resources[0][2]
        self.assertEqual(
            assignments(body),
            [
                ("for_each", ["local", ".", "firewall_contract"]),
                ("label", ["each", ".", "value", ".", "label"]),
                ("tags", ["each", ".", "value", ".", "tags"]),
                ("inbound_policy", ["each", ".", "value", ".", "inbound_policy"]),
                ("outbound_policy", ["each", ".", "value", ".", "outbound_policy"]),
            ],
        )
        self.assertEqual(blocks(body, "outbound"), [])
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(body)],
            [("dynamic", ("inbound",))],
        )
        dynamic = self.single_block(body, "dynamic", ("inbound",))
        self.assertEqual(
            assignments(dynamic),
            [("for_each", ["each", ".", "value", ".", "inbound"])],
        )
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(dynamic)],
            [("content", ())],
        )
        content = self.single_block(dynamic, "content")
        self.assertEqual(
            assignments(content),
            [
                ("label", ["inbound", ".", "value", ".", "label"]),
                ("action", ["inbound", ".", "value", ".", "action"]),
                ("protocol", ["inbound", ".", "value", ".", "protocol"]),
                ("ports", ["inbound", ".", "value", ".", "ports"]),
                ("ipv4", ["inbound", ".", "value", ".", "ipv4"]),
            ],
        )

    def test_exact_matrix_and_safe_contract_sources(self):
        tokens = self.tokens("infrastructure/modules/firewalls/locals.tf")
        body = self.single_block(tokens, "locals")
        expected = active_hcl_tokens(
            '''
locals {
  identity_tags         = sort(distinct(var.identity_tags))
  management_ipv4       = sort(distinct(var.management_ipv4_cidrs))
  vault_ipv4            = sort(distinct(var.vault_ipv4_cidrs))
  server_ipv4           = sort(distinct(var.server_vpc_ipv4_cidrs))
  general_ipv4          = sort(distinct(var.general_client_vpc_ipv4_cidrs))
  general_backup_chunks = chunklist(local.general_ipv4, 255)

  server_inbound = concat(
    [
      { label = "management-apis", action = "ACCEPT", protocol = "TCP", ports = "22,4646,8501", ipv4 = local.management_ipv4 },
      { label = "vault-apis", action = "ACCEPT", protocol = "TCP", ports = "4646,8501", ipv4 = local.vault_ipv4 },
      { label = "nomad-peer-jwks", action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = local.server_ipv4 },
    ],
    [
      for chunk_index, source_chunk in local.general_backup_chunks :
      { label = format("nomad-backup-api-%02d", chunk_index + 1), action = "ACCEPT", protocol = "TCP", ports = "4646", ipv4 = source_chunk }
    ],
    [
      { label = "cluster-tcp", action = "ACCEPT", protocol = "TCP", ports = "4647-4648,8300-8302", ipv4 = [var.vpc_ipv4_cidr] },
      { label = "cluster-udp", action = "ACCEPT", protocol = "UDP", ports = "4648,8301-8302", ipv4 = [var.vpc_ipv4_cidr] },
    ],
  )

  client_private_inbound = [
    { label = "management-ssh", action = "ACCEPT", protocol = "TCP", ports = "22", ipv4 = local.management_ipv4 },
    { label = "private-tcp", action = "ACCEPT", protocol = "TCP", ports = "8301,20000-32000", ipv4 = [var.vpc_ipv4_cidr] },
    { label = "private-udp", action = "ACCEPT", protocol = "UDP", ports = "8301,20000-32000", ipv4 = [var.vpc_ipv4_cidr] },
  ]

  firewall_contract = {
    server = {
      label = "${var.deployment_name}-server-fw", tags = local.identity_tags, inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = local.server_inbound
    }
    general = {
      label = "${var.deployment_name}-general-fw", tags = local.identity_tags, inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = concat(local.client_private_inbound, [{ label = "ingress", action = "ACCEPT", protocol = "TCP", ports = "80,443", ipv4 = [var.nodebalancer_backend_source_cidr] }])
    }
    worker = {
      label = "${var.deployment_name}-worker-fw", tags = local.identity_tags, inbound_policy = "DROP", outbound_policy = "ACCEPT", inbound = local.client_private_inbound
    }
  }
}
'''
        )
        self.assertEqual(assignments(body), assignments(self.single_block(expected, "locals")))

    def test_contract_outputs_are_numeric_and_root_limits_sources(self):
        outputs = self.tokens("infrastructure/modules/firewalls/outputs.tf")
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(outputs)], [("output", ("firewall_ids",)), ("output", ("firewall_contract",))])
        ids = self.single_block(outputs, "output", ("firewall_ids",))
        self.assertEqual(
            assignments(ids),
            [
                (
                    "value",
                    active_hcl_tokens(
                        "{ for role, firewall in linode_firewall.role : role => tonumber(firewall.id) }"
                    ),
                )
            ],
        )
        contract = self.single_block(outputs, "output", ("firewall_contract",))
        self.assertEqual(
            assignments(contract), [("value", ["local", ".", "firewall_contract"])]
        )
        variables = self.tokens("infrastructure/variables.tf")
        for name in ("management_ipv4_cidrs", "vault_ipv4_cidrs"):
            variable = self.single_block(variables, "variable", (name,))
            condition = self.assignment(
                self.single_block(variable, "validation"), "condition"
            )
            self.assertTrue(
                contains_sequence(
                    condition,
                    (
                        "length",
                        "(",
                        "distinct",
                        "(",
                        "var",
                        ".",
                        name,
                        ")",
                        ")",
                        "<",
                        "=",
                        "255",
                    ),
                ),
                f"{name} must retain its root-owned 255-source limit",
            )

        child_variables = self.tokens("infrastructure/modules/firewalls/variables.tf")
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(child_variables)],
            [
                ("variable", ("cluster_name",)),
                ("variable", ("deployment_name",)),
                ("variable", ("identity_tags",)),
                ("variable", ("management_ipv4_cidrs",)),
                ("variable", ("vault_ipv4_cidrs",)),
                ("variable", ("vpc_ipv4_cidr",)),
                ("variable", ("server_vpc_ipv4_cidrs",)),
                ("variable", ("general_client_vpc_ipv4_cidrs",)),
                ("variable", ("nodebalancer_backend_source_cidr",)),
            ],
        )

        for relative_path in (
            "infrastructure/tests/validation.tftest.hcl",
            "infrastructure/tests/firewalls.tftest.hcl",
            "infrastructure/tests/outputs.tftest.hcl",
        ):
            native = self.tokens(relative_path)
            linode = self.single_block(native, "mock_provider", ("linode",))
            firewall = self.single_block(
                linode, "mock_resource", ("linode_firewall",)
            )
            self.assertEqual(
                assignments(firewall), [("defaults", ["{", "id", "=", '"3000"', "}"])]
            )

    def test_native_max_five_backup_fixture_has_complete_single_chunk(self):
        tokens = self.tokens("infrastructure/tests/firewalls.tftest.hcl")
        run = blocks(tokens, "run", ("backup_sources_are_complete_at_max_client_pool_size",))
        self.assertEqual(len(run), 1)
        self.assertEqual(len(blocks(tokens, "run")), 8)
        self.assertEqual(assignments(run[0]), [("command", ["plan"])])
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(run[0])], [("variables", ()), ("assert", ())])
        variables = self.single_block(run[0], "variables")
        self.assertEqual(assignments(variables), [
            ("vpc_cidr", ['"10.80.0.0/15"']),
            ("server_subnet_cidr", ['"10.80.10.0/24"']),
            ("client_subnet_cidr", ['"10.81.0.0/16"']),
            ("nodebalancer_vpc_ipv4_cidr", ['"10.81.0.0/30"']),
            ("client_pools", active_hcl_tokens('{ general = { count = 5, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 4 }, worker = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 } }')),
        ])
        assertions = blocks(run[0], "assert")
        self.assertEqual(len(assertions), 1)
        condition = _assignment_values(assertions[0], "condition")[0]
        self.assertEqual(assignments(assertions[0]), [
            ("condition", MAX_FIVE_FIREWALL_CONDITION),
            ("error_message", ['"Five general clients must produce one complete lexical backup rule without changing any other role rule."']),
        ])
        self.assertTrue(contains_sequence(run[0], ("general", "=", "{", "count", "=", "5")))
        self.assertEqual(condition.count('"nomad-backup-api-01"'), 2)
        self.assertNotIn('"nomad-backup-api-02"', condition)
        self.assertNotIn("slice", condition)
        self.assertFalse(contains_sequence(condition, ("range", "(", "256", ")")))
        expected = {
            '"10.81.0.4/32"',
            '"10.81.0.5/32"',
            '"10.81.0.6/32"',
            '"10.81.0.7/32"',
            '"10.81.0.8/32"',
        }
        self.assertEqual({token for token in condition if token in expected}, expected)
        for source in expected:
            self.assertEqual(condition.count(source), 2)
        self.assertTrue(contains_sequence(condition, ("range", "(", "5", ")")))


class FirewallContractMutationTest(unittest.TestCase):
    """Prove the static contract fails closed when its active HCL is mutated."""

    def source_tokens(self, relative_path):
        return active_hcl_tokens((ROOT / relative_path).read_text())

    def contract(self, method_name, overrides):
        contract = FirewallContractTest(method_name)
        contract.tokens = lambda relative_path: overrides.get(
            relative_path, self.source_tokens(relative_path)
        )
        return contract

    def assert_rejects(self, method_name, overrides):
        with self.assertRaises(AssertionError):
            getattr(self.contract(method_name, overrides), method_name)()

    def replace_local_assignment(self, relative_path, assignment_name, replacement):
        tokens = self.source_tokens(relative_path)
        local_body = blocks(tokens, "locals")[0]
        rebuilt = ["locals", "{"]
        for name, expression in assignments(local_body):
            rebuilt.extend([name, "=", *(replacement if name == assignment_name else expression)])
        rebuilt.append("}")
        return rebuilt

    def replace_sequence(self, tokens, expected, replacement):
        index = next(
            index
            for index in range(len(tokens) - len(expected) + 1)
            if tokens[index : index + len(expected)] == expected
        )
        return [*tokens[:index], *replacement, *tokens[index + len(expected) :]]

    def role_resource_with_nested_block(self, nested_block):
        tokens = self.source_tokens("infrastructure/modules/firewalls/main.tf")
        body = blocks(tokens, "resource", ("linode_firewall", "role"))[0]
        return [
            "resource",
            '"linode_firewall"',
            '"role"',
            "{",
            *body,
            *nested_block,
            "}",
        ]

    def test_mutation_harness_uses_the_injected_active_tokens(self):
        self.assert_rejects(
            "test_root_module_boundary_and_fallback_are_exact",
            {"infrastructure/main.tf": []},
        )

    def test_max_five_native_fixture_rejects_wrong_pool_and_rule_evidence(self):
        path = "infrastructure/tests/firewalls.tftest.hcl"
        source = self.source_tokens(path)
        marker = source.index('"backup_sources_are_complete_at_max_client_pool_size"')
        prefix, fixture = source[:marker], source[marker:]
        method = "test_native_max_five_backup_fixture_has_complete_single_chunk"
        mutations = []

        worker = ["worker", "=", "{", "count", "=", "0"]
        mutations.append([*prefix, *self.replace_sequence(fixture, worker, ["worker", "=", "{", "count", "=", "5"])])
        first_source = fixture.index('"10.81.0.4/32"')
        mutations.append([*prefix, *fixture[:first_source], *fixture[first_source + 1:]])
        mutations.append([*prefix, *fixture[:first_source], fixture[first_source], ",", fixture[first_source], *fixture[first_source + 1:]])
        mutations.append([*prefix, *fixture[:first_source], '"10.81.0.32/32"', *fixture[first_source + 1:]])
        mutations.append([*prefix, *self.replace_sequence(fixture, ['"22,4646,8501"'], ['"22"'])])

        for mutated in mutations:
            self.assert_rejects(method, {path: mutated})

    def test_safe_role_output_does_not_mask_an_unsafe_second_firewall_resource(self):
        unsafe = active_hcl_tokens(
            '''
resource "linode_firewall" "unsafe" {
  for_each = { unsafe = {} }
  label = "unsafe"
}
'''
        )
        self.assert_rejects(
            "test_resource_renders_the_single_exported_contract_without_attachments",
            {
                "infrastructure/modules/firewalls/main.tf": [
                    *self.source_tokens("infrastructure/modules/firewalls/main.tf"),
                    *unsafe,
                ]
            },
        )

    def test_sibling_file_firewall_resource_is_rejected(self):
        unsafe = active_hcl_tokens(
            '''
resource "linode_firewall" "sibling" {
  label = "unsafe"
}
'''
        )
        self.assert_rejects(
            "test_resource_renders_the_single_exported_contract_without_attachments",
            {
                "infrastructure/modules/firewalls/outputs.tf": [
                    *self.source_tokens("infrastructure/modules/firewalls/outputs.tf"),
                    *unsafe,
                ]
            },
        )

    def test_sibling_file_firewall_device_is_rejected(self):
        unsafe = active_hcl_tokens(
            '''
resource "linode_firewall_device" "sibling" {
  firewall_id = 3000
  entity_id = 1000
  entity_type = "linode"
}
'''
        )
        self.assert_rejects(
            "test_resource_renders_the_single_exported_contract_without_attachments",
            {
                "infrastructure/modules/firewalls/outputs.tf": [
                    *self.source_tokens("infrastructure/modules/firewalls/outputs.tf"),
                    *unsafe,
                ]
            },
        )

    def test_dynamic_outbound_nested_in_role_resource_is_rejected(self):
        outbound = active_hcl_tokens(
            '''
dynamic "outbound" {
  for_each = []
  content {}
}
'''
        )
        self.assert_rejects(
            "test_resource_renders_the_single_exported_contract_without_attachments",
            {
                "infrastructure/modules/firewalls/main.tf": self.role_resource_with_nested_block(
                    outbound
                )
            },
        )

    def test_duplicate_role_firewall_resource_is_rejected(self):
        duplicate = self.source_tokens("infrastructure/modules/firewalls/main.tf")
        self.assert_rejects(
            "test_resource_renders_the_single_exported_contract_without_attachments",
            {"infrastructure/modules/firewalls/main.tf": [*duplicate, *duplicate]},
        )

    def test_wrong_direct_resource_binding_is_rejected(self):
        tokens = self.source_tokens("infrastructure/modules/firewalls/main.tf")
        wrong = ["each", ".", "value", ".", "not_label"]
        expected = ["each", ".", "value", ".", "label"]
        index = next(
            index
            for index in range(len(tokens) - len(expected) + 1)
            if tokens[index : index + len(expected)] == expected
        )
        self.assert_rejects(
            "test_resource_renders_the_single_exported_contract_without_attachments",
            {
                "infrastructure/modules/firewalls/main.tf": [
                    *tokens[:index], *wrong, *tokens[index + len(expected) :]
                ]
            },
        )

    def test_decoy_server_host_route_does_not_mask_an_empty_server_map(self):
        mutated = self.replace_local_assignment(
            "infrastructure/locals.tf", "server_nodes", ["{", "}"]
        )
        mutated[-1:-1] = [
            "decoy_server_ipv4", "=", "[", '"10.82.10.10/32"', "]"
        ]
        self.assert_rejects(
            "test_root_module_boundary_and_fallback_are_exact",
            {"infrastructure/locals.tf": mutated},
        )

    def test_widened_fallback_is_rejected(self):
        self.assert_rejects(
            "test_root_module_boundary_and_fallback_are_exact",
            {
                "infrastructure/locals.tf": self.replace_local_assignment(
                    "infrastructure/locals.tf",
                    "nodebalancer_private_source_cidr",
                    ['"0.0.0.0/0"'],
                )
            },
        )

    def test_variable_backed_fallback_is_rejected(self):
        self.assert_rejects(
            "test_root_module_boundary_and_fallback_are_exact",
            {
                "infrastructure/locals.tf": self.replace_local_assignment(
                    "infrastructure/locals.tf",
                    "nodebalancer_private_source_cidr",
                    ["var", ".", "nodebalancer_private_source_cidr"],
                ),
                "infrastructure/variables.tf": [
                    *self.source_tokens("infrastructure/variables.tf"),
                    *active_hcl_tokens(
                        '''
variable "nodebalancer_private_source_cidr" {
  type = string
}
'''
                    ),
                ],
            },
        )

    def test_worker_ingress_hidden_in_a_second_locals_block_is_rejected(self):
        unsafe = active_hcl_tokens(
            '''
locals {
  firewall_contract = {
    worker = {
      inbound = [{ label = "ingress", action = "ACCEPT", protocol = "TCP", ports = "80,443", ipv4 = ["192.168.255.0/24"] }]
    }
  }
}
'''
        )
        self.assert_rejects(
            "test_exact_matrix_and_safe_contract_sources",
            {
                "infrastructure/modules/firewalls/locals.tf": [
                    *self.source_tokens("infrastructure/modules/firewalls/locals.tf"),
                    *unsafe,
                ]
            },
        )

    def test_duplicate_contract_assignment_is_rejected(self):
        duplicate = active_hcl_tokens(
            '''
locals {
  firewall_contract = {
    server = { inbound = [] }
  }
}
'''
        )
        self.assert_rejects(
            "test_exact_matrix_and_safe_contract_sources",
            {
                "infrastructure/modules/firewalls/locals.tf": [
                    *self.source_tokens("infrastructure/modules/firewalls/locals.tf"),
                    *duplicate,
                ]
            },
        )

    def test_unchunked_backup_sources_are_rejected(self):
        self.assert_rejects(
            "test_exact_matrix_and_safe_contract_sources",
            {
                "infrastructure/modules/firewalls/locals.tf": self.replace_local_assignment(
                    "infrastructure/modules/firewalls/locals.tf",
                    "general_backup_chunks",
                    ["[", "local", ".", "general_ipv4", "]"],
                )
            },
        )

    def test_management_256_source_validation_is_rejected(self):
        tokens = self.source_tokens("infrastructure/variables.tf")
        self.assert_rejects(
            "test_contract_outputs_are_numeric_and_root_limits_sources",
            {
                "infrastructure/variables.tf": self.replace_sequence(
                    tokens,
                    [
                        "length",
                        "(",
                        "distinct",
                        "(",
                        "var",
                        ".",
                        "management_ipv4_cidrs",
                        ")",
                        ")",
                        "<",
                        "=",
                        "255",
                    ],
                    [
                        "length",
                        "(",
                        "distinct",
                        "(",
                        "var",
                        ".",
                        "management_ipv4_cidrs",
                        ")",
                        ")",
                        "<",
                        "=",
                        "256",
                    ],
                )
            },
        )

    def test_vault_256_source_validation_is_rejected(self):
        tokens = self.source_tokens("infrastructure/variables.tf")
        self.assert_rejects(
            "test_contract_outputs_are_numeric_and_root_limits_sources",
            {
                "infrastructure/variables.tf": self.replace_sequence(
                    tokens,
                    [
                        "length",
                        "(",
                        "distinct",
                        "(",
                        "var",
                        ".",
                        "vault_ipv4_cidrs",
                        ")",
                        ")",
                        "<",
                        "=",
                        "255",
                    ],
                    [
                        "length",
                        "(",
                        "distinct",
                        "(",
                        "var",
                        ".",
                        "vault_ipv4_cidrs",
                        ")",
                        ")",
                        "<",
                        "=",
                        "256",
                    ],
                )
            },
        )

    def test_server_vpc_rule_cannot_gain_nomad_4646(self):
        tokens = self.source_tokens("infrastructure/modules/firewalls/locals.tf")
        self.assert_rejects(
            "test_exact_matrix_and_safe_contract_sources",
            {
                "infrastructure/modules/firewalls/locals.tf": self.replace_sequence(
                    tokens,
                    ['"4647-4648,8300-8302"'],
                    ['"4646-4648,8300-8302"'],
                )
            },
        )

    def test_server_udp_serf_4648_cannot_be_removed(self):
        tokens = self.source_tokens("infrastructure/modules/firewalls/locals.tf")
        self.assert_rejects(
            "test_exact_matrix_and_safe_contract_sources",
            {
                "infrastructure/modules/firewalls/locals.tf": self.replace_sequence(
                    tokens,
                    ['"4648,8301-8302"'],
                    ['"8301-8302"'],
                )
            },
        )

    def test_safe_tonumber_decoy_does_not_mask_raw_firewall_ids(self):
        unsafe = active_hcl_tokens(
            '''
output "firewall_ids" {
  value = { for role, firewall in linode_firewall.role : role => firewall.id }
}
output "firewall_contract" {
  value = tonumber("3000")
}
'''
        )
        self.assert_rejects(
            "test_contract_outputs_are_numeric_and_root_limits_sources",
            {"infrastructure/modules/firewalls/outputs.tf": unsafe},
        )

    def test_comments_and_heredocs_are_opaque_to_firewall_mutation_guards(self):
        tokens = active_hcl_tokens(
            '''
# resource "linode_firewall" "unsafe" { linodes = [1] }
locals {
  note = <<EOT
resource "linode_firewall" "unsafe" {
  ipv4 = ["0.0.0.0/0"]
}
EOT
}
'''
        )
        self.assertNotIn("linode_firewall", tokens)
        self.assertNotIn('"0.0.0.0/0"', tokens)


if __name__ == "__main__":
    unittest.main()

import unittest

from tests.repository.test_layout import ROOT, active_hcl_tokens
from tests.repository.test_topology_contract import (
    EXPECTED_ROOT_OUTPUT_HEADERS,
    _assignment_values,
    _block_entries,
    assignments,
    blocks,
)


SERVER_KEYS = ["server-1", "server-2", "server-3"]
SERVER_ADDRESSES = [
    'module.server_pool.linode_instance.server["server-1"]',
    'module.server_pool.linode_instance.server["server-2"]',
    'module.server_pool.linode_instance.server["server-3"]',
]
VOLUME_ADDRESSES = [
    'module.server_pool.linode_volume.server_data["server-1"]',
    'module.server_pool.linode_volume.server_data["server-2"]',
    'module.server_pool.linode_volume.server_data["server-3"]',
]

SERVER_NODES_VALIDATION = active_hcl_tokens(
    """try(
  toset(keys(var.server_nodes)) == toset(["server-1", "server-2", "server-3"]) &&
  alltrue([for key, node in var.server_nodes :
    node.count == 3 &&
    node.type == "g6-standard-2" &&
    node.image == "linode/ubuntu24.04" &&
    node.data_volume_gib >= 50 && floor(node.data_volume_gib) == node.data_volume_gib &&
    node.label == "${var.deployment_name}-${key}" &&
    node.role == "server" && node.pool == "server" && node.instance_key == key &&
    node.subnet_id > 0 &&
    node.vpc_ipv4 == cidrhost(node.vpc_ipv4_cidr, 0) &&
    tonumber(split("/", node.vpc_ipv4_cidr)[1]) == 32
  ]),
  false,
)"""
)

PLACEMENT_GROUP_OUTPUT = active_hcl_tokens(
    """{
  id = tonumber(linode_placement_group.server.id)
  label = linode_placement_group.server.label
  region = var.region
  placement_group_type = "anti_affinity:local"
  placement_group_policy = "strict"
  cluster_name = var.cluster_name
  deployment_name = var.deployment_name
}"""
)

SERVER_NODES_OUTPUT = active_hcl_tokens(
    """{
  for key, node in var.server_nodes : key => {
    id = tonumber(linode_instance.server[key].id)
    label = linode_instance.server[key].label
    role = node.role
    pool = node.pool
    instance_key = node.instance_key
    vpc_ipv4 = node.vpc_ipv4
    private_ipv4 = linode_instance.server[key].private_ip_address
    volume = {
      id = tonumber(linode_volume.server_data[key].id)
      label = linode_volume.server_data[key].label
      size = linode_volume.server_data[key].size
      encryption = linode_volume.server_data[key].encryption
      attached_instance_id = linode_volume.server_data[key].linode_id
    }
  }
}"""
)


class ServerPoolContractTest(unittest.TestCase):
    """Active-HCL guardrails for the protected, separately-attached server pool."""

    maxDiff = None

    def tokens(self, relative_path):
        path = ROOT / relative_path
        self.assertTrue(path.is_file(), f"missing required Task 4 file: {relative_path}")
        return active_hcl_tokens(path.read_text())

    def single_block(self, tokens, kind, labels=()):
        matching = blocks(tokens, kind, labels)
        self.assertEqual(len(matching), 1, f"expected one {kind} {tuple(labels)} block")
        return matching[0]

    def assignment(self, body, name):
        matching = _assignment_values(body, name)
        self.assertEqual(len(matching), 1, f"expected one {name} assignment")
        return matching[0]

    def module_tokens(self):
        module = ROOT / "infrastructure/modules/server_pool"
        tokens = []
        for path in sorted(module.glob("*.tf")):
            tokens.extend(self.tokens(path.relative_to(ROOT).as_posix()))
        return tokens

    def assert_rejects(self, test_name, overrides):
        original = self.tokens

        def mutated(relative_path):
            if relative_path in overrides:
                return overrides[relative_path]
            return original(relative_path)

        self.tokens = mutated
        try:
            with self.assertRaises(AssertionError):
                getattr(self, test_name)()
        finally:
            self.tokens = original

    @staticmethod
    def replace_sequence(tokens, old, new):
        for index in range(len(tokens) - len(old) + 1):
            if tokens[index : index + len(old)] == old:
                return [*tokens[:index], *new, *tokens[index + len(old) :]]
        raise AssertionError(f"missing active token sequence: {old}")

    @staticmethod
    def recursive_block_headers(tokens):
        headers = []

        def visit(body):
            for kind, labels, nested in _block_entries(body):
                headers.append((kind, labels))
                visit(nested)

        visit(tokens)
        return headers

    def test_server_pool_child_has_exact_pinned_file_boundary(self):
        module = ROOT / "infrastructure/modules/server_pool"
        self.assertEqual(
            sorted(path.name for path in module.glob("*.tf")),
            ["locals.tf", "main.tf", "outputs.tf", "variables.tf", "versions.tf"],
        )
        tokens = self.tokens("infrastructure/modules/server_pool/versions.tf")
        terraform = self.single_block(tokens, "terraform")
        self.assertEqual(
            self.assignment(terraform, "required_version"),
            ['">= 1.15.5, < 1.16.0"'],
        )
        providers = self.single_block(terraform, "required_providers")
        self.assertEqual(
            assignments(providers),
            [("linode", ["{", "source", "=", '"linode/linode"', "version", "=", '"= 4.2.0"', "}"])],
        )
        self.assertEqual(len(_block_entries(tokens)), 1)

    def test_server_pool_child_rejects_every_unapproved_top_level_and_nested_block(self):
        expected = {
            "infrastructure/modules/server_pool/versions.tf": [
                ("terraform", ()),
                ("required_providers", ()),
            ],
            "infrastructure/modules/server_pool/variables.tf": [
                ("variable", ("cluster_name",)),
                ("variable", ("deployment_name",)),
                ("variable", ("region",)),
                ("variable", ("authorized_keys",)),
                ("variable", ("firewall_id",)),
                ("variable", ("identity_tags",)),
                ("validation", ()),
                ("variable", ("server_nodes",)),
                ("validation", ()),
            ],
            "infrastructure/modules/server_pool/locals.tf": [("locals", ())],
            "infrastructure/modules/server_pool/main.tf": [
                ("resource", ("linode_placement_group", "server")),
                ("resource", ("linode_instance", "server")),
                ("interface", ()),
                ("interface", ()),
                ("ipv4", ()),
                ("placement_group", ()),
                ("resource", ("linode_volume", "server_data")),
            ],
            "infrastructure/modules/server_pool/outputs.tf": [
                ("output", ("identity_tags",)),
                ("output", ("placement_group",)),
                ("output", ("server_nodes",)),
            ],
        }
        forbidden = {"data", "module", "dynamic", "lifecycle", "provisioner"}
        for relative_path, expected_headers in expected.items():
            headers = self.recursive_block_headers(self.tokens(relative_path))
            self.assertEqual(headers, expected_headers, relative_path)
            self.assertTrue(forbidden.isdisjoint(kind for kind, _ in headers), relative_path)

    def test_server_pool_variable_contract_is_exact_and_non_narrowing(self):
        tokens = self.tokens("infrastructure/modules/server_pool/variables.tf")
        entries = _block_entries(tokens)
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in entries],
            [
                ("variable", ("cluster_name",)),
                ("variable", ("deployment_name",)),
                ("variable", ("region",)),
                ("variable", ("authorized_keys",)),
                ("variable", ("firewall_id",)),
                ("variable", ("identity_tags",)),
                ("variable", ("server_nodes",)),
            ],
        )
        expected_types = {
            "cluster_name": ["string"],
            "deployment_name": ["string"],
            "region": ["string"],
            "authorized_keys": ["list", "(", "string", ")"],
            "firewall_id": ["number"],
            "identity_tags": ["list", "(", "string", ")"],
        }
        for name, expected in expected_types.items():
            body = self.single_block(tokens, "variable", (name,))
            self.assertEqual(self.assignment(body, "type"), expected)
            self.assertEqual(self.assignment(body, "nullable"), ["false"])

        identities = self.single_block(tokens, "variable", ("identity_tags",))
        self.assertEqual(len(blocks(identities, "validation")), 1)
        self.assertEqual(
            self.assignment(self.single_block(identities, "validation"), "condition"),
            active_hcl_tokens(
                'sort(distinct(var.identity_tags)) == sort(["nomad-cluster:${var.cluster_name}", "nomad-deployment:${var.deployment_name}",])'
            ),
        )

        nodes = self.single_block(tokens, "variable", ("server_nodes",))
        self.assertEqual(self.assignment(nodes, "nullable"), ["false"])
        self.assertEqual(
            self.assignment(nodes, "type"),
            active_hcl_tokens(
                """map(object({
count = number
type = string
image = string
host_offset = number
data_volume_gib = number
label = string
role = string
pool = string
instance_key = string
subnet_id = number
vpc_ipv4 = string
vpc_ipv4_cidr = string
}))"""
            ),
        )
        validation = self.single_block(nodes, "validation")
        self.assertEqual(assignments(validation), [
            ("condition", SERVER_NODES_VALIDATION),
            (
                "error_message",
                ['"server_nodes must be the three validated server-1 through server-3 Ubuntu 24.04 g6-standard-2 topology objects with fixed VPC /32 addresses and integer data volumes of at least 50 GiB."'],
            ),
        ])

    def test_root_wires_only_existing_server_topology_and_server_firewall(self):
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
        pool = self.single_block(main, "module", ("server_pool",))
        self.assertEqual(
            assignments(pool),
            [
                ("source", ['"./modules/server_pool"']),
                ("cluster_name", ["var", ".", "cluster_name"]),
                ("deployment_name", ["var", ".", "deployment_name"]),
                ("identity_tags", ["local", ".", "identity_tags"]),
                ("region", ["var", ".", "region"]),
                ("authorized_keys", ["var", ".", "authorized_keys"]),
                ("firewall_id", ["module", ".", "firewalls", ".", "firewall_ids", ".", "server"]),
                ("server_nodes", ["local", ".", "server_nodes"]),
            ],
        )
        for relative_path in ("infrastructure/main.tf", "infrastructure/locals.tf", "infrastructure/variables.tf", "infrastructure/providers.tf", "infrastructure/versions.tf", "infrastructure/backend.tf", "infrastructure/outputs.tf"):
            tokens = self.tokens(relative_path)
            self.assertEqual(blocks(tokens, "resource"), [])
            output_headers = [
                (kind, labels)
                for kind, labels, _ in _block_entries(tokens)
                if kind == "output"
            ]
            self.assertEqual(
                output_headers,
                EXPECTED_ROOT_OUTPUT_HEADERS if relative_path.endswith("/outputs.tf") else [],
            )
            self.assertEqual(blocks(tokens, "check"), [])

    def test_exact_strict_placement_group_contract(self):
        tokens = self.module_tokens()
        resources = [entry for entry in _block_entries(tokens) if entry[0] == "resource"]
        group = [entry for entry in resources if entry[1] == ("linode_placement_group", "server")]
        self.assertEqual(len(group), 1)
        self.assertEqual(
            assignments(group[0][2]),
            [
                ("label", ['"${var.deployment_name}-server"']),
                ("region", ["var", ".", "region"]),
                ("placement_group_type", ['"anti_affinity:local"']),
                ("placement_group_policy", ['"strict"']),
            ],
        )
        self.assertEqual(blocks(group[0][2], "lifecycle"), [])
        self.assertFalse(any("placement_group_assignment" in labels[0] for _, labels, _ in resources))

    def test_three_keyed_servers_have_exact_network_identity_and_placement(self):
        tokens = self.module_tokens()
        instance = self.single_block(tokens, "resource", ("linode_instance", "server"))
        self.assertEqual(
            assignments(instance),
            [
                ("for_each", ["var", ".", "server_nodes"]),
                ("label", ["each", ".", "value", ".", "label"]),
                ("region", ["var", ".", "region"]),
                ("type", ["each", ".", "value", ".", "type"]),
                ("image", ["each", ".", "value", ".", "image"]),
                ("authorized_keys", ["var", ".", "authorized_keys"]),
                ("tags", ["local", ".", "identity_tags"]),
                ("firewall_id", ["var", ".", "firewall_id"]),
                ("private_ip", ["true"]),
                ("interface_generation", ['"legacy_config"']),
            ],
        )
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(instance)],
            [("interface", ()), ("interface", ()), ("placement_group", ())],
        )
        interfaces = blocks(instance, "interface")
        self.assertEqual(len(interfaces), 2)
        self.assertEqual(assignments(interfaces[0]), [("purpose", ['"public"'])])
        self.assertEqual(assignments(interfaces[1]), [("purpose", ['"vpc"']), ("subnet_id", ["each", ".", "value", ".", "subnet_id"])])
        ipv4 = self.single_block(interfaces[1], "ipv4")
        self.assertEqual(assignments(ipv4), [("vpc", ["each", ".", "value", ".", "vpc_ipv4"])])
        placement = self.single_block(instance, "placement_group")
        self.assertEqual(assignments(placement), [("id", ["tonumber", "(", "linode_placement_group", ".", "server", ".", "id", ")"])])
        self.assertEqual(blocks(instance, "lifecycle"), [])

    def test_server_data_volumes_are_separate_stable_encrypted_attachments(self):
        tokens = self.module_tokens()
        resources = [entry for entry in _block_entries(tokens) if entry[0] == "resource"]
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in resources],
            [
                ("resource", ("linode_placement_group", "server")),
                ("resource", ("linode_instance", "server")),
                ("resource", ("linode_volume", "server_data")),
            ],
        )
        volume = self.single_block(tokens, "resource", ("linode_volume", "server_data"))
        self.assertEqual(
            assignments(volume),
            [
                ("for_each", ["var", ".", "server_nodes"]),
                ("label", ['"${var.deployment_name}-${each.key}-data"']),
                ("region", ["var", ".", "region"]),
                ("size", ["each", ".", "value", ".", "data_volume_gib"]),
                ("linode_id", ["tonumber", "(", "linode_instance", ".", "server", "[", "each", ".", "key", "]", ".", "id", ")"]),
                ("tags", ["local", ".", "identity_tags"]),
                ("encryption", ['"enabled"']),
            ],
        )
        self.assertEqual(_block_entries(volume), [])
        forbidden = {"disk", "config", "linode_instance_config", "linode_volume_attachment", "provisioner", "user_data", "stackscript"}
        self.assertTrue(forbidden.isdisjoint(tokens))
        self.assertEqual(SERVER_ADDRESSES, [f'module.server_pool.linode_instance.server["server-{index}"]' for index in range(1, 4)])
        self.assertEqual(VOLUME_ADDRESSES, [f'module.server_pool.linode_volume.server_data["server-{index}"]' for index in range(1, 4)])

    def test_typed_outputs_and_mock_defaults_are_safe(self):
        outputs = self.tokens("infrastructure/modules/server_pool/outputs.tf")
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(outputs)],
            [("output", ("identity_tags",)), ("output", ("placement_group",)), ("output", ("server_nodes",))],
        )
        self.assertEqual(self.assignment(self.single_block(outputs, "output", ("identity_tags",)), "value"), ["local", ".", "identity_tags"])
        self.assertEqual(
            self.assignment(self.single_block(outputs, "output", ("placement_group",)), "value"),
            PLACEMENT_GROUP_OUTPUT,
        )
        self.assertEqual(
            self.assignment(self.single_block(outputs, "output", ("server_nodes",)), "value"),
            SERVER_NODES_OUTPUT,
        )
        expected_defaults = {
            "linode_firewall": ["{", "id", "=", '"3000"', "}"],
            "linode_placement_group": ["{", "id", "=", '"4000"', ",", "is_compliant", "=", "true", ",", "members", "=", "[", "]", "}"],
            "linode_instance": ["{", "id", "=", '"5000"', ",", "private_ip_address", "=", '"192.168.128.10"', "}"],
            "linode_volume": ["{", "id", "=", '"6000"', ",", "io_ready", "=", "true", ",", "encryption", "=", '"enabled"', "}"],
            "linode_nodebalancer": active_hcl_tokens('''{
  id       = "7000"
  hostname = "example-nomad.us-ord.nodebalancer.linode.com"
  ipv4     = "203.0.113.80"
  ipv6     = "2001:db8::80"
}'''),
            "linode_nodebalancer_config": active_hcl_tokens('{ id = "7100" }'),
            "linode_nodebalancer_node": active_hcl_tokens('{ id = "7200", status = "UP", vpc_config_id = 7300 }'),
        }
        for relative_path in (
            "infrastructure/tests/validation.tftest.hcl",
            "infrastructure/tests/firewalls.tftest.hcl",
            "infrastructure/tests/server_pool.tftest.hcl",
            "infrastructure/tests/client_pool.tftest.hcl",
            "infrastructure/tests/outputs.tftest.hcl",
        ):
            native = self.tokens(relative_path)
            provider = self.single_block(native, "mock_provider", ("linode",))
            for resource, defaults in expected_defaults.items():
                mock = self.single_block(provider, "mock_resource", (resource,))
                self.assertEqual(self.assignment(mock, "defaults"), defaults)

    def test_mutation_guards_reject_unsafe_active_hcl_but_ignore_comments_and_heredocs(self):
        main = self.tokens("infrastructure/modules/server_pool/main.tf")
        unsafe = active_hcl_tokens('resource "linode_volume" "server_data_copy" { for_each = var.server_nodes encryption = "disabled" }')
        self.assert_rejects(
            "test_server_data_volumes_are_separate_stable_encrypted_attachments",
            {"infrastructure/modules/server_pool/main.tf": [*main, *unsafe]},
        )
        comments = active_hcl_tokens('''# resource "linode_instance_config" "unsafe" {}
locals { note = <<EOT
resource "linode_volume" "unsafe" { encryption = "disabled" }
EOT
}''')
        self.assertNotIn("linode_instance_config", comments)
        self.assertNotIn("linode_volume", comments)

    def test_active_token_mutations_reject_topology_network_volume_output_and_variable_bypasses(self):
        main = self.tokens("infrastructure/modules/server_pool/main.tf")
        root = self.tokens("infrastructure/main.tf")
        variables = self.tokens("infrastructure/modules/server_pool/variables.tf")
        outputs = self.tokens("infrastructure/modules/server_pool/outputs.tf")

        self.assert_rejects(
            "test_root_wires_only_existing_server_topology_and_server_firewall",
            {
                "infrastructure/main.tf": self.replace_sequence(
                    root,
                    ["server_nodes", "=", "local", ".", "server_nodes"],
                    ["server_nodes", "=", "local", ".", "decoy_server_nodes"],
                )
            },
        )
        self.assert_rejects(
            "test_root_wires_only_existing_server_topology_and_server_firewall",
            {
                "infrastructure/main.tf": self.replace_sequence(
                    root,
                    ["firewall_id", "=", "module", ".", "firewalls", ".", "firewall_ids", ".", "server"],
                    ["firewall_id", "=", "module", ".", "firewalls", ".", "firewall_ids", ".", "general"],
                )
            },
        )
        for old, new, test_name in (
            (['"strict"'], ['"flexible"'], "test_exact_strict_placement_group_contract"),
            (["private_ip", "=", "true"], ["private_ip", "=", "false"], "test_three_keyed_servers_have_exact_network_identity_and_placement"),
            (["interface_generation", "=", '"legacy_config"'], ["interface_generation", "=", '"new"'], "test_three_keyed_servers_have_exact_network_identity_and_placement"),
            (["encryption", "=", '"enabled"'], ["encryption", "=", '"disabled"'], "test_server_data_volumes_are_separate_stable_encrypted_attachments"),
            (["linode_id", "=", "tonumber", "(", "linode_instance", ".", "server", "[", "each", ".", "key", "]", ".", "id", ")"], ["linode_id", "=", "0"], "test_server_data_volumes_are_separate_stable_encrypted_attachments"),
        ):
            with self.subTest(old=old):
                self.assert_rejects(test_name, {"infrastructure/modules/server_pool/main.tf": self.replace_sequence(main, old, new)})
        self.assert_rejects(
            "test_server_data_volumes_are_separate_stable_encrypted_attachments",
            {"infrastructure/modules/server_pool/main.tf": [*main, *active_hcl_tokens('resource "linode_instance_config" "unsafe" {}')]},
        )
        self.assert_rejects(
            "test_typed_outputs_and_mock_defaults_are_safe",
            {
                "infrastructure/modules/server_pool/outputs.tf": self.replace_sequence(
                    outputs,
                    ["id", "=", "tonumber", "(", "linode_instance", ".", "server", "[", "key", "]", ".", "id", ")"],
                    ["id", "=", "linode_instance", ".", "server", "[", "key", "]", ".", "id"],
                )
            },
        )
        self.assert_rejects(
            "test_typed_outputs_and_mock_defaults_are_safe",
            {"infrastructure/modules/server_pool/outputs.tf": [*outputs, *active_hcl_tokens('output "public_ip" { value = "unsafe" }')]},
        )
        self.assert_rejects(
            "test_server_pool_variable_contract_is_exact_and_non_narrowing",
            {
                "infrastructure/modules/server_pool/variables.tf": self.replace_sequence(
                    variables, ["nullable", "=", "false"], ["nullable", "=", "true"]
                )
            },
        )
        self.assert_rejects(
            "test_server_pool_variable_contract_is_exact_and_non_narrowing",
            {
                "infrastructure/modules/server_pool/variables.tf": self.replace_sequence(
                    variables,
                    ["node", ".", "data_volume_gib", ">", "=", "50"],
                    ["node", ".", "data_volume_gib", "=", "=", "50"],
                )
            },
        )

    def test_server_nodes_validation_disjunction_is_rejected(self):
        variables = self.tokens("infrastructure/modules/server_pool/variables.tf")
        self.assert_rejects(
            "test_server_pool_variable_contract_is_exact_and_non_narrowing",
            {
                "infrastructure/modules/server_pool/variables.tf": self.replace_sequence(
                    variables,
                    ["false", ",", ")"],
                    ["false", ",", ")", "|", "|", "true"],
                )
            },
        )

    def test_volume_replace_trigger_lifecycle_is_rejected(self):
        main = self.tokens("infrastructure/modules/server_pool/main.tf")
        lifecycle = active_hcl_tokens(
            """lifecycle {
  replace_triggered_by = [linode_instance.server[each.key]]
}"""
        )
        self.assert_rejects(
            "test_server_data_volumes_are_separate_stable_encrypted_attachments",
            {"infrastructure/modules/server_pool/main.tf": [*main[:-1], *lifecycle, main[-1]]},
        )

    def test_dynamic_third_interface_is_rejected(self):
        main = self.tokens("infrastructure/modules/server_pool/main.tf")
        dynamic_interface = active_hcl_tokens(
            """dynamic "interface" {
  for_each = [1]
  content {
    purpose = "public"
  }
}"""
        )
        self.assert_rejects(
            "test_three_keyed_servers_have_exact_network_identity_and_placement",
            {
                "infrastructure/modules/server_pool/main.tf": self.replace_sequence(
                    main,
                    ["placement_group", "{"],
                    [*dynamic_interface, "placement_group", "{"],
                )
            },
        )

    def test_raw_placement_group_id_cannot_hide_behind_a_nested_numeric_decoy(self):
        outputs = self.tokens("infrastructure/modules/server_pool/outputs.tf")
        self.assert_rejects(
            "test_typed_outputs_and_mock_defaults_are_safe",
            {
                "infrastructure/modules/server_pool/outputs.tf": self.replace_sequence(
                    outputs,
                    ["id", "=", "tonumber", "(", "linode_placement_group", ".", "server", ".", "id", ")"],
                    [
                        "id", "=", "linode_placement_group", ".", "server", ".", "id", ",",
                        "decoy", "=", "{", "id", "=", "tonumber", "(", "linode_placement_group", ".", "server", ".", "id", ")", "}",
                    ],
                )
            },
        )

    def test_mutation_harness_uses_injected_active_tokens(self):
        main = self.tokens("infrastructure/modules/server_pool/main.tf")
        self.assert_rejects(
            "test_exact_strict_placement_group_contract",
            {
                "infrastructure/modules/server_pool/main.tf": self.replace_sequence(
                    main, ['"strict"'], ['"flexible"']
                )
            },
        )

    def test_sibling_file_unapproved_data_module_and_workload_blocks_are_rejected(self):
        locals_tokens = self.tokens("infrastructure/modules/server_pool/locals.tf")
        fixtures = {
            "data": active_hcl_tokens('data "linode_account" "unsafe" {}'),
            "module": active_hcl_tokens('module "unsafe" { source = "./unsafe" }'),
            "workload": active_hcl_tokens('resource "nomad_job" "unsafe" {}'),
        }
        for name, fixture in fixtures.items():
            with self.subTest(block=name):
                self.assert_rejects(
                    "test_server_pool_child_rejects_every_unapproved_top_level_and_nested_block",
                    {"infrastructure/modules/server_pool/locals.tf": [*locals_tokens, *fixture]},
                )

    def test_data_volume_upper_bound_that_excludes_51_gib_is_rejected(self):
        variables = self.tokens("infrastructure/modules/server_pool/variables.tf")
        self.assert_rejects(
            "test_server_pool_variable_contract_is_exact_and_non_narrowing",
            {
                "infrastructure/modules/server_pool/variables.tf": self.replace_sequence(
                    variables,
                    ["false", ",", ")"],
                    [
                        "false", ",", ")", "&&", "alltrue", "(", "[", "for", "key", ",", "node", "in",
                        "var", ".", "server_nodes", ":", "node", ".", "data_volume_gib", "<", "=", "50", "]", ")",
                    ],
                )
            },
        )

    def test_data_volume_exact_50_narrowing_is_rejected(self):
        variables = self.tokens("infrastructure/modules/server_pool/variables.tf")
        self.assert_rejects(
            "test_server_pool_variable_contract_is_exact_and_non_narrowing",
            {
                "infrastructure/modules/server_pool/variables.tf": self.replace_sequence(
                    variables,
                    ["node", ".", "data_volume_gib", ">", "=", "50"],
                    ["node", ".", "data_volume_gib", "=", "=", "50"],
                )
            },
        )

    def test_relaxed_key_set_and_fractional_volume_validation_are_rejected(self):
        variables = self.tokens("infrastructure/modules/server_pool/variables.tf")
        mutations = {
            "key-set": self.replace_sequence(
                variables,
                ['"server-1"', ",", '"server-2"', ",", '"server-3"'],
                ['"server-1"', ",", '"server-2"'],
            ),
            "integer": self.replace_sequence(
                variables,
                ["floor", "(", "node", ".", "data_volume_gib", ")", "=", "=", "node", ".", "data_volume_gib"],
                ["true"],
            ),
        }
        for name, mutated in mutations.items():
            with self.subTest(validation=name):
                self.assert_rejects(
                    "test_server_pool_variable_contract_is_exact_and_non_narrowing",
                    {"infrastructure/modules/server_pool/variables.tf": mutated},
                )

    def test_instance_and_volume_raw_ids_cannot_hide_behind_numeric_decoys(self):
        outputs = self.tokens("infrastructure/modules/server_pool/outputs.tf")
        mutations = {
            "instance": self.replace_sequence(
                outputs,
                ["id", "=", "tonumber", "(", "linode_instance", ".", "server", "[", "key", "]", ".", "id", ")"],
                [
                    "id", "=", "linode_instance", ".", "server", "[", "key", "]", ".", "id", ",",
                    "decoy", "=", "{", "id", "=", "tonumber", "(", "linode_instance", ".", "server", "[", "key", "]", ".", "id", ")", "}",
                ],
            ),
            "volume": self.replace_sequence(
                outputs,
                ["id", "=", "tonumber", "(", "linode_volume", ".", "server_data", "[", "key", "]", ".", "id", ")"],
                [
                    "id", "=", "linode_volume", ".", "server_data", "[", "key", "]", ".", "id", ",",
                    "decoy", "=", "{", "id", "=", "tonumber", "(", "linode_volume", ".", "server_data", "[", "key", "]", ".", "id", ")", "}",
                ],
            ),
        }
        for resource, mutated in mutations.items():
            with self.subTest(resource=resource):
                self.assert_rejects(
                    "test_typed_outputs_and_mock_defaults_are_safe",
                    {"infrastructure/modules/server_pool/outputs.tf": mutated},
                )

    def test_network_and_attachment_surface_mutations_are_rejected(self):
        main = self.tokens("infrastructure/modules/server_pool/main.tf")
        mutations = {
            "missing-public-interface": self.replace_sequence(
                main,
                ["interface", "{", "purpose", "=", '"public"', "}"],
                [],
            ),
            "vpc-auto-address": self.replace_sequence(
                main,
                ["vpc", "=", "each", ".", "value", ".", "vpc_ipv4"],
                [],
            ),
            "inline-disk": self.replace_sequence(
                main,
                ["placement_group", "{"],
                ["disk", "{", "size", "=", "50", "}", "placement_group", "{"],
            ),
            "wrong-volume-key": self.replace_sequence(
                main,
                ["linode_instance", ".", "server", "[", "each", ".", "key", "]"],
                ["linode_instance", ".", "server", "[", '"server-1"', "]"],
            ),
        }
        targets = {
            "missing-public-interface": "test_three_keyed_servers_have_exact_network_identity_and_placement",
            "vpc-auto-address": "test_three_keyed_servers_have_exact_network_identity_and_placement",
            "inline-disk": "test_three_keyed_servers_have_exact_network_identity_and_placement",
            "wrong-volume-key": "test_server_data_volumes_are_separate_stable_encrypted_attachments",
        }
        for name, mutated in mutations.items():
            with self.subTest(surface=name):
                self.assert_rejects(
                    targets[name],
                    {"infrastructure/modules/server_pool/main.tf": mutated},
                )

    def test_placement_identity_and_unmanaged_resource_mutations_are_rejected(self):
        main = self.tokens("infrastructure/modules/server_pool/main.tf")
        mutations = {
            "cluster-derived-label": self.replace_sequence(
                main,
                ["label", "=", '"${var.deployment_name}-server"'],
                ["label", "=", '"${var.cluster_name}-server"'],
            ),
            "placement-tag": self.replace_sequence(
                main,
                ["placement_group_policy", "=", '"strict"'],
                ["placement_group_policy", "=", '"strict"', "tags", "=", "local", ".", "identity_tags"],
            ),
            "placement-assignment-resource": [
                *main,
                *active_hcl_tokens('resource "linode_placement_group_assignment" "unsafe" {}'),
            ],
            "missing-server-data": self.replace_sequence(
                main,
                ['"linode_volume"', '"server_data"'],
                ['"linode_volume"', '"not_server_data"'],
            ),
        }
        targets = {
            "cluster-derived-label": "test_exact_strict_placement_group_contract",
            "placement-tag": "test_exact_strict_placement_group_contract",
            "placement-assignment-resource": "test_server_data_volumes_are_separate_stable_encrypted_attachments",
            "missing-server-data": "test_server_data_volumes_are_separate_stable_encrypted_attachments",
        }
        for name, mutated in mutations.items():
            with self.subTest(placement=name):
                self.assert_rejects(
                    targets[name],
                    {"infrastructure/modules/server_pool/main.tf": mutated},
                )

    def test_identity_validation_and_instance_configuration_escape_hatches_are_rejected(self):
        variables = self.tokens("infrastructure/modules/server_pool/variables.tf")
        main = self.tokens("infrastructure/modules/server_pool/main.tf")
        identity = self.single_block(variables, "variable", ("identity_tags",))
        identity_condition = self.assignment(
            self.single_block(identity, "validation"), "condition"
        )
        self.assert_rejects(
            "test_server_pool_variable_contract_is_exact_and_non_narrowing",
            {
                "infrastructure/modules/server_pool/variables.tf": self.replace_sequence(
                    variables,
                    identity_condition,
                    ["true"],
                )
            },
        )
        mutations = {
            "inline-config": self.replace_sequence(
                main,
                ["placement_group", "{"],
                ["config", "{", "label", "=", '"unsafe"', "}", "placement_group", "{"],
            ),
            "user-data": self.replace_sequence(
                main,
                ["interface_generation", "=", '"legacy_config"'],
                ["interface_generation", "=", '"legacy_config"', "user_data", "=", '"unsafe"'],
            ),
            "provisioner": self.replace_sequence(
                main,
                ["placement_group", "{"],
                ["provisioner", '"local-exec"', "{", "command", "=", '"unsafe"', "}", "placement_group", "{"],
            ),
        }
        for name, mutated in mutations.items():
            with self.subTest(escape_hatch=name):
                self.assert_rejects(
                    "test_three_keyed_servers_have_exact_network_identity_and_placement",
                    {"infrastructure/modules/server_pool/main.tf": mutated},
                )


if __name__ == "__main__":
    unittest.main()

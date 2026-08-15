import unittest

from tests.repository.test_layout import ROOT, active_hcl_tokens
from tests.repository.test_topology_contract import (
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
        condition = self.assignment(validation, "condition")
        for expected in (
            ("toset", "(", "keys", "(", "var", ".", "server_nodes", ")", ")", "=", "=", "toset", "(", "[", '"server-1"', ",", '"server-2"', ",", '"server-3"', "]", ")"),
            ("node", ".", "count", "=", "=", "3"),
            ("node", ".", "type", "=", "=", '"g6-standard-2"'),
            ("node", ".", "image", "=", "=", '"linode/ubuntu24.04"'),
            ("node", ".", "data_volume_gib", ">", "=", "50"),
            ("floor", "(", "node", ".", "data_volume_gib", ")", "=", "=", "node", ".", "data_volume_gib"),
            ("node", ".", "label", "=", "=", '"${var.deployment_name}-${key}"'),
            ("node", ".", "role", "=", "=", '"server"'),
            ("node", ".", "pool", "=", "=", '"server"'),
            ("node", ".", "instance_key", "=", "=", "key"),
            ("node", ".", "subnet_id", ">", "0"),
            ("node", ".", "vpc_ipv4", "=", "=", "cidrhost", "(", "node", ".", "vpc_ipv4_cidr", ",", "0", ")"),
            ("tonumber", "(", "split", "(", '"/"', ",", "node", ".", "vpc_ipv4_cidr", ")", "[", "1", "]", ")", "=", "=", "32"),
        ):
            self.assertIn(list(expected), [condition[index : index + len(expected)] for index in range(len(condition) - len(expected) + 1)])
        self.assertNotIn(["node", ".", "data_volume_gib", "=", "=", "50"], [condition[index : index + 7] for index in range(len(condition) - 6)])

    def test_root_wires_only_existing_server_topology_and_server_firewall(self):
        main = self.tokens("infrastructure/main.tf")
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(main)],
            [("module", ("fabric",)), ("module", ("firewalls",)), ("module", ("server_pool",))],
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
        for relative_path in ("infrastructure/main.tf", "infrastructure/locals.tf", "infrastructure/variables.tf", "infrastructure/providers.tf", "infrastructure/versions.tf", "infrastructure/backend.tf"):
            tokens = self.tokens(relative_path)
            self.assertEqual(blocks(tokens, "resource"), [])
            self.assertEqual(blocks(tokens, "output"), [])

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
        placement = self.assignment(self.single_block(outputs, "output", ("placement_group",)), "value")
        self.assertIn(["id", "=", "tonumber", "(", "linode_placement_group", ".", "server", ".", "id", ")"], [placement[index:index + 10] for index in range(len(placement) - 9)])
        for token in ('"anti_affinity:local"', '"strict"'):
            self.assertIn(token, placement)
        nodes = self.assignment(self.single_block(outputs, "output", ("server_nodes",)), "value")
        for expected in (
            ["id", "=", "tonumber", "(", "linode_instance", ".", "server", "[", "key", "]", ".", "id", ")"],
            ["id", "=", "tonumber", "(", "linode_volume", ".", "server_data", "[", "key", "]", ".", "id", ")"],
            ["attached_instance_id", "=", "linode_volume", ".", "server_data", "[", "key", "]", ".", "linode_id"],
            ["private_ipv4", "=", "linode_instance", ".", "server", "[", "key", "]", ".", "private_ip_address"],
        ):
            self.assertIn(expected, [nodes[index:index + len(expected)] for index in range(len(nodes) - len(expected) + 1)])
        self.assertNotIn("public_ip", nodes)
        expected_defaults = {
            "linode_firewall": ['"3000"'],
            "linode_placement_group": ['"4000"'],
            "linode_instance": ['"5000"'],
            "linode_volume": ['"6000"'],
        }
        for relative_path in (
            "infrastructure/tests/validation.tftest.hcl",
            "infrastructure/tests/firewalls.tftest.hcl",
            "infrastructure/tests/server_pool.tftest.hcl",
        ):
            native = self.tokens(relative_path)
            provider = self.single_block(native, "mock_provider", ("linode",))
            for resource, identifier in expected_defaults.items():
                mock = self.single_block(provider, "mock_resource", (resource,))
                self.assertIn(identifier[0], self.assignment(mock, "defaults"))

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


if __name__ == "__main__":
    unittest.main()

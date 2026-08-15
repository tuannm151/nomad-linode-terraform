import unittest

from tests.repository.test_layout import ROOT, active_hcl_tokens
from tests.repository.test_topology_contract import _block_entries, _assignment_values, assignments, blocks


class FirewallContractTest(unittest.TestCase):
    """Static guardrails for the single, normalized firewall contract."""

    maxDiff = None

    def tokens(self, relative_path):
        path = ROOT / relative_path
        self.assertTrue(path.is_file(), f"missing required Task 3 file: {relative_path}")
        return active_hcl_tokens(path.read_text())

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
        main = self.tokens("infrastructure/main.tf")
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(main)],
            [("module", ("fabric",)), ("module", ("firewalls",))],
        )
        firewalls = blocks(main, "module", ("firewalls",))[0]
        self.assertEqual(_assignment_values(firewalls, "source"), [['"./modules/firewalls"']])
        self.assertEqual(_assignment_values(firewalls, "nodebalancer_backend_source_cidr"), [["local", ".", "nodebalancer_backend_source_cidr"]])
        locals_tokens = self.tokens("infrastructure/locals.tf")
        local_body = blocks(locals_tokens, "locals")[0]
        self.assertEqual(_assignment_values(local_body, "nodebalancer_private_source_cidr"), [['"192.168.255.0/24"']])
        self.assertEqual(len(_assignment_values(local_body, "nodebalancer_backend_source_cidr")), 1)

    def test_resource_renders_the_single_exported_contract_without_attachments(self):
        tokens = self.tokens("infrastructure/modules/firewalls/main.tf")
        resources = blocks(tokens, "resource", ("linode_firewall", "role"))
        self.assertEqual(len(resources), 1)
        self.assertEqual(blocks(tokens, "resource", ("linode_firewall_device",)), [])
        body = resources[0]
        self.assertEqual(_assignment_values(body, "for_each"), [["local", ".", "firewall_contract"]])
        for name in ("label", "tags", "inbound_policy", "outbound_policy"):
            self.assertEqual(len(_assignment_values(body, name)), 1)
        self.assertEqual(blocks(body, "outbound"), [])
        self.assertEqual(len(blocks(body, "dynamic", ("inbound",))), 1)
        self.assertEqual(_assignment_values(body, "linodes"), [])
        self.assertEqual(_assignment_values(body, "nodebalancers"), [])
        self.assertEqual(_assignment_values(body, "interfaces"), [])

    def test_exact_matrix_and_safe_contract_sources(self):
        tokens = self.tokens("infrastructure/modules/firewalls/locals.tf")
        body = blocks(tokens, "locals")[0]
        text = " ".join(tokens)
        for required in (
            '"management-apis"', '"vault-apis"', '"nomad-peer-jwks"',
            '"nomad-backup-api-%02d"', '"cluster-tcp"', '"cluster-udp"',
            '"management-ssh"', '"private-tcp"', '"private-udp"', '"ingress"',
            '"22,4646,8501"', '"4647-4648,8300-8302"', '"4648,8301-8302"',
            '"80,443"', '"DROP"', '"ACCEPT"',
        ):
            self.assertIn(required, text)
        self.assertNotIn('"0.0.0.0/0"', text)
        self.assertNotIn('"::/0"', text)
        self.assertEqual(len(_assignment_values(body, "firewall_contract")), 1)
        self.assertEqual(len(_assignment_values(body, "general_backup_chunks")), 1)

    def test_contract_outputs_are_numeric_and_root_limits_sources(self):
        outputs = self.tokens("infrastructure/modules/firewalls/outputs.tf")
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(outputs)], [("output", ("firewall_ids",)), ("output", ("firewall_contract",))])
        self.assertIn("tonumber", outputs)
        variables = self.tokens("infrastructure/variables.tf")
        self.assertGreaterEqual(variables.count("length"), 1)
        text = " ".join(variables)
        self.assertIn("255", text)


if __name__ == "__main__":
    unittest.main()

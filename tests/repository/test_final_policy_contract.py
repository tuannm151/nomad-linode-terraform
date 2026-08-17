import hashlib
import json
import os
import re
import stat
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]


class FinalPolicyContractTest(unittest.TestCase):
    def test_exact_tracked_boundary(self):
        expected = {
            ".github/workflows/infrastructure.yml", ".tflint.hcl", ".tool-versions",
            "tools/checksums.sha256", "tools/trust/cloudflare-origin-ca-rsa.pem",
            "tools/trust/cloudflare-origin-ca-ecc.pem", "scripts/install-tools.sh",
            "scripts/ci-gate.sh", "scripts/plan-reviewed.sh", "scripts/apply-reviewed.sh",
            "scripts/__init__.py", "scripts/infra_guard/__init__.py",
            "scripts/infra_guard/common.py", "scripts/infra_guard/hcl_policy.py",
            "scripts/infra_guard/plan.py", "scripts/infra_guard/linode.py",
            "scripts/infra_guard/cloudflare.py", "scripts/infra_guard/seal.py",
            "scripts/infra_guard/cli.py",
            "infrastructure/environments/example/dns-publication.json.example",
            "tests/repository/test_final_policy_contract.py",
            "tests/repository/test_infra_guard.py", "tests/repository/test_cloudflare_guard.py",
            "Makefile", "README.md",
        }
        missing = sorted(p for p in expected if not (REPO / p).exists())
        self.assertEqual([], missing)
        for p in expected:
            mode = stat.S_IMODE((REPO / p).stat().st_mode)
            want = 0o755 if p.startswith("scripts/") and p.endswith(".sh") else 0o644
            self.assertEqual(want, mode, p)

    def test_tool_action_locks_and_checksums(self):
        self.assertEqual("python 3.12.13\nterraform 1.15.5\ntflint 0.64.0\n", (REPO / ".tool-versions").read_text())
        self.assertEqual(
            "702b2136af6728c8ff037f843dd2dbce2b7ad88786b7381d1d72aefa250f601c  terraform_1.15.5_linux_amd64.zip\n"
            "cca9d13e2e1d7a2c627af60ff899a3c9b74212899416aeb96ec764d2ef954537  tflint_linux_amd64.zip\n",
            (REPO / "tools/checksums.sha256").read_text(),
        )
        workflow = (REPO / ".github/workflows/infrastructure.yml").read_text()
        self.assertIn("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", workflow)
        self.assertIn("actions/setup-python@a309ff8b426b58ec0e2a45f0f869d46889d02405", workflow)
        self.assertNotRegex(workflow, r"uses: [^\n]+@(main|master|v\d+)\s*$")
        installer=(REPO / "scripts/install-tools.sh").read_text()
        self.assertIn("d42b544fbd42bfab4f0ddfe1bd8ec985fbd59fb4fb7ff339d5f134c73e177279",installer)
        self.assertIn("ebfaf169df4a7232dcf38063c5c302f7fd171fec5075fcbaec2a1ed8c5244592",installer)
        from scripts.infra_guard.cli import validate_native_transcript, validate_provider_schema
        schema={"provider_schemas":{
          "registry.terraform.io/linode/linode":{"resource_schemas":{x:{} for x in ("linode_vpc","linode_vpc_subnet","linode_firewall","linode_placement_group","linode_instance","linode_volume","linode_nodebalancer","linode_nodebalancer_config","linode_nodebalancer_node")},"data_source_schemas":{"linode_region":{}}},
          "registry.terraform.io/cloudflare/cloudflare":{"resource_schemas":{"cloudflare_dns_record":{}},"data_source_schemas":{"cloudflare_ip_ranges":{}}}}}
        validate_provider_schema(schema)
        events=[]
        counts={"validation.tftest.hcl":42,"firewalls.tftest.hcl":8,"server_pool.tftest.hcl":3,"client_pool.tftest.hcl":5,"edge.tftest.hcl":4,"outputs.tftest.hcl":4}
        for suite,count in counts.items():
            events.extend({"type":"test_run","test_run":{"path":f"tests/{suite}","run":f"r{i}","status":"pass"}} for i in range(count))
        self.assertEqual(counts,validate_native_transcript(b"".join(json.dumps(x).encode()+b"\n" for x in events)))
        events[-1]["test_run"]["status"]="skip"
        with self.assertRaises(Exception): validate_native_transcript(b"".join(json.dumps(x).encode()+b"\n" for x in events))

    def test_bundled_tflint_only(self):
        self.assertEqual(
            'tflint {\n  required_version = "= 0.64.0"\n}\n\nconfig {\n  call_module_type    = "local"\n  force               = false\n  disabled_by_default = false\n}\n\nplugin "terraform" {\n  enabled = true\n  preset  = "recommended"\n}\n',
            (REPO / ".tflint.hcl").read_text(),
        )

    def test_exact_provider_resource_data_allowlists(self):
        from scripts.infra_guard.common import TRACKED_TERRAFORM_SOURCES, audit_effective_sources
        from scripts.infra_guard.hcl_policy import ALLOWED_DATA, ALLOWED_PROVIDERS, ALLOWED_RESOURCES, audit_repository
        self.assertEqual({"linode/linode", "cloudflare/cloudflare"}, ALLOWED_PROVIDERS)
        self.assertEqual({"linode_region", "cloudflare_ip_ranges"}, ALLOWED_DATA)
        self.assertEqual(10, len(ALLOWED_RESOURCES))
        self.assertEqual([], audit_repository(REPO))
        self.assertEqual(TRACKED_TERRAFORM_SOURCES,audit_effective_sources(REPO))

    def test_forbidden_hcl_construct_mutations_fail(self):
        from scripts.infra_guard.hcl_policy import audit_hcl_text
        for text in ('resource "null_resource" "x" {}', 'provisioner "local-exec" {}', 'module "x" { source = "git::https://invalid" }', 'module "x" { source = "../../outside" }'):
            self.assertTrue(audit_hcl_text(text), text)
        self.assertEqual([], audit_hcl_text('# null_resource\nx = "local-exec"\n'))

    def test_exact_output_policy_and_secret_key_mutations(self):
        from scripts.infra_guard.hcl_policy import validate_output_value
        good = {"present": False, "value": None}
        validate_output_value("nodebalancer", good)
        with self.assertRaises(Exception):
            validate_output_value("cluster", {"private_key": "x"})
        with self.assertRaises(Exception):
            validate_output_value("nodebalancer", {"present": False, "value": {}})

    def test_shipped_dns_is_empty(self):
        tfvars = json.loads((REPO / "infrastructure/environments/example/terraform.tfvars.json.example").read_text())
        publication = json.loads((REPO / "infrastructure/environments/example/dns-publication.json.example").read_text())
        self.assertEqual({}, tfvars["dns_records"])
        self.assertEqual({"schema_version": 1, "account_id": "0" * 32, "records": {}}, publication)
        self.assertNotIn("dns_records", publication)

    def test_make_workflow_and_docs_are_fail_closed(self):
        make = (REPO / "Makefile").read_text()
        for target in ("infrastructure-static", "infrastructure-ci", "infrastructure-plan", "infrastructure-apply", "infrastructure-verify-publication"):
            self.assertRegex(make, rf"(?m)^{target}:")
        self.assertNotIn("terraform apply", make)
        apply=(REPO / "scripts/apply-reviewed.sh").read_text()
        self.assertNotRegex(apply,r'(?m)^exec .*terraform.* apply')
        self.assertIn("post-apply",apply)
        self.assertRegex(apply,r'/usr/bin/env -i[\s\S]+terraform[^\n]+ apply')
        ci=(REPO / "scripts/ci-gate.sh").read_text()
        self.assertIn("validate_provider_schema",ci); self.assertIn("validate_native_transcript",ci)
        self.assertLess(ci.index("reject_process_injection"),ci.index("rev-parse"))
        cli=(REPO / "scripts/infra_guard/cli.py").read_text()
        self.assertNotIn("def _operational",cli)
        for command in ("pre-plan","post-plan","pre-apply","post-apply","renew-publication-receipt","checkpoint-publication-receipt","finalize-receipt-chain","verify-publication"):
            self.assertIn(command,cli)
        harness=cli[cli.index("def _harness"):cli.index("def _internal_harness")]
        self.assertIn("/usr/bin/sudo",harness); self.assertIn("/usr/bin/unshare",harness)
        self.assertNotIn("return 78",harness)
        internal=cli[cli.index("def _internal_harness"):cli.index("def _required")]
        self.assertNotIn('raise GateError("eight live provider plan shapes required")',internal)
        self.assertIn("run_reviewed_shape_harness_netns",internal)
        plan_guard=(REPO / "scripts/infra_guard/plan.py").read_text()
        for symbol in ("acquire_provider_mirror","LoopbackProviderLedger",
                       "synthesize_provider_state","run_reviewed_shape_harness_netns"):
            self.assertIn(f"def {symbol}" if symbol != "LoopbackProviderLedger" else f"class {symbol}",plan_guard)
        plan_script=(REPO / "scripts/plan-reviewed.sh").read_text()
        self.assertLess(plan_script.index("reject_process_injection"),plan_script.index("/usr/bin/git"))
        self.assertNotIn("export TF_IN_AUTOMATION",ci)
        readme = (REPO / "README.md").read_text()
        self.assertIn("reviewed saved plan", readme)
        self.assertNotIn("server_count = 1", readme)


if __name__ == "__main__":
    unittest.main()

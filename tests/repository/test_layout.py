import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def strip_hcl_comments(source: str) -> str:
    """Remove HCL line/block comments without treating markers in strings as comments."""
    result = []
    index = 0
    in_string = False
    escaped = False

    while index < len(source):
        character = source[index]
        following = source[index + 1] if index + 1 < len(source) else ""

        if in_string:
            result.append(character)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            index += 1
            continue

        if character == '"':
            in_string = True
            result.append(character)
            index += 1
            continue

        if character == "#" or (character == "/" and following == "/"):
            newline = source.find("\n", index)
            if newline == -1:
                break
            result.append("\n")
            index = newline + 1
            continue

        if character == "/" and following == "*":
            comment_end = source.find("*/", index + 2)
            if comment_end == -1:
                break
            result.extend("\n" for char in source[index : comment_end + 2] if char == "\n")
            index = comment_end + 2
            continue

        result.append(character)
        index += 1

    return "".join(result)


class RepositoryLayoutTest(unittest.TestCase):
    def test_legacy_all_in_one_terraform_is_absent(self):
        forbidden_paths = (
            "linode.tf",
            "services.tf",
            "variables.tf",
            ".terraform.lock.hcl",
            "modules/linode_nomad_cluster",
            "modules/linode-nomad-csi",
            "modules/traefik-nomad",
            "tls-proxy",
        )

        for relative_path in forbidden_paths:
            with self.subTest(path=relative_path):
                self.assertFalse((ROOT / relative_path).exists())

    def test_terraform_and_provider_versions_are_pinned(self):
        versions = (ROOT / "infrastructure" / "versions.tf").read_text()

        self.assertIn('required_version = ">= 1.15.5, < 1.16.0"', versions)
        self.assertRegex(
            versions,
            r'(?s)linode\s*=\s*\{.*?source\s*=\s*"linode/linode".*?version\s*=\s*"= 4\.2\.0"',
        )
        self.assertRegex(
            versions,
            r'(?s)cloudflare\s*=\s*\{.*?source\s*=\s*"cloudflare/cloudflare".*?version\s*=\s*"= 5\.22\.0"',
        )
        self.assertEqual(
            {"linode/linode", "cloudflare/cloudflare"},
            set(re.findall(r'(?m)^\s*source\s*=\s*"([^"]+)"\s*$', versions)),
        )

        for forbidden_provider in ("nomad", "consul", "vault", "tls", "random"):
            with self.subTest(provider=forbidden_provider):
                self.assertNotRegex(
                    versions,
                    rf'(?m)^\s*{forbidden_provider}\s*=\s*\{{',
                )

    def test_backend_is_partial_and_uses_active_lockfile_assignment(self):
        backend = (ROOT / "infrastructure" / "backend.tf").read_text()
        active_backend = strip_hcl_comments(backend)

        self.assertRegex(
            active_backend,
            r"(?m)^\s*use_lockfile\s*=\s*true\s*$",
        )
        for forbidden_setting in (
            "bucket",
            "key",
            "region",
            "endpoint",
            "endpoints",
            "access_key",
            "secret_key",
            "token",
            "profile",
            "shared_credentials_files",
        ):
            with self.subTest(setting=forbidden_setting):
                self.assertNotRegex(
                    active_backend,
                    rf"(?m)^\s*{forbidden_setting}\s*=",
                )


if __name__ == "__main__":
    unittest.main()

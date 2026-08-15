import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]

EXPECTED_BACKEND_HCL = """
terraform {
  backend "s3" {
    use_lockfile                 = true
    use_path_style               = true
    skip_credentials_validation = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_s3_checksum            = true
  }
}
"""

EXPECTED_VERSIONS_HCL = """
terraform {
  required_version = ">= 1.15.5, < 1.16.0"

  required_providers {
    linode = {
      source  = "linode/linode"
      version = "= 4.2.0"
    }
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "= 5.22.0"
    }
  }
}
"""

EXPECTED_LOCKED_PROVIDERS = [
    ("registry.terraform.io/cloudflare/cloudflare", "5.22.0"),
    ("registry.terraform.io/linode/linode", "4.2.0"),
]


def _heredoc_end(source: str, start: int):
    header_end = source.find("\n", start)
    if header_end == -1:
        return None

    header = source[start:header_end]
    match = re.fullmatch(r"<<(-?)([A-Za-z_][A-Za-z0-9_]*)\s*", header)
    if not match:
        return None

    allow_indent = bool(match.group(1))
    delimiter = match.group(2)
    line_start = header_end + 1
    while line_start <= len(source):
        line_end = source.find("\n", line_start)
        if line_end == -1:
            line_end = len(source)
        line = source[line_start:line_end]
        terminates = line.strip() == delimiter if allow_indent else line == delimiter
        if terminates:
            return line_end + (line_end < len(source))
        if line_end == len(source):
            return len(source)
        line_start = line_end + 1

    return len(source)


def active_hcl_tokens(source: str):
    """Tokenize active HCL while keeping strings/heredocs opaque."""
    tokens = []
    index = 0

    while index < len(source):
        character = source[index]
        following = source[index + 1] if index + 1 < len(source) else ""

        if character.isspace():
            index += 1
            continue

        if character == "#" or (character == "/" and following == "/"):
            newline = source.find("\n", index)
            index = len(source) if newline == -1 else newline + 1
            continue

        if character == "/" and following == "*":
            comment_end = source.find("*/", index + 2)
            index = len(source) if comment_end == -1 else comment_end + 2
            continue

        if character == '"':
            token_start = index
            index += 1
            escaped = False
            while index < len(source):
                current = source[index]
                index += 1
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    break
            tokens.append(source[token_start:index])
            continue

        if character == "<" and following == "<":
            heredoc_end = _heredoc_end(source, index)
            if heredoc_end is not None:
                tokens.append("<HEREDOC>")
                index = heredoc_end
                continue

        identifier = re.match(r"[A-Za-z_][A-Za-z0-9_-]*", source[index:])
        if identifier:
            tokens.append(identifier.group(0))
            index += len(identifier.group(0))
            continue

        number = re.match(r"[0-9]+(?:\.[0-9]+)*", source[index:])
        if number:
            tokens.append(number.group(0))
            index += len(number.group(0))
            continue

        tokens.append(character)
        index += 1

    return tokens


def backend_contract_is_valid(source: str) -> bool:
    """Require the exact active terraform/backend/s3 block and attribute contract."""
    return active_hcl_tokens(source) == active_hcl_tokens(EXPECTED_BACKEND_HCL)


def versions_contract_is_valid(source: str) -> bool:
    """Require the exact active Terraform and provider-version contract."""
    return active_hcl_tokens(source) == active_hcl_tokens(EXPECTED_VERSIONS_HCL)


def locked_provider_versions(source: str):
    tokens = active_hcl_tokens(source)
    providers = []
    index = 0

    while index < len(tokens):
        if (
            tokens[index] != "provider"
            or index + 2 >= len(tokens)
            or not tokens[index + 1].startswith('"')
            or tokens[index + 2] != "{"
        ):
            return None

        address = tokens[index + 1][1:-1]
        block_start = index + 3
        block_end = block_start
        depth = 1
        while block_end < len(tokens) and depth:
            if tokens[block_end] == "{":
                depth += 1
            elif tokens[block_end] == "}":
                depth -= 1
            block_end += 1
        if depth:
            return None

        body = tokens[block_start : block_end - 1]
        versions = []
        nested_depth = 0
        for position, token in enumerate(body):
            if token == "{":
                nested_depth += 1
                continue
            if token == "}":
                nested_depth -= 1
                continue
            if (
                nested_depth == 0
                and token == "version"
                and position + 2 < len(body)
                and body[position + 1] == "="
                and body[position + 2].startswith('"')
            ):
                versions.append(body[position + 2][1:-1])
        if len(versions) != 1:
            return None
        providers.append((address, versions[0]))
        index = block_end

    return providers


def lockfile_contract_is_valid(source: str) -> bool:
    """Require exactly the two expected provider addresses and selected versions."""
    providers = locked_provider_versions(source)
    return providers is not None and sorted(providers) == EXPECTED_LOCKED_PROVIDERS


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
        lockfile = (ROOT / "infrastructure" / ".terraform.lock.hcl").read_text()

        self.assertTrue(versions_contract_is_valid(versions))
        self.assertTrue(lockfile_contract_is_valid(lockfile))

    def test_backend_is_partial_and_uses_active_lockfile_assignment(self):
        backend = (ROOT / "infrastructure" / "backend.tf").read_text()

        self.assertTrue(backend_contract_is_valid(backend))


class TerraformContractRegressionTest(unittest.TestCase):
    def test_backend_rejects_lockfile_setting_in_locals(self):
        source = """
terraform {
  backend "s3" {
    use_path_style               = true
    skip_credentials_validation = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_s3_checksum            = true
  }
}
locals {
  use_lockfile = true
}
"""

        self.assertFalse(backend_contract_is_valid(source))

    def test_backend_rejects_lockfile_setting_in_heredoc(self):
        source = """
terraform {
  backend "s3" {
    note = <<EOT
use_lockfile = true
EOT
    use_path_style               = true
    skip_credentials_validation = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_s3_checksum            = true
  }
}
"""

        self.assertFalse(backend_contract_is_valid(source))

    def test_backend_rejects_any_extra_backend_attribute(self):
        backend = (ROOT / "infrastructure" / "backend.tf").read_text()
        extra_attributes = {
            "sts_endpoint": '"https://example.invalid"',
            "shared_config_files": '["/tmp/config"]',
            "web_identity_token_file": '"/tmp/token"',
            "unexpected_setting": "true",
        }

        for name, value in extra_attributes.items():
            with self.subTest(attribute=name):
                source = backend.replace(
                    "    use_path_style",
                    f"    {name} = {value}\n    use_path_style",
                )
                self.assertFalse(backend_contract_is_valid(source))

    def test_versions_rejects_fully_commented_contract(self):
        source = """
/*
terraform {
  required_version = ">= 1.15.5, < 1.16.0"
  required_providers {
    linode = {
      source  = "linode/linode"
      version = "= 4.2.0"
    }
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "= 5.22.0"
    }
  }
}
*/
"""

        self.assertFalse(versions_contract_is_valid(source))

    def test_versions_rejects_provider_pins_split_across_blocks(self):
        source = """
terraform {
  required_version = ">= 1.15.5, < 1.16.0"
  required_providers {
    linode = {
      source = "linode/linode"
    }
    cloudflare = {
      version = "= 4.2.0"
      source  = "cloudflare/cloudflare"
    }
    helper = {
      version = "= 5.22.0"
    }
  }
}
"""

        self.assertFalse(versions_contract_is_valid(source))

    def test_lockfile_rejects_extra_provider(self):
        source = (ROOT / "infrastructure" / ".terraform.lock.hcl").read_text()
        source += """
provider "registry.terraform.io/hashicorp/random" {
  version = "3.7.2"
}
"""

        self.assertFalse(lockfile_contract_is_valid(source))


if __name__ == "__main__":
    unittest.main()

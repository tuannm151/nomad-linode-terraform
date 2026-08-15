import re
import unittest

from tests.repository.test_layout import ROOT, active_hcl_tokens


IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")

EXPECTED_ROOT_OUTPUT_HEADERS = [
    ("output", (name,))
    for name in (
        "cluster",
        "nodes",
        "nodebalancer",
        "dns_records",
        "firewall_ids",
        "placement_group_ids",
        "ansible_inventory",
    )
]


def _block_open_at(tokens, index):
    if index >= len(tokens) or not IDENTIFIER.fullmatch(tokens[index]):
        return None

    cursor = index + 1
    while cursor < len(tokens) and tokens[cursor].startswith('"'):
        cursor += 1
    return cursor if cursor < len(tokens) and tokens[cursor] == "{" else None


def _matching_brace(tokens, opening):
    depth = 1
    for index in range(opening + 1, len(tokens)):
        if tokens[index] == "{":
            depth += 1
        elif tokens[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    raise ValueError("unclosed block")


def _assignment_at(tokens, index):
    return (
        index < len(tokens)
        and IDENTIFIER.fullmatch(tokens[index])
        and index + 1 < len(tokens)
        and tokens[index + 1] == "="
        and (index + 2 >= len(tokens) or tokens[index + 2] not in ("=", ">"))
    )


def _block_entries(tokens):
    """Return active top-level block headers and bodies."""
    entries = []
    depth = 0
    index = 0

    while index < len(tokens):
        token = tokens[index]
        if depth == 0 and IDENTIFIER.fullmatch(token):
            header_end = index + 1
            labels = []
            while header_end < len(tokens) and tokens[header_end].startswith('"'):
                labels.append(tokens[header_end][1:-1])
                header_end += 1

            if header_end < len(tokens) and tokens[header_end] == "{":
                closing = _matching_brace(tokens, header_end)

                entries.append(
                    (token, tuple(labels), tokens[header_end + 1 : closing])
                )
                index = closing + 1
                continue

        if token == "{":
            depth += 1
        elif token == "}":
            depth -= 1
        index += 1

    return entries


def blocks(tokens, kind, labels=()):
    """Return bodies of active top-level blocks matching kind and optional labels."""
    labels = tuple(labels)
    return [
        body
        for block_kind, block_labels, body in _block_entries(tokens)
        if block_kind == kind and (not labels or block_labels == labels)
    ]


def assignments(block_body):
    """Return active depth-zero assignments from a block body."""
    found = []
    index = 0

    while index < len(block_body):
        opening = _block_open_at(block_body, index)
        if opening is not None:
            index = _matching_brace(block_body, opening) + 1
            continue

        if not _assignment_at(block_body, index):
            index += 1
            continue

        name = block_body[index]
        expression_start = index + 2
        expression_end = expression_start
        depth = 0

        while expression_end < len(block_body):
            token = block_body[expression_end]
            if (
                depth == 0
                and expression_end > expression_start
                and (
                    _assignment_at(block_body, expression_end)
                    or _block_open_at(block_body, expression_end) is not None
                )
            ):
                break

            if token in ("{", "[", "("):
                depth += 1
            elif token in ("}", "]", ")"):
                depth -= 1
            expression_end += 1

        found.append((name, block_body[expression_start:expression_end]))
        index = expression_end

    return found


def contains_sequence(tokens, expected):
    """Return whether expected appears contiguously in tokens."""
    expected = list(expected)
    if not expected:
        return True
    return any(
        tokens[index : index + len(expected)] == expected
        for index in range(len(tokens) - len(expected) + 1)
    )


def _assignment_values(body, name):
    return [expression for key, expression in assignments(body) if key == name]


def _label_contract_violations(tokens):
    violations = []
    for block_kind, labels, body in _block_entries(tokens):
        if block_kind != "resource":
            continue
        label_assignments = _assignment_values(body, "label")
        if len(label_assignments) != 1:
            violations.append((labels, "resource must have exactly one label"))
            continue
        expression = label_assignments[0]
        if len(expression) != 1 or not expression[0].startswith('"'):
            violations.append((labels, "label is not one quoted string"))
            continue
        label = expression[0]
        if "${var.cluster_name}" in label:
            violations.append((labels, "cluster_name controls a Linode label"))
        if "${var.deployment_name}" not in label:
            violations.append((labels, "deployment_name is absent from a label"))
    return violations


class TopologyContractTest(unittest.TestCase):
    maxDiff = None

    def tokens(self, relative_path):
        path = ROOT / relative_path
        self.assertTrue(path.is_file(), f"missing required Task 2 file: {relative_path}")
        return active_hcl_tokens(path.read_text())

    def single_block(self, tokens, kind, labels=()):
        matching = blocks(tokens, kind, labels)
        self.assertEqual(len(matching), 1, f"expected one {kind} {tuple(labels)} block")
        return matching[0]

    def assignment(self, body, name):
        matching = _assignment_values(body, name)
        self.assertEqual(len(matching), 1, f"expected one {name} assignment")
        return matching[0]

    def assert_object(self, expression):
        self.assertGreaterEqual(len(expression), 2)
        self.assertEqual(expression[0], "{")
        self.assertEqual(expression[-1], "}")
        return expression[1:-1]

    def test_fabric_provider_contract_is_independently_pinned(self):
        tokens = self.tokens("infrastructure/modules/fabric/versions.tf")
        terraform = self.single_block(tokens, "terraform")

        self.assertEqual(
            self.assignment(terraform, "required_version"),
            ['">= 1.15.5, < 1.16.0"'],
        )
        required_providers = self.single_block(terraform, "required_providers")
        provider_assignments = assignments(required_providers)
        self.assertEqual([name for name, _ in provider_assignments], ["linode"])

        linode = self.assert_object(provider_assignments[0][1])
        self.assertEqual(
            assignments(linode),
            [
                ("source", ['"linode/linode"']),
                ("version", ['"= 4.2.0"']),
            ],
        )
        self.assertEqual(len(_block_entries(tokens)), 1)

    def test_root_has_only_the_selected_region_five_modules_and_exact_outputs(self):
        infrastructure = ROOT / "infrastructure"
        root_tf_files = sorted(infrastructure.glob("*.tf"))
        self.assertTrue(root_tf_files)
        for path in root_tf_files:
            with self.subTest(path=path.name):
                tokens = active_hcl_tokens(path.read_text())
                self.assertEqual(blocks(tokens, "resource"), [])
                output_headers = [
                    (kind, labels)
                    for kind, labels, _ in _block_entries(tokens)
                    if kind == "output"
                ]
                self.assertEqual(
                    output_headers,
                    EXPECTED_ROOT_OUTPUT_HEADERS if path.name == "outputs.tf" else [],
                )
                self.assertEqual(blocks(tokens, "check"), [])

        main = self.tokens("infrastructure/main.tf")
        entries = _block_entries(main)
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in entries],
            [
                ("data", ("linode_region", "selected")),
                ("module", ("fabric",)),
                ("module", ("firewalls",)),
                ("module", ("server_pool",)),
                ("module", ("client_pools",)),
                ("module", ("edge",)),
            ],
        )
        fabric = self.single_block(main, "module", ("fabric",))
        self.assertEqual(
            assignments(fabric),
            [
                ("source", ['"./modules/fabric"']),
                ("cluster_name", ["var", ".", "cluster_name"]),
                ("deployment_name", ["var", ".", "deployment_name"]),
                ("identity_tags", ["local", ".", "identity_tags"]),
                ("region", ["var", ".", "region"]),
                ("vpc_cidr", ["var", ".", "vpc_cidr"]),
                ("server_subnet_cidr", ["var", ".", "server_subnet_cidr"]),
                ("client_subnet_cidr", ["var", ".", "client_subnet_cidr"]),
            ],
        )

    def test_every_fabric_resource_label_uses_deployment_identity(self):
        tokens = self.tokens("infrastructure/modules/fabric/main.tf")
        resources = blocks(tokens, "resource")
        self.assertEqual(len(resources), 3)
        self.assertEqual(_label_contract_violations(tokens), [])

    def test_topology_is_subnet_relative_and_range_guarded(self):
        tokens = self.tokens("infrastructure/locals.tf")
        local_values = self.single_block(tokens, "locals")

        expected_node_expressions = {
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
        }
        for assignment_name, expected_expression in expected_node_expressions.items():
            self.assertEqual(
                self.assignment(local_values, assignment_name),
                expected_expression,
                f"{assignment_name} must be the exact node-producing comprehension",
            )

        active_ipv4_literals = [
            token for token in tokens if token.startswith('"') and re.search(r"10\.", token)
        ]
        self.assertEqual(active_ipv4_literals, [])

    def test_fabric_resources_use_only_explicit_subnet_ipv4(self):
        tokens = self.tokens("infrastructure/modules/fabric/main.tf")
        entries = [entry for entry in _block_entries(tokens) if entry[0] == "resource"]
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in entries],
            [
                ("resource", ("linode_vpc", "main")),
                ("resource", ("linode_vpc_subnet", "server")),
                ("resource", ("linode_vpc_subnet", "client")),
            ],
        )

        vpc = self.single_block(tokens, "resource", ("linode_vpc", "main"))
        server = self.single_block(
            tokens, "resource", ("linode_vpc_subnet", "server")
        )
        client = self.single_block(
            tokens, "resource", ("linode_vpc_subnet", "client")
        )
        self.assertEqual(_assignment_values(vpc, "ipv4"), [])
        self.assertEqual(len(_assignment_values(server, "ipv4")), 1)
        self.assertEqual(len(_assignment_values(client, "ipv4")), 1)
        for body in (vpc, server, client):
            self.assertEqual(_assignment_values(body, "tags"), [])

    def test_root_variable_validation_uses_only_safe_active_expressions(self):
        tokens = self.tokens("infrastructure/variables.tf")
        variable_entries = _block_entries(tokens)
        expected_names = (
            "cluster_name",
            "deployment_name",
            "region",
            "authorized_keys",
            "management_ipv4_cidrs",
            "vault_ipv4_cidrs",
            "vpc_cidr",
            "server_subnet_cidr",
            "client_subnet_cidr",
            "nodebalancer_vpc_ipv4_cidr",
            "server_pool",
            "client_pools",
            "nodebalancer_backend_mode",
            "dns_records",
            "recovery_only",
            "linode_api_version",
        )
        self.assertCountEqual(
            [(kind, labels) for kind, labels, _ in variable_entries],
            [("variable", (name,)) for name in expected_names],
            "root variable blocks must be unique and exact",
        )
        expected_types = {
            "cluster_name": ["string"],
            "deployment_name": ["string"],
            "region": ["string"],
            "authorized_keys": ["list", "(", "string", ")"],
            "management_ipv4_cidrs": ["list", "(", "string", ")"],
            "vault_ipv4_cidrs": ["list", "(", "string", ")"],
            "vpc_cidr": ["string"],
            "server_subnet_cidr": ["string"],
            "client_subnet_cidr": ["string"],
            "nodebalancer_vpc_ipv4_cidr": ["string"],
            "server_pool": [
                "object",
                "(",
                "{",
                "count",
                "=",
                "number",
                "type",
                "=",
                "string",
                "image",
                "=",
                "string",
                "host_offset",
                "=",
                "number",
                "data_volume_gib",
                "=",
                "number",
                "}",
                ")",
            ],
            "client_pools": [
                "map",
                "(",
                "object",
                "(",
                "{",
                "count",
                "=",
                "number",
                "type",
                "=",
                "string",
                "image",
                "=",
                "string",
                "host_offset",
                "=",
                "number",
                "}",
                ")",
                ")",
            ],
            "nodebalancer_backend_mode": ["string"],
            "dns_records": [
                "map",
                "(",
                "object",
                "(",
                "{",
                "zone_id",
                "=",
                "string",
                "name",
                "=",
                "string",
                "}",
                ")",
                ")",
            ],
            "recovery_only": ["bool"],
            "linode_api_version": ["string"],
        }
        expected_defaults = {
            "dns_records": ["{", "}"],
            "recovery_only": ["false"],
        }
        expected_validation_counts = {
            "cluster_name": 1,
            "deployment_name": 2,
            "region": 1,
            "authorized_keys": 1,
            "management_ipv4_cidrs": 1,
            "vault_ipv4_cidrs": 1,
            "vpc_cidr": 2,
            "server_subnet_cidr": 2,
            "client_subnet_cidr": 3,
            "nodebalancer_vpc_ipv4_cidr": 1,
            "server_pool": 2,
            "client_pools": 5,
            "nodebalancer_backend_mode": 1,
            "dns_records": 1,
            "recovery_only": 1,
            "linode_api_version": 2,
        }

        allowed_calls = {
            "alltrue",
            "can",
            "cidrhost",
            "concat",
            "contains",
            "distinct",
            "flatten",
            "floor",
            "keys",
            "length",
            "pow",
            "range",
            "regex",
            "sort",
            "split",
            "strcontains",
            "sum",
            "tonumber",
            "toset",
            "trimspace",
            "try",
        }

        for _, labels, body in variable_entries:
            variable_name = labels[0]
            expected_assignments = [("type", expected_types[variable_name])]
            if variable_name in expected_defaults:
                expected_assignments.append(
                    ("default", expected_defaults[variable_name])
                )
            expected_assignments.append(
                (
                    "nullable",
                    [
                        "true"
                        if variable_name == "nodebalancer_vpc_ipv4_cidr"
                        else "false"
                    ],
                )
            )
            self.assertCountEqual(
                assignments(body),
                expected_assignments,
                f"wrong structural assignments for {variable_name}",
            )
            self.assertCountEqual(
                [(kind, nested_labels) for kind, nested_labels, _ in _block_entries(body)],
                [("validation", ())] * expected_validation_counts[variable_name],
                f"wrong nested blocks for {variable_name}",
            )

            for validation in blocks(body, "validation"):
                condition = self.assignment(validation, "condition")
                self.assertFalse(contains_sequence(condition, ("local", ".")))
                calls = {
                    token
                    for position, token in enumerate(condition[:-1])
                    if IDENTIFIER.fullmatch(token) and condition[position + 1] == "("
                }
                self.assertEqual(
                    calls - allowed_calls,
                    set(),
                    f"unsupported validation calls for {variable_name}",
                )

        client_pools = self.single_block(tokens, "variable", ("client_pools",))
        self.assertFalse(contains_sequence(client_pools, ("var", ".", "server_pool")))
        self.assertTrue(
            contains_sequence(
                client_pools, ("pool", ".", "count", "<", "=", "5")
            )
        )
        recovery_only = self.single_block(tokens, "variable", ("recovery_only",))
        self.assertFalse(
            contains_sequence(recovery_only, ("var", ".", "client_pools"))
        )
        for variable_name, required_trimspace_calls in (
            ("authorized_keys", 1),
            ("dns_records", 2),
        ):
            body = self.single_block(tokens, "variable", (variable_name,))
            validation = self.single_block(body, "validation")
            condition = self.assignment(validation, "condition")
            trimspace_calls = sum(
                condition[index : index + 2] == ["trimspace", "("]
                for index in range(len(condition) - 1)
            )
            self.assertGreaterEqual(
                trimspace_calls,
                required_trimspace_calls,
                f"{variable_name} must reject whitespace-only values",
            )

    def test_fabric_outputs_carry_both_identities(self):
        tokens = self.tokens("infrastructure/modules/fabric/outputs.tf")
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(tokens)],
            [
                ("output", ("vpc",)),
                ("output", ("subnets",)),
                ("output", ("identity_tags",)),
            ],
        )

        vpc_output = self.single_block(tokens, "output", ("vpc",))
        vpc_object = self.assert_object(self.assignment(vpc_output, "value"))
        self.assertEqual(
            len(_assignment_values(vpc_object, "cluster_name")), 1
        )
        self.assertEqual(
            len(_assignment_values(vpc_object, "deployment_name")), 1
        )

        subnets_output = self.single_block(tokens, "output", ("subnets",))
        subnets_object = self.assert_object(self.assignment(subnets_output, "value"))
        for subnet_name in ("server", "client"):
            subnet = self.assert_object(self.assignment(subnets_object, subnet_name))
            self.assertEqual(len(_assignment_values(subnet, "cluster_name")), 1)
            self.assertEqual(len(_assignment_values(subnet, "deployment_name")), 1)


class ActiveTokenRegressionTest(unittest.TestCase):
    def assert_token_contract_rejects(self, method_name, tokens, message):
        contract = TopologyContractTest(method_name)
        contract.tokens = lambda _relative_path: tokens

        with self.assertRaisesRegex(AssertionError, message):
            getattr(contract, method_name)()

    def assert_contract_rejects(self, method_name, source, message):
        self.assert_token_contract_rejects(
            method_name,
            active_hcl_tokens(source),
            message,
        )

    def topology_decoy_tokens(self, assignment_name, nested):
        source_tokens = active_hcl_tokens(
            (ROOT / "infrastructure/locals.tf").read_text()
        )
        local_blocks = blocks(source_tokens, "locals")
        self.assertEqual(len(local_blocks), 1)
        expressions = {
            name: _assignment_values(local_blocks[0], name)
            for name in ("server_nodes", "client_nodes")
        }
        self.assertEqual(
            {name: len(values) for name, values in expressions.items()},
            {"server_nodes": 1, "client_nodes": 1},
        )
        expressions = {name: values[0] for name, values in expressions.items()}

        decoy_expression = expressions[assignment_name]
        replacement = (
            ["{", "decoy", "=", *decoy_expression, "}"]
            if nested
            else ["{", "}"]
        )
        expressions[assignment_name] = replacement
        outside_decoy = (
            [] if nested else ["decoy", "=", *decoy_expression]
        )
        return [
            "locals",
            "{",
            "server_nodes",
            "=",
            *expressions["server_nodes"],
            "client_nodes",
            "=",
            *expressions["client_nodes"],
            *outside_decoy,
            "}",
        ]

    def test_topology_contract_rejects_decoys_outside_node_maps(self):
        for assignment_name in ("server_nodes", "client_nodes"):
            with self.subTest(assignment=assignment_name):
                self.assert_token_contract_rejects(
                    "test_topology_is_subnet_relative_and_range_guarded",
                    self.topology_decoy_tokens(assignment_name, nested=False),
                    f"{assignment_name} must be the exact node-producing comprehension",
                )

    def test_topology_contract_rejects_decoys_nested_in_node_maps(self):
        for assignment_name in ("server_nodes", "client_nodes"):
            with self.subTest(assignment=assignment_name):
                self.assert_token_contract_rejects(
                    "test_topology_is_subnet_relative_and_range_guarded",
                    self.topology_decoy_tokens(assignment_name, nested=True),
                    f"{assignment_name} must be the exact node-producing comprehension",
                )

    def test_variable_contract_rejects_duplicate_variable_blocks(self):
        source = (ROOT / "infrastructure/variables.tf").read_text()
        duplicate_region = '''
variable "region" {
  type     = string
  nullable = false

  validation {
    condition     = can(regex("^[a-z0-9]+(?:-[a-z0-9]+)+$", var.region))
    error_message = "region must be a lowercase provider region slug such as us-ord."
  }
}
'''

        self.assert_contract_rejects(
            "test_root_variable_validation_uses_only_safe_active_expressions",
            source + duplicate_region,
            "root variable blocks must be unique and exact",
        )

    def test_variable_contract_rejects_duplicate_required_assignments(self):
        source_tokens = active_hcl_tokens(
            (ROOT / "infrastructure/variables.tf").read_text()
        )
        duplicate_tokens = []
        region_blocks = 0
        for kind, labels, body in _block_entries(source_tokens):
            if kind == "variable" and labels == ("region",):
                body = [*body, "type", "=", "string"]
                region_blocks += 1
            duplicate_tokens.extend(
                [kind, *(f'"{label}"' for label in labels), "{", *body, "}"]
            )
        self.assertEqual(region_blocks, 1)

        self.assert_token_contract_rejects(
            "test_root_variable_validation_uses_only_safe_active_expressions",
            duplicate_tokens,
            "wrong structural assignments for region",
        )

    def test_block_and_assignment_helpers_ignore_nested_assignments(self):
        source = """
module "fabric" {
  source = "./modules/fabric"
  settings = {
    source = "nested"
  }
  lifecycle {
    prevent_destroy = true
  }
  enabled = true
}
"""
        tokens = active_hcl_tokens(source)
        module = blocks(tokens, "module", ("fabric",))[0]

        self.assertEqual(
            assignments(module),
            [
                ("source", ['"./modules/fabric"']),
                ("settings", ["{", "source", "=", '"nested"', "}"]),
                ("enabled", ["true"]),
            ],
        )

    def test_forbidden_label_text_in_comments_and_heredocs_is_opaque(self):
        source = '''
resource "linode_vpc" "main" {
  # label = "${var.cluster_name}-vpc"
  description = <<EOT
label = "${var.cluster_name}-vpc"
EOT
  label = "${var.deployment_name}-vpc"
}
'''

        self.assertEqual(_label_contract_violations(active_hcl_tokens(source)), [])

    def test_active_cluster_label_is_rejected(self):
        source = '''
resource "linode_vpc" "main" {
  label = "${var.cluster_name}-vpc"
}
'''

        self.assertNotEqual(_label_contract_violations(active_hcl_tokens(source)), [])

    def test_missing_active_resource_label_is_rejected(self):
        source = '''
resource "linode_vpc" "main" {
  region = var.region
}
'''

        self.assertNotEqual(_label_contract_violations(active_hcl_tokens(source)), [])

    def test_comment_and_heredoc_do_not_create_forbidden_validation_tokens(self):
        source = '''
variable "client_pools" {
  type     = map(string)
  nullable = false

  # condition = cidrcontains(local.envelope, var.server_pool)
  validation {
    condition = true
    error_message = <<EOT
cidrcontains(local.envelope, var.server_pool)
EOT
  }
}
'''
        tokens = active_hcl_tokens(source)
        body = blocks(tokens, "variable", ("client_pools",))[0]
        condition = _assignment_values(blocks(body, "validation")[0], "condition")[0]

        self.assertFalse(contains_sequence(condition, ("local", ".")))
        self.assertFalse(contains_sequence(body, ("var", ".", "server_pool")))
        self.assertNotIn("cidrcontains", condition)

    def test_assignment_helper_preserves_equality_right_hand_side(self):
        source = '''
variable "candidate" {
  type = string
  validation {
    condition = var.flag == cidrcontains(local.envelope, var.candidate)
    error_message = "invalid"
  }
}
'''
        tokens = active_hcl_tokens(source)
        variable = blocks(tokens, "variable", ("candidate",))[0]
        validation = blocks(variable, "validation")[0]
        condition = _assignment_values(validation, "condition")[0]

        self.assertIn("cidrcontains", condition)
        self.assertTrue(contains_sequence(condition, ("local", ".", "envelope")))

    def test_literal_ipv4_text_in_comments_and_heredocs_is_opaque(self):
        source = '''
locals {
  # forbidden = "10.0.0.1"
  note = <<EOT
10.0.0.2
EOT
  active = "not-an-address"
}
'''
        tokens = active_hcl_tokens(source)

        self.assertEqual(
            [token for token in tokens if token.startswith('"') and "10." in token],
            [],
        )


if __name__ == "__main__":
    unittest.main()

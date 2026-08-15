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


ROOT_ENTRIES = [
    ("data", ("linode_region", "selected")),
    ("module", ("fabric",)),
    ("module", ("firewalls",)),
    ("module", ("server_pool",)),
    ("module", ("client_pools",)),
    ("module", ("edge",)),
]

REGION_CONDITION = active_hcl_tokens(
    '''try(
  self.status == "ok" &&
  (
    setintersection(
      toset(self.capabilities),
      toset(["Placement Group", "Placement Groups"]),
    ) == toset(["Placement Group"]) ||
    setintersection(
      toset(self.capabilities),
      toset(["Placement Group", "Placement Groups"]),
    ) == toset(["Placement Groups"])
  ) &&
  length(self.placement_group_limits) == 1 &&
  self.placement_group_limits[0].maximum_linodes_per_pg >= 5 &&
  (
    self.placement_group_limits[0].maximum_pgs_per_customer == 0 ||
    self.placement_group_limits[0].maximum_pgs_per_customer >= 3
  ),
  false,
)'''
)

CLIENT_NODES_TYPE = active_hcl_tokens(
    '''map(object({
  count         = number
  type          = string
  image         = string
  host_offset   = number
  label         = string
  role          = string
  pool          = string
  instance_key  = string
  subnet_id     = number
  vpc_ipv4      = string
  vpc_ipv4_cidr = string
}))'''
)

CLIENT_NODES_VALIDATION = active_hcl_tokens(
    '''try(
  alltrue([
    for key, node in var.client_nodes :
    can(regex("^${var.pool_name}-[1-9][0-9]*$", key)) &&
    node.count == length(var.client_nodes) &&
    node.type == (var.pool_name == "general" ? "g6-dedicated-4" : "g6-dedicated-8") &&
    node.image == "linode/ubuntu24.04" &&
    node.label == "${var.deployment_name}-${key}" &&
    node.role == "client" && node.pool == var.pool_name && node.instance_key == key &&
    node.subnet_id != null && floor(node.subnet_id) == node.subnet_id && node.subnet_id > 0 &&
    node.vpc_ipv4 == cidrhost(node.vpc_ipv4_cidr, 0) &&
    tonumber(split("/", node.vpc_ipv4_cidr)[1]) == 32
  ]),
  false,
)'''
)

PLACEMENT_OUTPUT = active_hcl_tokens(
    '''{
  id                     = tonumber(linode_placement_group.pool.id)
  label                  = linode_placement_group.pool.label
  region                 = var.region
  placement_group_type   = "anti_affinity:local"
  placement_group_policy = "strict"
  cluster_name           = var.cluster_name
  deployment_name        = var.deployment_name
  pool                   = var.pool_name
}'''
)

CLIENT_OUTPUT = active_hcl_tokens(
    '''{
  for key, node in var.client_nodes : key => {
    id           = tonumber(linode_instance.client[key].id)
    label        = linode_instance.client[key].label
    role         = node.role
    pool         = node.pool
    instance_key = node.instance_key
    subnet_id    = node.subnet_id
    vpc_ipv4     = node.vpc_ipv4
    private_ipv4 = linode_instance.client[key].private_ip_address
  }
}'''
)

COMMON_REGION_VALUES = active_hcl_tokens(
    '''{
  status       = "ok"
  capabilities = ["Placement Group"]
  placement_group_limits = [{
    maximum_linodes_per_pg   = 5
    maximum_pgs_per_customer = 3
  }]
}'''
)

WORKER_REGION_VALUES = active_hcl_tokens(
    '''{
  status       = "ok"
  capabilities = ["Placement Groups"]
  placement_group_limits = [{
    maximum_linodes_per_pg   = 5
    maximum_pgs_per_customer = 0
  }]
}'''
)

FAIL_REGION_VALUES = active_hcl_tokens(
    '''{
  status       = "ok"
  capabilities = ["Placement Group"]
  placement_group_limits = [{
    maximum_linodes_per_pg   = 5
    maximum_pgs_per_customer = 2
  }]
}'''
)

BASELINE_NATIVE_CONDITION = active_hcl_tokens(
    '''(
  data.linode_region.selected.status == "ok" &&
  toset(data.linode_region.selected.capabilities) == toset(["Placement Group"]) &&
  data.linode_region.selected.placement_group_limits == tolist([{ maximum_linodes_per_pg = 5, maximum_pgs_per_customer = 3 }]) &&
  module.client_pools["general"].identity_tags == ["nomad-cluster:example-nomad", "nomad-deployment:example-nomad"] &&
  module.client_pools["general"].placement_group == {
    id = 4101, label = "example-nomad-general", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-nomad", pool = "general"
  } &&
  module.client_pools["worker"].placement_group == {
    id = 4102, label = "example-nomad-worker", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-nomad", pool = "worker"
  } &&
  module.client_pools["general"].client_nodes == {
    general-1 = { id = 5101, label = "example-nomad-general-1", role = "client", pool = "general", instance_key = "general-1", subnet_id = 2002, vpc_ipv4 = "10.82.120.70", private_ipv4 = "192.168.128.11" }
    general-2 = { id = 5102, label = "example-nomad-general-2", role = "client", pool = "general", instance_key = "general-2", subnet_id = 2002, vpc_ipv4 = "10.82.120.71", private_ipv4 = "192.168.128.12" }
  } &&
  module.client_pools["worker"].client_nodes == {}
)'''
)

WORKER_NATIVE_CONDITION = active_hcl_tokens(
    '''(
  data.linode_region.selected.status == "ok" &&
  toset(data.linode_region.selected.capabilities) == toset(["Placement Groups"]) &&
  data.linode_region.selected.placement_group_limits == tolist([{ maximum_linodes_per_pg = 5, maximum_pgs_per_customer = 0 }]) &&
  length(module.client_pools["general"].client_nodes) == 2 &&
  module.client_pools["worker"].placement_group == {
    id = 4102, label = "example-nomad-worker", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-nomad", pool = "worker"
  } &&
  module.client_pools["worker"].client_nodes == {
    worker-1 = { id = 5201, label = "example-nomad-worker-1", role = "client", pool = "worker", instance_key = "worker-1", subnet_id = 2002, vpc_ipv4 = "10.82.120.96", private_ipv4 = "192.168.128.21" }
  }
)'''
)

RECOVERY_NATIVE_CONDITION = active_hcl_tokens(
    '''(
  data.linode_region.selected.status == "ok" &&
  toset(data.linode_region.selected.capabilities) == toset(["Placement Group"]) &&
  data.linode_region.selected.placement_group_limits == tolist([{ maximum_linodes_per_pg = 5, maximum_pgs_per_customer = 3 }]) &&
  module.client_pools["general"].identity_tags == ["nomad-cluster:example-nomad", "nomad-deployment:example-recovery"] &&
  module.client_pools["general"].client_nodes == {} &&
  module.client_pools["worker"].client_nodes == {} &&
  module.client_pools["general"].placement_group == {
    id = 4101, label = "example-recovery-general", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-recovery", pool = "general"
  } &&
  module.client_pools["worker"].placement_group == {
    id = 4102, label = "example-recovery-worker", region = "us-ord", placement_group_type = "anti_affinity:local", placement_group_policy = "strict", cluster_name = "example-nomad", deployment_name = "example-recovery", pool = "worker"
  }
)'''
)

PRIVATE_NATIVE_CONDITION = active_hcl_tokens(
    '''(
  data.linode_region.selected.status == "ok" &&
  toset(data.linode_region.selected.capabilities) == toset(["Placement Group"]) &&
  data.linode_region.selected.placement_group_limits == tolist([{ maximum_linodes_per_pg = 5, maximum_pgs_per_customer = 3 }]) &&
  module.client_pools["general"].client_nodes["general-1"].vpc_ipv4 == "10.82.120.70" &&
  module.client_pools["general"].client_nodes["general-1"].private_ipv4 == "192.168.128.11" &&
  module.firewalls.firewall_contract.general.inbound[3].ipv4 == ["192.168.255.0/24"]
)'''
)


class ClientPoolContractTest(unittest.TestCase):
    """Active-HCL guardrails for reusable, strict Nomad client pools."""

    maxDiff = None

    def tokens(self, relative_path):
        path = ROOT / relative_path
        self.assertTrue(path.is_file(), f"missing required Task 5 file: {relative_path}")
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
        module = ROOT / "infrastructure/modules/client_pool"
        tokens = []
        for path in sorted(module.glob("*.tf")):
            tokens.extend(self.tokens(path.relative_to(ROOT).as_posix()))
        return tokens

    @staticmethod
    def recursive_headers(tokens):
        headers = []

        def visit(body):
            for kind, labels, nested in _block_entries(body):
                headers.append((kind, labels))
                visit(nested)

        visit(tokens)
        return headers

    def test_client_pool_child_has_exact_pinned_file_boundary(self):
        module = ROOT / "infrastructure/modules/client_pool"
        self.assertEqual(
            sorted(path.name for path in module.glob("*.tf")),
            ["locals.tf", "main.tf", "outputs.tf", "variables.tf", "versions.tf"],
        )
        versions = self.tokens("infrastructure/modules/client_pool/versions.tf")
        terraform = self.single_block(versions, "terraform")
        self.assertEqual(self.assignment(terraform, "required_version"), ['">= 1.15.5, < 1.16.0"'])
        providers = self.single_block(terraform, "required_providers")
        self.assertEqual(
            assignments(providers),
            [("linode", ["{", "source", "=", '"linode/linode"', "version", "=", '"= 4.2.0"', "}"])],
        )
        self.assertEqual(len(_block_entries(versions)), 1)

        expected_headers = {
            "infrastructure/modules/client_pool/versions.tf": [("terraform", ()), ("required_providers", ())],
            "infrastructure/modules/client_pool/variables.tf": [
                ("variable", ("cluster_name",)),
                ("variable", ("deployment_name",)),
                ("variable", ("region",)),
                ("variable", ("authorized_keys",)),
                ("variable", ("firewall_id",)),
                ("validation", ()),
                ("variable", ("identity_tags",)),
                ("validation", ()),
                ("variable", ("pool_name",)),
                ("validation", ()),
                ("variable", ("client_nodes",)),
                ("validation", ()),
            ],
            "infrastructure/modules/client_pool/locals.tf": [("locals", ())],
            "infrastructure/modules/client_pool/main.tf": [
                ("resource", ("linode_placement_group", "pool")),
                ("resource", ("linode_instance", "client")),
                ("interface", ()),
                ("interface", ()),
                ("ipv4", ()),
                ("placement_group", ()),
            ],
            "infrastructure/modules/client_pool/outputs.tf": [
                ("output", ("identity_tags",)),
                ("output", ("placement_group",)),
                ("output", ("client_nodes",)),
            ],
        }
        for relative_path, expected in expected_headers.items():
            self.assertEqual(self.recursive_headers(self.tokens(relative_path)), expected, relative_path)

    def test_client_pool_inputs_preserve_the_existing_topology_contract(self):
        tokens = self.tokens("infrastructure/modules/client_pool/variables.tf")
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(tokens)],
            [("variable", (name,)) for name in (
                "cluster_name", "deployment_name", "region", "authorized_keys",
                "firewall_id", "identity_tags", "pool_name", "client_nodes",
            )],
        )
        types = {
            "cluster_name": ["string"],
            "deployment_name": ["string"],
            "region": ["string"],
            "authorized_keys": ["list", "(", "string", ")"],
            "firewall_id": ["number"],
            "identity_tags": ["list", "(", "string", ")"],
            "pool_name": ["string"],
            "client_nodes": CLIENT_NODES_TYPE,
        }
        for name, expected_type in types.items():
            variable = self.single_block(tokens, "variable", (name,))
            self.assertEqual(self.assignment(variable, "type"), expected_type)
            self.assertEqual(self.assignment(variable, "nullable"), ["false"])

        firewall_validation = self.single_block(self.single_block(tokens, "variable", ("firewall_id",)), "validation")
        self.assertEqual(assignments(firewall_validation), [
            ("condition", active_hcl_tokens("try(var.firewall_id != null && floor(var.firewall_id) == var.firewall_id && var.firewall_id > 0, false)")),
            ("error_message", ['"firewall_id must be a positive integer."']),
        ])
        identity_validation = self.single_block(self.single_block(tokens, "variable", ("identity_tags",)), "validation")
        self.assertEqual(assignments(identity_validation), [
            ("condition", active_hcl_tokens('length(var.identity_tags) == 2 && sort(distinct(var.identity_tags)) == sort(["nomad-cluster:${var.cluster_name}", "nomad-deployment:${var.deployment_name}",])')),
            ("error_message", ['"identity_tags must contain exactly the logical cluster and deployment identity tags."']),
        ])
        pool_validation = self.single_block(self.single_block(tokens, "variable", ("pool_name",)), "validation")
        self.assertEqual(assignments(pool_validation), [
            ("condition", active_hcl_tokens('contains(["general", "worker"], var.pool_name)')),
            ("error_message", ['"pool_name must be general or worker."']),
        ])
        nodes_validation = self.single_block(self.single_block(tokens, "variable", ("client_nodes",)), "validation")
        self.assertEqual(assignments(nodes_validation), [
            ("condition", CLIENT_NODES_VALIDATION),
            ("error_message", ['"client_nodes must be the selected general or worker Ubuntu 24.04 client topology with stable pool keys and fixed VPC /32 addresses."']),
        ])
        self.assertNotIn("recovery_only", tokens)
        self.assertNotIn("1024", tokens)

        locals_tokens = self.tokens("infrastructure/modules/client_pool/locals.tf")
        self.assertEqual(
            assignments(self.single_block(locals_tokens, "locals")),
            [("identity_tags", ["sort", "(", "distinct", "(", "var", ".", "identity_tags", ")", ")"])],
        )

    def test_root_client_pool_cap_is_five_in_every_structural_prerequisite(self):
        tokens = self.tokens("infrastructure/variables.tf")
        client_pools = self.single_block(tokens, "variable", ("client_pools",))
        validations = blocks(client_pools, "validation")
        self.assertEqual(len(validations), 5)
        cap = ("pool", ".", "count", "<", "=", "5")
        for validation in validations[:4]:
            self.assertTrue(contains_sequence(self.assignment(validation, "condition"), cap))
        self.assertFalse(contains_sequence(self.assignment(validations[4], "condition"), cap))
        self.assertEqual(sum(1 for index in range(len(tokens) - len(cap) + 1) if tuple(tokens[index:index + len(cap)]) == cap), 4)
        self.assertFalse(contains_sequence(tokens, ("pool", ".", "count", "<", "=", "1024")))
        self.assertEqual(
            self.assignment(validations[0], "error_message"),
            ['"client_pools must contain exactly valid general and worker pools with the required shapes, images, counts of at most five, and offsets."'],
        )
        native = self.tokens("infrastructure/tests/validation.tftest.hcl")
        self.assertEqual(len(blocks(native, "run")), 42)
        run = self.single_block(native, "run", ("client_count_over_placement_group_limit_fails",))
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(run)], [("variables", ())])
        self.assertEqual(assignments(run), [
            ("command", ["plan"]),
            ("expect_failures", ["[", "var", ".", "client_pools", "]"]),
        ])
        variables = self.single_block(run, "variables")
        self.assertEqual(assignments(variables), [
            ("client_pools", active_hcl_tokens('''{
  general = {
    count       = 6
    type        = "g6-dedicated-4"
    image       = "linode/ubuntu24.04"
    host_offset = 6
  }
  worker = {
    count       = 0
    type        = "g6-dedicated-8"
    image       = "linode/ubuntu24.04"
    host_offset = 32
  }
}''')),
        ])

    def test_root_region_postcondition_and_client_pool_wiring_are_exact(self):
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
            if path.name != "main.tf":
                self.assertEqual(blocks(tokens, "data"), [], path.name)
                self.assertEqual(blocks(tokens, "module"), [], path.name)

        main = self.tokens("infrastructure/main.tf")
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(main)], ROOT_ENTRIES)
        region = self.single_block(main, "data", ("linode_region", "selected"))
        self.assertEqual(assignments(region), [("id", ["var", ".", "region"])])
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(region)], [("lifecycle", ())])
        lifecycle = self.single_block(region, "lifecycle")
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(lifecycle)], [("postcondition", ())])
        postcondition = self.single_block(lifecycle, "postcondition")
        self.assertEqual(assignments(postcondition), [
            ("condition", REGION_CONDITION),
            ("error_message", ['"region must be operational, advertise one exact compatible Placement Group capability, expose one placement-group limit object, allow at least five Linodes per group, and allow unlimited (0) or at least three placement groups per customer."']),
        ])

        client = self.single_block(main, "module", ("client_pools",))
        self.assertEqual(assignments(client), [
            ("source", ['"./modules/client_pool"']),
            ("for_each", ["var", ".", "client_pools"]),
            ("cluster_name", ["var", ".", "cluster_name"]),
            ("deployment_name", ["var", ".", "deployment_name"]),
            ("identity_tags", ["local", ".", "identity_tags"]),
            ("region", ["var", ".", "region"]),
            ("authorized_keys", ["var", ".", "authorized_keys"]),
            ("firewall_id", ["module", ".", "firewalls", ".", "firewall_ids", "[", "each", ".", "key", "]"]),
            ("pool_name", ["each", ".", "key"]),
            ("client_nodes", active_hcl_tokens("{ for key, node in local.client_nodes : key => node if node.pool == each.key }")),
        ])

    def test_strict_pool_placement_is_unconditional_and_identity_safe(self):
        tokens = self.module_tokens()
        resources = [entry for entry in _block_entries(tokens) if entry[0] == "resource"]
        self.assertEqual([(kind, labels) for kind, labels, _ in resources], [
            ("resource", ("linode_placement_group", "pool")),
            ("resource", ("linode_instance", "client")),
        ])
        group = self.single_block(tokens, "resource", ("linode_placement_group", "pool"))
        self.assertEqual(assignments(group), [
            ("label", ['"${var.deployment_name}-${var.pool_name}"']),
            ("region", ["var", ".", "region"]),
            ("placement_group_type", ['"anti_affinity:local"']),
            ("placement_group_policy", ['"strict"']),
        ])
        self.assertEqual(_block_entries(group), [])
        self.assertNotIn("placement_group_assignment", tokens)
        self.assertNotIn("tags", group)

    def test_keyed_clients_have_exact_network_identity_firewall_and_placement(self):
        tokens = self.module_tokens()
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(tokens) if kind == "resource"],
            [
                ("resource", ("linode_placement_group", "pool")),
                ("resource", ("linode_instance", "client")),
            ],
        )
        instance = self.single_block(tokens, "resource", ("linode_instance", "client"))
        self.assertEqual(assignments(instance), [
            ("for_each", ["var", ".", "client_nodes"]),
            ("label", ["each", ".", "value", ".", "label"]),
            ("region", ["var", ".", "region"]),
            ("type", ["each", ".", "value", ".", "type"]),
            ("image", ["each", ".", "value", ".", "image"]),
            ("authorized_keys", ["var", ".", "authorized_keys"]),
            ("tags", ["local", ".", "identity_tags"]),
            ("firewall_id", ["var", ".", "firewall_id"]),
            ("private_ip", ["true"]),
            ("interface_generation", ['"legacy_config"']),
        ])
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(instance)], [
            ("interface", ()), ("interface", ()), ("placement_group", ()),
        ])
        interfaces = blocks(instance, "interface")
        self.assertEqual(assignments(interfaces[0]), [("purpose", ['"public"'])])
        self.assertEqual(assignments(interfaces[1]), [
            ("purpose", ['"vpc"']),
            ("subnet_id", ["each", ".", "value", ".", "subnet_id"]),
        ])
        self.assertEqual(assignments(self.single_block(interfaces[1], "ipv4")), [("vpc", ["each", ".", "value", ".", "vpc_ipv4"])])
        self.assertEqual(
            assignments(self.single_block(instance, "placement_group")),
            [("id", ["tonumber", "(", "linode_placement_group", ".", "pool", ".", "id", ")"])],
        )
        self.assertEqual(blocks(instance, "lifecycle"), [])
        self.assertNotIn("nomad_pool", tokens)
        self.assertNotIn('"instance_key:', tokens)
        forbidden = {"disk", "config", "linode_instance_config", "linode_volume", "provisioner", "user_data", "stackscript", "dynamic"}
        self.assertTrue(forbidden.isdisjoint(tokens))

    def test_client_outputs_are_total_typed_and_private(self):
        outputs = self.tokens("infrastructure/modules/client_pool/outputs.tf")
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(outputs)], [
            ("output", ("identity_tags",)),
            ("output", ("placement_group",)),
            ("output", ("client_nodes",)),
        ])
        self.assertEqual(self.assignment(self.single_block(outputs, "output", ("identity_tags",)), "value"), ["local", ".", "identity_tags"])
        self.assertEqual(self.assignment(self.single_block(outputs, "output", ("placement_group",)), "value"), PLACEMENT_OUTPUT)
        self.assertEqual(self.assignment(self.single_block(outputs, "output", ("client_nodes",)), "value"), CLIENT_OUTPUT)
        forbidden = {"public", "ipv4_address", "token", "password", "certificate", "private_key", "volume", "job", "workload"}
        self.assertTrue(forbidden.isdisjoint(outputs))

    def test_shared_native_mocks_are_complete_for_the_expanded_root(self):
        expected_defaults = {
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
        expected_region = active_hcl_tokens('''{
  status       = "ok"
  capabilities = ["Placement Group"]
  placement_group_limits = [{
    maximum_linodes_per_pg   = 5
    maximum_pgs_per_customer = 3
  }]
}''')
        suites = (
            "infrastructure/tests/validation.tftest.hcl",
            "infrastructure/tests/firewalls.tftest.hcl",
            "infrastructure/tests/server_pool.tftest.hcl",
            "infrastructure/tests/client_pool.tftest.hcl",
            "infrastructure/tests/outputs.tftest.hcl",
        )
        for relative_path in suites:
            native = self.tokens(relative_path)
            provider = self.single_block(native, "mock_provider", ("linode",))
            self.assertEqual(assignments(provider), [("override_during", ["plan"])])
            self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(provider)], [
                ("mock_resource", ("linode_firewall",)),
                ("mock_resource", ("linode_placement_group",)),
                ("mock_resource", ("linode_instance",)),
                ("mock_resource", ("linode_volume",)),
                ("mock_resource", ("linode_nodebalancer",)),
                ("mock_resource", ("linode_nodebalancer_config",)),
                ("mock_resource", ("linode_nodebalancer_node",)),
                ("mock_data", ("linode_region",)),
            ])
            for name, expected in expected_defaults.items():
                self.assertEqual(self.assignment(self.single_block(provider, "mock_resource", (name,)), "defaults"), expected)
            self.assertEqual(self.assignment(self.single_block(provider, "mock_data", ("linode_region",)), "defaults"), expected_region)
            override = self.single_block(native, "override_data")
            self.assertEqual(assignments(override), [
                ("target", ["data", ".", "linode_region", ".", "selected"]),
                ("values", expected_region),
            ])

        client_suite = self.tokens("infrastructure/tests/client_pool.tftest.hcl")
        self.assertEqual(len(blocks(client_suite, "run")), 5)
        self.assertEqual(
            [(kind, labels) for kind, labels, _ in _block_entries(client_suite)],
            [
                ("mock_provider", ("linode",)),
                ("override_data", ()),
                ("mock_provider", ("cloudflare",)),
                *[("override_resource", ())] * 8,
                ("variables", ()),
                ("run", ("client_pools_baseline_contract",)),
                ("run", ("client_pools_worker_contract",)),
                ("run", ("client_pools_recovery_contract",)),
                ("run", ("client_pools_private_ipv4_handoff",)),
                ("run", ("client_pools_region_group_limit_fails",)),
            ],
        )

        overrides = blocks(client_suite, "override_resource")
        expected_overrides = [
            (["module", ".", "fabric", ".", "linode_vpc", ".", "main"], active_hcl_tokens('{ id = "1001" }')),
            (["module", ".", "fabric", ".", "linode_vpc_subnet", ".", "server"], active_hcl_tokens('{ id = "2001" }')),
            (["module", ".", "fabric", ".", "linode_vpc_subnet", ".", "client"], active_hcl_tokens('{ id = "2002" }')),
            (["module", ".", "client_pools", "[", '"general"', "]", ".", "linode_placement_group", ".", "pool"], active_hcl_tokens('{ id = "4101", is_compliant = true, members = [] }')),
            (["module", ".", "client_pools", "[", '"worker"', "]", ".", "linode_placement_group", ".", "pool"], active_hcl_tokens('{ id = "4102", is_compliant = true, members = [] }')),
            (["module", ".", "client_pools", "[", '"general"', "]", ".", "linode_instance", ".", "client", "[", '"general-1"', "]"], active_hcl_tokens('{ id = "5101", private_ip_address = "192.168.128.11" }')),
            (["module", ".", "client_pools", "[", '"general"', "]", ".", "linode_instance", ".", "client", "[", '"general-2"', "]"], active_hcl_tokens('{ id = "5102", private_ip_address = "192.168.128.12" }')),
            (["module", ".", "client_pools", "[", '"worker"', "]", ".", "linode_instance", ".", "client", "[", '"worker-1"', "]"], active_hcl_tokens('{ id = "5201", private_ip_address = "192.168.128.21" }')),
        ]
        self.assertEqual(
            [assignments(override) for override in overrides],
            [[("target", target), ("values", values)] for target, values in expected_overrides],
        )

        global_variables = self.single_block(client_suite, "variables")
        self.assertEqual(assignments(global_variables), [
            ("cluster_name", ['"example-nomad"']),
            ("deployment_name", ['"example-nomad"']),
            ("region", ['"us-ord"']),
            ("authorized_keys", ["[", '"ssh-ed25519 AAAATEST operator@example"', "]"]),
            ("management_ipv4_cidrs", ["[", '"198.51.100.10/32"', "]"]),
            ("vault_ipv4_cidrs", ["[", '"10.91.0.0/16"', "]"]),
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
        ])

        positive_runs = {
            "client_pools_baseline_contract": (
                [],
                None,
                BASELINE_NATIVE_CONDITION,
                '"The baseline client pools must retain complete keyed node and unconditional placement-group handoffs."',
            ),
            "client_pools_worker_contract": (
                [("client_pools", active_hcl_tokens('''{
  general = { count = 2, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }
  worker  = { count = 1, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 }
}'''))],
                WORKER_REGION_VALUES,
                WORKER_NATIVE_CONDITION,
                '"A first worker must keep its dedicated shape, stable key, fixed VPC IP, private fallback IP, and unlimited-region placement contract."',
            ),
            "client_pools_recovery_contract": (
                [
                    ("deployment_name", ['"example-recovery"']),
                    ("management_ipv4_cidrs", ["[", '"198.51.100.20/32"', "]"]),
                    ("vault_ipv4_cidrs", ["[", '"10.92.0.0/16"', "]"]),
                    ("client_pools", active_hcl_tokens('{ general = { count = 0, type = "g6-dedicated-4", image = "linode/ubuntu24.04", host_offset = 6 }, worker = { count = 0, type = "g6-dedicated-8", image = "linode/ubuntu24.04", host_offset = 32 } }')),
                    ("dns_records", ["{", "}"]),
                    ("recovery_only", ["true"]),
                ],
                None,
                RECOVERY_NATIVE_CONDITION,
                '"Recovery must plan zero client addresses while preserving both unconditional placement groups and split identities."',
            ),
            "client_pools_private_ipv4_handoff": (
                [
                    ("nodebalancer_backend_mode", ['"private_ipv4"']),
                    ("nodebalancer_vpc_ipv4_cidr", ["null"]),
                    ("linode_api_version", ['"v4"']),
                ],
                None,
                PRIVATE_NATIVE_CONDITION,
                '"Private IPv4 mode must retain both private handoff addresses and the fixed firewall fallback source."',
            ),
        }
        for name, (expected_variables, expected_run_region, expected_condition, expected_message) in positive_runs.items():
            run = self.single_block(client_suite, "run", (name,))
            self.assertEqual(assignments(run), [("command", ["plan"])])
            expected_headers = [] if not expected_variables else [("variables", ())]
            if expected_run_region is not None:
                expected_headers.append(("override_data", ()))
            expected_headers.append(("assert", ()))
            self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(run)], expected_headers)
            if expected_variables:
                self.assertEqual(assignments(self.single_block(run, "variables")), expected_variables)
            if expected_run_region is not None:
                self.assertEqual(assignments(self.single_block(run, "override_data")), [
                    ("target", ["data", ".", "linode_region", ".", "selected"]),
                    ("values", expected_run_region),
                ])
            self.assertEqual(assignments(self.single_block(run, "assert")), [
                ("condition", expected_condition),
                ("error_message", [expected_message]),
            ])

        failure = self.single_block(client_suite, "run", ("client_pools_region_group_limit_fails",))
        self.assertEqual([(kind, labels) for kind, labels, _ in _block_entries(failure)], [("override_data", ())])
        self.assertEqual(assignments(failure), [
            ("command", ["plan"]),
            ("expect_failures", ["[", "data", ".", "linode_region", ".", "selected", "]"]),
        ])
        self.assertEqual(assignments(self.single_block(failure, "override_data")), [
            ("target", ["data", ".", "linode_region", ".", "selected"]),
            ("values", FAIL_REGION_VALUES),
        ])


class ClientPoolContractMutationTest(unittest.TestCase):
    """Prove realistic active-HCL bypasses are rejected by the contract."""

    def source_tokens(self, relative_path):
        return active_hcl_tokens((ROOT / relative_path).read_text())

    def contract(self, method_name, overrides):
        contract = ClientPoolContractTest(method_name)
        contract.tokens = lambda relative_path: overrides.get(relative_path, self.source_tokens(relative_path))
        return contract

    def assert_rejects(self, method_name, relative_path, mutated):
        with self.assertRaises(AssertionError):
            getattr(self.contract(method_name, {relative_path: mutated}), method_name)()

    @staticmethod
    def replace_once(tokens, old, new):
        for index in range(len(tokens) - len(old) + 1):
            if tokens[index:index + len(old)] == old:
                return [*tokens[:index], *new, *tokens[index + len(old):]]
        raise AssertionError(f"missing mutation source: {old}")

    @staticmethod
    def replace_last_once(tokens, old, new):
        for index in range(len(tokens) - len(old), -1, -1):
            if tokens[index:index + len(old)] == old:
                return [*tokens[:index], *new, *tokens[index + len(old):]]
        raise AssertionError(f"missing mutation source: {old}")

    def test_native_contract_rejects_run_local_override_and_behavioral_assertion_drift(self):
        path = "infrastructure/tests/client_pool.tftest.hcl"
        source = self.source_tokens(path)
        method = "test_shared_native_mocks_are_complete_for_the_expanded_root"
        mutations = (
            self.replace_once(
                source,
                ["maximum_pgs_per_customer", "=", "2"],
                ["maximum_pgs_per_customer", "=", "3"],
            ),
            self.replace_once(source, ['"Placement Groups"'], ['"Placement Group"']),
            self.replace_last_once(source, ['"192.168.128.21"'], ['"192.168.128.99"']),
            self.replace_once(source, ['"5101"'], ['"5199"']),
        )
        for mutated in mutations:
            self.assert_rejects(method, path, mutated)

    def test_cap_regression_rejects_invalid_non_count_fixture_fields(self):
        path = "infrastructure/tests/validation.tftest.hcl"
        source = self.source_tokens(path)
        method = "test_root_client_pool_cap_is_five_in_every_structural_prerequisite"
        marker = source.index('"client_count_over_placement_group_limit_fails"')
        for old, new in (
            (['"g6-dedicated-4"'], ['"g6-standard-1"']),
            (['"linode/ubuntu24.04"'], ['"linode/debian12"']),
            (["host_offset", "=", "6"], ["host_offset", "=", "0"]),
            (["host_offset", "=", "32"], ["host_offset", "=", "0"]),
        ):
            tail = self.replace_once(source[marker:], old, new)
            self.assert_rejects(method, path, [*source[:marker], *tail])

    def test_root_mutations_reject_decoys_checks_preflight_drift_and_cross_role_wiring(self):
        path = "infrastructure/main.tf"
        source = self.source_tokens(path)
        method = "test_root_region_postcondition_and_client_pool_wiring_are_exact"
        mutations = [
            (["id", "=", "var", ".", "region"], ["id", "=", '"us-ord"']),
            (["self", ".", "status", "=", "=", '"ok"'], ["var", ".", "status", "=", "=", '"ok"']),
            (['"ok"'], ['"offline"']),
            (['"Placement Group"'], ['"placement group"']),
            (["maximum_linodes_per_pg", ">", "=", "5"], ["maximum_linodes_per_pg", ">", "=", "4"]),
            (["maximum_pgs_per_customer", ">", "=", "3"], ["maximum_pgs_per_customer", ">", "=", "2"]),
            (["for_each", "=", "var", ".", "client_pools"], ["for_each", "=", "local", ".", "client_pools"]),
            (["firewall_ids", "[", "each", ".", "key", "]"], ["firewall_ids", ".", "server"]),
            (["node", ".", "pool", "=", "=", "each", ".", "key"], ["node", ".", "role", "=", "=", '"client"']),
        ]
        for old, new in mutations:
            with self.subTest(old=old):
                self.assert_rejects(method, path, self.replace_once(source, old, new))
        for injected in (
            'check "unsafe" { assert { condition = true error_message = "unsafe" } }',
            'data "linode_region" "decoy" { id = var.region }',
            'module "decoy" { source = "./modules/fabric" }',
        ):
            self.assert_rejects(method, path, [*source, *active_hcl_tokens(injected)])

    def test_required_preflight_group_network_and_escape_mutations_are_rejected(self):
        root_path = "infrastructure/main.tf"
        root = self.source_tokens(root_path)
        root_method = "test_root_region_postcondition_and_client_pool_wiring_are_exact"
        capability_intersection = '''setintersection(
  toset(self.capabilities),
  toset(["Placement Group", "Placement Groups"]),
)'''
        accepts_both_capabilities = active_hcl_tokens(f'''try(
  self.status == "ok" &&
  {capability_intersection} != toset([]) &&
  length(self.placement_group_limits) == 1 &&
  self.placement_group_limits[0].maximum_linodes_per_pg >= 5 &&
  (
    self.placement_group_limits[0].maximum_pgs_per_customer == 0 ||
    self.placement_group_limits[0].maximum_pgs_per_customer >= 3
  ),
  false,
)''')
        missing_capability_gate = active_hcl_tokens('''try(
  self.status == "ok" &&
  length(self.placement_group_limits) == 1 &&
  self.placement_group_limits[0].maximum_linodes_per_pg >= 5 &&
  (
    self.placement_group_limits[0].maximum_pgs_per_customer == 0 ||
    self.placement_group_limits[0].maximum_pgs_per_customer >= 3
  ),
  false,
)''')
        root_mutations = (
            self.replace_once(root, ["length", "(", "self", ".", "placement_group_limits", ")", "=", "=", "1"], ["length", "(", "self", ".", "placement_group_limits", ")", "=", "=", "0"]),
            self.replace_once(root, ["length", "(", "self", ".", "placement_group_limits", ")", "=", "=", "1"], ["length", "(", "self", ".", "placement_group_limits", ")", "=", "=", "2"]),
            [token if token != '"Placement Groups"' else '"Placement Group"' for token in root],
            self.replace_once(root, REGION_CONDITION, accepts_both_capabilities),
            self.replace_once(root, REGION_CONDITION, missing_capability_gate),
            self.replace_once(root, ['"region must be operational, advertise one exact compatible Placement Group capability, expose one placement-group limit object, allow at least five Linodes per group, and allow unlimited (0) or at least three placement groups per customer."'], ['"region unavailable"']),
        )
        for mutated in root_mutations:
            self.assert_rejects(root_method, root_path, mutated)

        data_body = blocks(root, "data", ("linode_region", "selected"))[0]
        lifecycle = blocks(data_body, "lifecycle")[0]
        postcondition = blocks(lifecycle, "postcondition")[0]
        modules = [entry for entry in _block_entries(root) if entry[0] == "module"]

        def rebuild_root(data_nested):
            rebuilt = ["data", '"linode_region"', '"selected"', "{", "id", "=", "var", ".", "region", *data_nested, "}"]
            for kind, labels, body in modules:
                rebuilt.extend([kind, *(f'"{label}"' for label in labels), "{", *body, "}"])
            return rebuilt

        self.assert_rejects(root_method, root_path, rebuild_root([]))
        self.assert_rejects(root_method, root_path, rebuild_root(["lifecycle", "{", "}"]))
        self.assert_rejects(
            root_method,
            root_path,
            rebuild_root(["lifecycle", "{", "postcondition", "{", *postcondition[:-2], "}", "}"]),
        )

        main_path = "infrastructure/modules/client_pool/main.tf"
        main = self.source_tokens(main_path)
        group_method = "test_strict_pool_placement_is_unconditional_and_identity_safe"
        client_method = "test_keyed_clients_have_exact_network_identity_firewall_and_placement"
        boundary_method = "test_client_pool_child_has_exact_pinned_file_boundary"
        group_cases = (
            (["label", "=", '"${var.deployment_name}-${var.pool_name}"'], ["label", "=", '"${var.cluster_name}-${var.pool_name}"']),
            (["region", "=", "var", ".", "region"], ["region", "=", "var", ".", "region", "tags", "=", "local", ".", "identity_tags"]),
            (["label", "=", '"${var.deployment_name}-${var.pool_name}"'], ["count", "=", "1", "label", "=", '"${var.deployment_name}-${var.pool_name}"']),
        )
        for old, new in group_cases:
            self.assert_rejects(group_method, main_path, self.replace_once(main, old, new))

        old_interfaces = active_hcl_tokens('''interface { purpose = "public" }
interface {
  purpose = "vpc"
  subnet_id = each.value.subnet_id
  ipv4 { vpc = each.value.vpc_ipv4 }
}''')
        new_interfaces = active_hcl_tokens('''interface {
  purpose = "vpc"
  subnet_id = each.value.subnet_id
  ipv4 { vpc = each.value.vpc_ipv4 }
}
interface { purpose = "public" }''')
        missing_public_interface = active_hcl_tokens('''interface {
  purpose = "vpc"
  subnet_id = each.value.subnet_id
  ipv4 { vpc = each.value.vpc_ipv4 }
}''')
        client_cases = (
            self.replace_once(main, old_interfaces, new_interfaces),
            self.replace_once(main, old_interfaces, missing_public_interface),
            self.replace_once(main, ["vpc", "=", "each", ".", "value", ".", "vpc_ipv4"], ["vpc", "=", "auto"]),
            self.replace_once(main, ["tags", "=", "local", ".", "identity_tags"], ["tags", "=", "concat", "(", "local", ".", "identity_tags", ",", "[", '"instance_key:${each.key}"', "]", ")"]),
            [*main, *active_hcl_tokens('resource "linode_instance_config" "unsafe" {}')],
            [*main, *active_hcl_tokens('resource "linode_volume" "unsafe" {}')],
            [*main, *active_hcl_tokens('resource "nomad_job" "unsafe" {}')],
            [*main, *active_hcl_tokens('resource "linode_placement_group_assignment" "unsafe" {}')],
        )
        for mutated in client_cases:
            self.assert_rejects(client_method, main_path, mutated)

        group_body = blocks(main, "resource", ("linode_placement_group", "pool"))[0]
        instance_body = blocks(main, "resource", ("linode_instance", "client"))[0]

        def rebuild_instance(extra_body):
            return [
                "resource", '"linode_placement_group"', '"pool"', "{", *group_body, "}",
                "resource", '"linode_instance"', '"client"', "{", *instance_body, *extra_body, "}",
            ]

        in_place_escapes = (
            active_hcl_tokens('lifecycle { prevent_destroy = true }'),
            active_hcl_tokens('placement_group_externally_managed = true'),
            active_hcl_tokens('disk { label = "unsafe" size = 1024 filesystem = "ext4" }'),
            active_hcl_tokens('metadata { user_data = base64encode("unsafe") }'),
            active_hcl_tokens('provisioner "local-exec" { command = "true" }'),
        )
        for escape in in_place_escapes:
            mutated = rebuild_instance(escape)
            self.assert_rejects(client_method, main_path, mutated)
            if escape[1] != "=":
                self.assert_rejects(boundary_method, main_path, mutated)

    def test_cap_input_and_resource_mutations_are_rejected(self):
        cap_method = "test_root_client_pool_cap_is_five_in_every_structural_prerequisite"
        cap_path = "infrastructure/variables.tf"
        cap_source = self.source_tokens(cap_path)
        starts = [index for index in range(len(cap_source) - 5) if cap_source[index:index + 6] == ["pool", ".", "count", "<", "=", "5"]]
        self.assertEqual(len(starts), 4)
        for start in starts:
            mutated = list(cap_source)
            mutated[start + 5] = "6"
            self.assert_rejects(cap_method, cap_path, mutated)
        self.assert_rejects(cap_method, cap_path, [*cap_source, "pool", ".", "count", "<", "=", "1024"])

        variable_method = "test_client_pool_inputs_preserve_the_existing_topology_contract"
        variable_path = "infrastructure/modules/client_pool/variables.tf"
        variables = self.source_tokens(variable_path)
        for old, new in (
            (["nullable", "=", "false"], ["nullable", "=", "true"]),
            (['"general"', ",", '"worker"'], ['"general"', ",", '"worker"', ",", '"other"']),
            (["var", ".", "firewall_id", ">", "0"], ["var", ".", "firewall_id", ">", "=", "0"]),
            (["floor", "(", "var", ".", "firewall_id", ")", "=", "=", "var", ".", "firewall_id"], ["true"]),
            (["node", ".", "subnet_id", ">", "0"], ["node", ".", "subnet_id", ">", "=", "0"]),
            (["node", ".", "subnet_id", ")", "=", "=", "node", ".", "subnet_id"], ["node", ".", "subnet_id", ")", "=", "=", "0"]),
            (["node", ".", "instance_key", "=", "=", "key"], ["true"]),
            (["node", ".", "vpc_ipv4", "=", "=", "cidrhost"], ["true", "&", "&", "cidrhost"]),
            (["32"], ["31"]),
        ):
            with self.subTest(old=old):
                self.assert_rejects(variable_method, variable_path, self.replace_once(variables, old, new))

        main_method = "test_keyed_clients_have_exact_network_identity_firewall_and_placement"
        group_method = "test_strict_pool_placement_is_unconditional_and_identity_safe"
        main_path = "infrastructure/modules/client_pool/main.tf"
        main = self.source_tokens(main_path)
        cases = (
            (group_method, ['"strict"'], ['"flexible"']),
            (group_method, ['"anti_affinity:local"'], ['"affinity:local"']),
            (group_method, ["region", "=", "var", ".", "region"], ["region", "=", '"us-ord"']),
            (main_method, ["for_each", "=", "var", ".", "client_nodes"], ["count", "=", "length", "(", "var", ".", "client_nodes", ")"]),
            (main_method, ["tags", "=", "local", ".", "identity_tags"], ["tags", "=", "concat", "(", "local", ".", "identity_tags", ",", "[", '"nomad_pool:general"', "]", ")"]),
            (main_method, ["firewall_id", "=", "var", ".", "firewall_id"], ["firewall_id", "=", "0"]),
            (main_method, ["private_ip", "=", "true"], ["private_ip", "=", "false"]),
            (main_method, ["interface_generation", "=", '"legacy_config"'], ["interface_generation", "=", '"linode"']),
            (main_method, ["subnet_id", "=", "each", ".", "value", ".", "subnet_id"], ["subnet_id", "=", "1"]),
            (main_method, ["vpc", "=", "each", ".", "value", ".", "vpc_ipv4"], ["vpc", "=", "null"]),
            (main_method, ["tonumber", "(", "linode_placement_group", ".", "pool", ".", "id", ")"], ["linode_placement_group", ".", "pool", ".", "id"]),
        )
        for method, old, new in cases:
            with self.subTest(old=old):
                self.assert_rejects(method, main_path, self.replace_once(main, old, new))
        for method, injected in (
            (group_method, 'resource "linode_placement_group" "second" { label = "unsafe" region = var.region placement_group_type = "anti_affinity:local" placement_group_policy = "strict" }'),
            (main_method, 'resource "linode_instance" "second" {}'),
            (main_method, 'resource "linode_volume" "unsafe" {}'),
            (main_method, 'resource "linode_placement_group_assignment" "unsafe" {}'),
            (main_method, 'dynamic "interface" { for_each = [] content {} }'),
            (main_method, 'resource "nomad_job" "unsafe" {}'),
        ):
            self.assert_rejects(method, main_path, [*main, *active_hcl_tokens(injected)])

    def test_output_and_native_mock_mutations_are_rejected(self):
        output_path = "infrastructure/modules/client_pool/outputs.tf"
        outputs = self.source_tokens(output_path)
        method = "test_client_outputs_are_total_typed_and_private"
        for old, new in (
            (["tonumber", "(", "linode_instance"], ["linode_instance"]),
            (["subnet_id", "=", "node", ".", "subnet_id"], ["subnet_id", "=", "null"]),
            (["private_ipv4", "=", "linode_instance"], ["public_ipv4", "=", "linode_instance"]),
        ):
            self.assert_rejects(method, output_path, self.replace_once(outputs, old, new))
        self.assert_rejects(method, output_path, [*outputs, *active_hcl_tokens('output "public_ip" { value = "203.0.113.1" }')])

        native_path = "infrastructure/tests/client_pool.tftest.hcl"
        native = self.source_tokens(native_path)
        native_method = "test_shared_native_mocks_are_complete_for_the_expanded_root"
        for old, new in (
            (['"Placement Group"'], ['"placement group"']),
            (["maximum_linodes_per_pg", "=", "5"], ["maximum_linodes_per_pg", "=", "4"]),
            (["maximum_pgs_per_customer", "=", "3"], ["maximum_pgs_per_customer", "=", "2"]),
            (["toset", "(", "data", ".", "linode_region"], ["data", ".", "linode_region"]),
            (["tolist", "(", "[", "{", "maximum_linodes_per_pg"], ["[", "{", "maximum_linodes_per_pg"]),
        ):
            self.assert_rejects(native_method, native_path, self.replace_once(native, old, new))

    def test_comments_and_heredocs_remain_opaque(self):
        tokens = active_hcl_tokens('''# resource "linode_volume" "unsafe" {}
locals { note = <<EOT
resource "linode_instance" "unsafe" { tags = ["nomad_pool:unsafe"] }
EOT
}''')
        self.assertNotIn("linode_volume", tokens)
        self.assertNotIn("linode_instance", tokens)
        self.assertNotIn("nomad_pool", tokens)

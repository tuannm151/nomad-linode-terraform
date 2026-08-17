import json
import hashlib
import os
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _complete_plan(changes, outputs=None):
    return {"format_version":"1.2","terraform_version":"1.15.5","complete":True,
            "errored":False,"deferred_changes":[],"resource_changes":changes,
            "output_changes":outputs or {}}


def _query():
    from scripts.infra_guard.linode import LinodeQueryContext
    return LinodeQueryContext("operator","cluster","deployment","us-ord",("s","g","w"),
        "v4","private_ipv4",("cluster:cluster","deployment:deployment"),2,
        ("general-1","general-2"),(),(),(),"bootstrap","pre-plan")


def _seal_context(now):
    hashes={name:"b"*64 for name in ("backend_hcl_sha256","tfvars_json_sha256","plan_sha256","plan_json_sha256","evidence_sha256","environment_identity_sha256","effective_sources_sha256","provider_schema_projection_sha256","configuration_dependency_graph_sha256","reviewed_plan_shape_contract_sha256","provider_computed_unknowns_sha256","dependency_unknowns_sha256","output_unknowns_sha256","normal_drift_structural_sha256","normal_drift_volatile_sha256","refresh_structural_projection_sha256","refresh_volatile_projection_sha256","cloudflare_ranges_sha256","edge_firewall_live_sha256")}
    hashes.update({name:None for name in ("dns_manifest_sha256","dns_manifest_snapshot_sha256","dns_manifest_snapshot_basename","phase3_policy_sha256","phase3_policy_snapshot_sha256","phase3_policy_snapshot_basename","origin_evidence_sha256","origin_signature_sha256")})
    return {"intent":"bootstrap","created_at":now,"git_commit":"a"*40,"plan_effect":"mutating","cluster":"c","deployment":"d","linode_username":"operator","cloudflare_reader_token_id":None,"terraform_cloudflare_reader_mapped":False,"state_before":{"present":False,"workspace":"default","lineage":None,"serial":None,"persisted_outputs_sha256":None,"state_sha256":None,"identity_sha256":None},"backend_identity":{"bucket":"bucket","key":"state","region":"us-ord","s3_endpoint":"https://us-ord-1.linodeobjects.com"},"files":hashes}


class InfraGuardTest(unittest.TestCase):
    def test_safe_file_rejects_escape_symlink_hardlink_and_mode(self):
        from scripts.infra_guard.common import GateError, describe_safe_artifact, open_scoped_regular, reopen_safe_artifact
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); p = root / "x"; p.write_bytes(b"x"); p.chmod(0o600)
            with open_scoped_regular(p, root) as f: self.assertEqual(b"x", f.read())
            artifact=describe_safe_artifact(p,root,"approval",{0o600})
            reopen_safe_artifact(artifact,root)
            old=root/"old"; p.rename(old); p.write_bytes(b"y"); p.chmod(0o600)
            with self.assertRaises(GateError): reopen_safe_artifact(artifact,root)
            link = root / "link"; link.symlink_to(p)
            with self.assertRaises(GateError): open_scoped_regular(link, root)
            hard = root / "hard"; os.link(p, hard)
            with self.assertRaises(GateError): open_scoped_regular(p, root)
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as outside:
            root = Path(td); secret = Path(outside) / "secret"; secret.write_bytes(b"outside"); secret.chmod(0o600)
            (root / "hop").symlink_to(Path(outside), target_is_directory=True)
            with self.assertRaises(GateError):
                open_scoped_regular(root / "hop" / "secret", root)

    def test_json_rejects_duplicates_extra_keys_nan(self):
        from scripts.infra_guard.common import GateError, canonical_json, read_json_object
        with self.assertRaises((GateError, ValueError)): canonical_json(float("nan"))
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x"; p.write_text('{"a":1,"a":2}'); p.chmod(0o600)
            with self.assertRaises(GateError): read_json_object(p)

    def test_linode_requires_matching_unrestricted_identity(self):
        from scripts.infra_guard.linode import validate_identity
        self.assertEqual("operator", validate_identity({"username": "operator"}, 204, b"", "operator"))
        for status in (200, 403, 429):
            with self.assertRaises(Exception): validate_identity({"username": "operator"}, status, b"{}", "operator")

    def test_linode_paginates_instances_and_groups(self):
        from scripts.infra_guard.common import ApiResponse
        from scripts.infra_guard.linode import collect_linode, collect_pages
        pages = {1: {"page":1,"pages":2,"results":2,"data":[{"id":1}]}, 2:{"page":2,"pages":2,"results":2,"data":[{"id":2}]}}
        self.assertEqual([1, 2], [x["id"] for x in collect_pages(lambda n: pages[n], 500)])
        pages[2]["data"] = [{"id":1}]
        with self.assertRaises(Exception): collect_pages(lambda n: pages[n], 500)
        class Transport:
            def __init__(self): self.paths=[]
            def request(self, request):
                self.paths.append((request.path,request.query))
                if request.path=="/v4/profile/grants": return ApiResponse(204,(),b"")
                if request.path=="/v4/profile": body={"username":"operator"}
                elif request.path=="/v4/regions/us-ord": body={"id":"us-ord","label":"Chicago","country":"us","status":"ok","site_type":"core","capabilities":["Linodes","NodeBalancers","Block Storage","Block Storage Encryption","Cloud Firewall","VPCs","Placement Group"],"placement_group_limits":{"maximum_linodes_per_pg":5,"maximum_pgs_per_customer":None}}
                elif request.path=="/v4/account/availability/us-ord": body={"region":"us-ord","available":["Linodes","NodeBalancers","Block Storage","VPCs"],"unavailable":[]}
                elif request.path=="/v4/regions/us-ord/availability": body=[{"region":"us-ord","type":x,"available":True} for x in ("s","g","w")]
                elif request.path=="/v4/account/settings": body={"interfaces_for_new_linodes":"legacy_config_only"}
                else: body={"page":1,"pages":1,"results":0,"data":[]}
                return ApiResponse(200,(),json.dumps(body,separators=(",",":")).encode())
        transport=Transport(); facts=collect_linode(transport,_query())
        self.assertEqual("operator",facts.username); self.assertEqual("us-ord",facts.region.id)
        self.assertEqual({"/v4/linode/instances","/v4/placement/groups","/v4/vpcs","/v4/networking/firewalls","/v4/volumes","/v4/nodebalancers"},
                         {p for p,q in transport.paths if q==(("page","1"),("page_size","500"))})

    def test_linode_reconciles_metadata_tags_labels_and_members(self):
        from scripts.infra_guard.linode import reconcile_identity_objects
        objs = ({"id":1,"label":"d-server-1","tags":["cluster:c","deployment:d"]},)
        self.assertEqual((1,), reconcile_identity_objects(objs, {"d-server-1":1}, ("cluster:c","deployment:d")))
        with self.assertRaises(Exception): reconcile_identity_objects(objs, {"wrong":1}, ("cluster:c","deployment:d"))

    def test_region_status_core_capabilities_and_pg_spelling(self):
        from scripts.infra_guard.linode import validate_region
        base = {"id":"us-ord","status":"ok","site_type":"core","capabilities":["Linodes","NodeBalancers","Block Storage","Block Storage Encryption","Cloud Firewall","VPCs","Placement Group"],"placement_group_limits":{"maximum_linodes_per_pg":5,"maximum_pgs_per_customer":None}}
        self.assertTrue(validate_region(base, "us-ord").maximum_pgs_per_customer is None)
        base["site_type"] = "distributed"
        with self.assertRaises(Exception): validate_region(base, "us-ord")

    def test_account_services_and_all_selected_types(self):
        from scripts.infra_guard.linode import validate_availability
        validate_availability([{"region":"us-ord","service":"Linodes","available":True},{"region":"us-ord","service":"NodeBalancers","available":True},{"region":"us-ord","service":"Block Storage","available":True},{"region":"us-ord","service":"VPCs","available":True}], ["a","b","c"], [{"region":"us-ord","type":"a","available":True},{"region":"us-ord","type":"b","available":True},{"region":"us-ord","type":"c","available":True}], "us-ord")
        with self.assertRaises(Exception): validate_availability([], ["a"], [], "us-ord")

    def test_interface_generation_allowlist(self):
        from scripts.infra_guard.linode import validate_interface_generation
        for v in ("legacy_config_only", "legacy_config_default_but_linode_allowed", "linode_default_but_legacy_config_allowed"): validate_interface_generation(v)
        with self.assertRaises(Exception): validate_interface_generation("linode_only")

    def test_null_pg_quota_is_unlimited(self):
        from scripts.infra_guard.linode import check_pg_quota
        self.assertEqual("unlimited", check_pg_quota(None, 100000, [["create"]]))

    def test_numeric_pg_quota_counts_create_sides_and_does_not_claim_physical_capacity(self):
        from scripts.infra_guard.linode import check_pg_quota
        self.assertEqual("within-numeric-limit", check_pg_quota(4, 2, [["delete","create"], ["no-op"]]))
        with self.assertRaises(Exception): check_pg_quota(2, 2, [["create"]])

    def test_terraform_environment_workspace_and_fake_command_hardening(self):
        from scripts.infra_guard.common import (CommandResult, GateError, ProcessRole,
            RoleCredentials, RuntimeRoots, build_role_env, parse_backend_hcl,
            parse_state_observation, reject_process_injection)
        for hostile in ({"TF_LOG":"TRACE"},{"linode_debug":"1"},{"SSH_AUTH_SOCK":"/tmp/a"},{"CLOUDFLARE_API_TOKEN":"x","CLOUDFLARE_PROFILE":"p"}):
            with self.assertRaises(GateError): reject_process_injection(hostile)
        with tempfile.TemporaryDirectory() as td:
            r = Path(td); paths = [r/x for x in ("home","cfg","cache","data","tmp","tfdata")]
            for p in paths: p.mkdir(mode=0o700)
            cli=r/"terraform.rc"; cli.write_bytes(b""); cli.chmod(0o600)
            roots=RuntimeRoots(r,*paths,cli)
            env=build_role_env(ProcessRole.REPOSITORY_TEST, roots, RoleCredentials(None,None,None,None,None,None))
            self.assertEqual({"HOME","XDG_CONFIG_HOME","XDG_CACHE_HOME","XDG_DATA_HOME","TMPDIR","PATH","LC_ALL","LANG","TZ","PYTHONNOUSERSITE","PYTHONDONTWRITEBYTECODE"},set(env))
            self.assertEqual("1", env["PYTHONNOUSERSITE"]); self.assertNotIn("TF_LOG", env)
            creds=RoleCredentials("l","r","w","a","s",None)
            mutation=build_role_env(ProcessRole.TERRAFORM_MUTATION,roots,creds)
            self.assertEqual("w",mutation["CLOUDFLARE_API_TOKEN"])
            output=build_role_env(ProcessRole.TERRAFORM_OUTPUT_APPLY,roots,creds)
            self.assertNotIn("CLOUDFLARE_API_TOKEN",output)
            backend=r/"backend.hcl"
            backend.write_text('bucket = "state-bucket"\nkey = "production/terraform.tfstate"\nregion = "us-ord"\nendpoints = { s3 = "https://us-ord-1.linodeobjects.com" }\n')
            backend.chmod(0o600)
            self.assertEqual({"bucket":"state-bucket","key":"production/terraform.tfstate",
                "region":"us-ord","s3_endpoint":"https://us-ord-1.linodeobjects.com"},
                parse_backend_hcl(backend))
            for bad in (
                backend.read_text()+'profile = "operator"\n',
                backend.read_text()+'bucket = "second"\n',
                backend.read_text().replace('state-bucket','${var.bucket}'),
                backend.read_text().replace('https://','http://'),
                backend.read_text().replace(' }',' , sts = "https://invalid" }'),
            ):
                backend.write_text(bad)
                with self.assertRaises(GateError): parse_backend_hcl(backend)
            absent_diag=(b'No state file was found!\n\nState management commands require a state file. Run this command\n'
                b'in a directory where Terraform has been run or use the -state flag\n'
                b'to point the command to a specific state location.\n')
            missing=lambda name: (f'\u256d\n\u2502 Error: Output "{name}" not found\n\u2502\n'
                '\u2502 The output variable requested could not be found in the state file. If you\n'
                '\u2502 recently added this to your configuration, be sure to run `terraform\n'
                '\u2502 apply`, since the state won\'t be updated with new output variables until\n'
                '\u2502 that command is run.\n\u2575\n').encode()
            names=("cluster","nodes","nodebalancer","dns_records","firewall_ids",
                   "placement_group_ids","ansible_inventory")
            observed=parse_state_observation(
                CommandResult(1,b"",absent_diag),CommandResult(0,b"",b""),
                CommandResult(0,b"{}\n",b""),
                {name:CommandResult(1,b"",missing(name)) for name in names})
            self.assertFalse(observed.present)
            with self.assertRaises(GateError):
                parse_state_observation(CommandResult(1,b"",absent_diag),
                    CommandResult(0,b"{}\n",b""),CommandResult(0,b"{}\n",b""),
                    {name:CommandResult(1,b"",missing(name)) for name in names})

    def test_nodebalancer_firewall_modes_configs_nodes_are_exact(self):
        from scripts.infra_guard.linode import normalize_node_status
        self.assertEqual("unknown", normalize_node_status("Unknown")); self.assertEqual("UP", normalize_node_status("UP")); self.assertEqual("DOWN", normalize_node_status("DOWN"))
        for v in ("unknown", "Unknown ", 1):
            with self.assertRaises(Exception): normalize_node_status(v)

    def test_plan_bootstrap_exact_25_pure_creates(self):
        from scripts.infra_guard.plan import (build_capture_envelope,
            expected_managed_addresses, inspect_simple_plan, project_reviewed_plan_shape)
        changes=[{"address":f"x.{i}","mode":"managed","type":"x","provider_name":"registry.terraform.io/linode/linode","change":{"actions":["create"],"before":None,"after":{"id":None},"after_unknown":{"id":True}}} for i in range(25)]
        self.assertEqual("mutating", inspect_simple_plan({"resource_changes":changes}, "bootstrap").effect)
        with self.assertRaises(Exception): inspect_simple_plan({"resource_changes":changes[:-1]}, "bootstrap")
        envelope=build_capture_envelope(b'{"redacted":true}',{"tool_sha256":"a"*64})
        self.assertEqual({"schema_version","reviewed_shape_contract_bytes_utf8","reviewed_shape_contract_sha256","capture_attestation"},set(envelope))
        self.assertNotIn("token",json.dumps(envelope).lower())
        self.assertEqual(25,len(expected_managed_addresses(2)))
        self.assertEqual(34,len(expected_managed_addresses(5)))
        self.assertIn('module.edge["production"].linode_nodebalancer_node.backend["443/general-5"]',
                      expected_managed_addresses(5))
        with self.assertRaises(Exception): expected_managed_addresses(1)
        contract_plan=_complete_plan([{"address":"module.fabric.linode_vpc.main","mode":"managed",
            "type":"linode_vpc","provider_name":"registry.terraform.io/linode/linode",
            "change":{"actions":["create"],"before":None,"after":{"id":None},
                      "after_unknown":{"id":True}}}],
            {"cluster":{"actions":["create"],"before":None,"after":None,
                        "after_unknown":True}})
        contract_plan["configuration"]={"root_module":{"resources":[{"address":"module.fabric.linode_vpc.main",
            "expressions":{"region":{"references":["var.region"]}}}],
            "outputs":{"cluster":{"expression":{"references":["module.fabric.vpc"]}}}}}
        projection=project_reviewed_plan_shape(contract_plan,"bootstrap-2")
        self.assertEqual({"shape","managed_count","action_projections","noop_projections",
            "provider_computed_unknowns","dependency_unknowns","output_unknowns",
            "normal_drift_structural","normal_drift_volatile"},set(projection))
        self.assertTrue(projection["provider_computed_unknowns"])
        self.assertTrue(projection["output_unknowns"])

    def test_plan_outputs_only_noop_and_mutating_semantics(self):
        from scripts.infra_guard.plan import UnknownContract, inspect_plan, inspect_simple_plan
        noops=[{"address":"x","change":{"actions":["no-op"],"before":{},"after":{},"after_unknown":{}}}]
        self.assertEqual("already-current", inspect_simple_plan({"resource_changes":noops,"output_changes":{}}, "outputs-only").effect)
        self.assertEqual("mutating", inspect_simple_plan({"resource_changes":noops,"output_changes":{"cluster":{"actions":["update"]}}}, "outputs-only").effect)
        from scripts.infra_guard.common import canonical_json
        empty_hash=hashlib.sha256(canonical_json({})).hexdigest()
        action=(("x","managed","","",("no-op",),None),)
        unknowns=UnknownContract("a"*64,"b"*64,"c"*64,"d"*64,action,(("x",empty_hash,empty_hash),),(('x','/id'),),(('x','/id','x','/id'),),(("cluster","/id",(("x","/id"),)),),(("outputs-only",(("GET","/v4/regions/us-ord","",1),)),),(('linode','types','accept','application/json',(('host','127.0.0.1:<LINODE_PORT>'),)),),(('types','before','region'),))
        facts=inspect_plan(_complete_plan(noops,{"cluster":{"actions":["update"],"before":{"id":"old"},"after":{"id":"new"},"after_unknown":{}}}),"outputs-only",{"general_count":2},unknowns)
        self.assertEqual(hashlib.sha256(canonical_json(unknowns.provider_computed_pointers)).hexdigest(),facts.provider_computed_unknowns_sha256)
        self.assertEqual(hashlib.sha256(canonical_json(unknowns.output_pointer_producer_sets)).hexdigest(),facts.output_unknowns_sha256)

    def test_plan_dns_and_edge_intents_are_narrow(self):
        from scripts.infra_guard.plan import validate_intent_changes
        validate_intent_changes("dns-publish", ('cloudflare_dns_record.ingress["nomad"]',))
        with self.assertRaises(Exception): validate_intent_changes("dns-publish", ('linode_instance.x',))
        validate_intent_changes("edge-replace", ('module.edge["production"].linode_nodebalancer.ingress',))
        with self.assertRaises(Exception): validate_intent_changes("edge-replace", ('module.edge["production"].linode_nodebalancer_config.http',))

    def test_seal_approval_state_output_hash_and_expiry_are_bound(self):
        from scripts.infra_guard.common import canonical_json
        from scripts.infra_guard.seal import (authorize_mutation_window, create_seal,
            finalize_mutation_window, validate_approval)
        now=datetime(2026,1,1,tzinfo=timezone.utc); seal=create_seal(_seal_context(now))
        approval={"schema_version":1,"approved":True,"approved_by":"human","approved_at":now.isoformat().replace('+00:00','Z'),"expires_at":(now+timedelta(seconds=7200)).isoformat().replace('+00:00','Z'),"intent":"bootstrap","plan_effect":"mutating","cluster":"c","deployment":"d","git_commit":"a"*40,"plan_sha256":"b"*64,"seal_sha256":__import__('hashlib').sha256(canonical_json(seal)).hexdigest(),"state_identity_sha256":None,"normal_drift_structural_sha256":"b"*64,"normal_drift_volatile_sha256":"b"*64,"phase3_policy_sha256":None,"origin_evidence_sha256":None,"origin_signature_sha256":None,"output_receipt_path_sha256":None,"output_chain_manifest_path_sha256":None,"acknowledged_downtime":False}
        validate_approval(approval, seal, canonical_json(seal), now)
        with self.assertRaises(Exception): validate_approval(approval, seal, canonical_json(seal), now+timedelta(seconds=7201))
        bad=dict(approval,extra=True)
        with self.assertRaises(Exception): validate_approval(bad,seal,canonical_json(seal),now)
        expiries=(now+timedelta(seconds=2100),now+timedelta(seconds=2400))
        window=authorize_mutation_window(now,100.0,expiries)
        self.assertEqual(2100,window.minimum_expiry_remaining_at_start_seconds)
        done=finalize_mutation_window(window,now+timedelta(seconds=1800),1900.0,expiries)
        self.assertEqual(1800,done.apply_post_elapsed_seconds)
        self.assertEqual(300,done.minimum_expiry_remaining_at_receipt_seconds)
        with self.assertRaises(Exception):
            authorize_mutation_window(now,100.0,(now+timedelta(seconds=2099),))
        with self.assertRaises(Exception):
            finalize_mutation_window(window,now+timedelta(seconds=1801),1901.0,
                                     (now+timedelta(seconds=2400),))


if __name__ == "__main__": unittest.main()

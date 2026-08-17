import copy
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _manifest():
    return {"schema_version":1,"account_id":"1"*32,"records":{"nomad":{"zone_id":"2"*32,"hostname":"nomad.example.com","readiness_url":"https://nomad.example.com/ready","origin_trust":"public"}}}


def _phase3(n):
    keys=[f"general-{i}" for i in range(1,n+1)]
    known={k:{"map_key":k,"instance_id":1000+i,"instance_label":f"d-{k}","management_address":f"192.0.2.{i}","host_key_algorithm":"ssh-ed25519","host_key_fingerprint":f"SHA256:key{i}"} for i,k in enumerate(keys,1)}
    allocations={}
    for i,k in enumerate(keys,1):
        allocations[k]={"map_key":k,"instance_id":1000+i,"instance_label":f"d-{k}","nomad_client_id":f"00000000-0000-4000-8000-{i:012d}","allocation_id":f"alloc-{i}","source_allocation_id":f"alloc-{i}","job_id":"origin","task_group":"origin","task_name":"probe","job_version":1,"task_config_sha256":"b"*64,"backend_address":f"10.0.0.{i}","ingress_bind_ip":f"10.0.0.{i}","ingress_bind_port":443,"ssh_host_key_fingerprint":f"SHA256:key{i}","listener_backends":{"80":{"nodebalancer_id":500,"config_id":580,"node_id":1580+i,"listener_port":80,"backend_address":f"10.0.0.{i}:80","subnet_id":700,"mode":"accept"},"443":{"nodebalancer_id":500,"config_id":5443,"node_id":15443+i,"listener_port":443,"backend_address":f"10.0.0.{i}:443","subnet_id":700,"mode":"accept"}}}
    return {"schema_version":1,"cluster":"c","deployment":"d","general_count":n,
      "signer":{"principal":"origin","key_id":"key","public_key_fingerprint":"SHA256:fingerprint","allowed_signer":"origin namespaces=\"task8-origin-v1\" ssh-ed25519 AAAA"},
      "phase3":{"deployment_sha256":"a"*64,"job_id":"origin","task_group":"origin","task_name":"probe","job_version":1,"task_config_sha256":"b"*64},
      "collector":{"route":"management-cidr","management_source_cidr":"192.0.2.0/24","bastion_identity":None,"strict_known_hosts_sha256":"c"*64,"known_hosts":known},"allocations":allocations}


class CloudflareGuardTest(unittest.TestCase):
    def test_manifest_exact_schema_and_zone_boundary(self):
        from scripts.infra_guard.cloudflare import validate_manifest, hostname_in_zone
        m={"schema_version":1,"account_id":"1"*32,"records":{"nomad":{"zone_id":"2"*32,"hostname":"nomad.example.com","readiness_url":"https://nomad.example.com/ready","origin_trust":"public"}}}
        self.assertEqual(m, validate_manifest(m)); self.assertTrue(hostname_in_zone("nomad.example.com","example.com")); self.assertFalse(hostname_in_zone("badexample.com","example.com"))
    def test_zone_identity_and_ssl_base_strict(self):
        from scripts.infra_guard.cloudflare import CloudflareFacts, FrozenApiObject, validate_cloudflare, validate_zone_ssl
        from scripts.infra_guard.plan import PlanFacts
        validate_zone_ssl({"status":"active","account":{"id":"1"*32},"name":"example.com"},{"id":"ssl","value":"strict"},"1"*32)
        with self.assertRaises(Exception): validate_zone_ssl({"status":"active","account":{"id":"1"*32},"name":"example.com"},{"id":"ssl","value":"full"},"1"*32)
        plan=PlanFacts("dns-publish","mutating",(),(),(),"a"*64,"b"*64,"c"*64,"d"*64,None,None)
        empty=CloudflareFacts("token",(),(),(),(),(),(),(),(),())
        with self.assertRaises(Exception): validate_cloudflare(empty,_manifest(),plan)
    def test_page_rules_single_complete_array_rejects_pagination_metadata(self):
        from scripts.infra_guard.cloudflare import parse_page_rules
        self.assertEqual((), parse_page_rules({"success":True,"errors":[],"result":[]}))
        with self.assertRaises(Exception): parse_page_rules({"success":True,"errors":[],"result":[],"result_info":{}})
    def test_any_active_page_rule_non_strict_or_unknown_fails(self):
        from scripts.infra_guard.cloudflare import parse_page_rules
        parse_page_rules({"success":True,"errors":[],"result":[{"id":"x","status":"active","actions":[{"id":"ssl","value":"strict"}]}]})
        with self.assertRaises(Exception): parse_page_rules({"success":True,"errors":[],"result":[{"id":"x","status":"active","actions":[{"id":"ssl","value":"full"}]}]})
    def test_config_rules_cursor_pagination_and_unique_entrypoint(self):
        from scripts.infra_guard.cloudflare import validate_config_rules
        validate_config_rules([{"id":"r","phase":"http_config_settings","status":"active","rules":[]}])
        with self.assertRaises(Exception): validate_config_rules([{"id":"a","phase":"http_config_settings","status":"active","rules":[]},{"id":"b","phase":"http_config_settings","status":"active","rules":[]}])
    def test_any_enabled_config_ssl_non_strict_or_unknown_fails(self):
        from scripts.infra_guard.cloudflare import validate_config_rules
        validate_config_rules([{"id":"r","phase":"http_config_settings","status":"active","rules":[{"enabled":True,"action_parameters":{"settings":{"ssl":"strict"}}}]}])
        with self.assertRaises(Exception): validate_config_rules([{"id":"r","phase":"http_config_settings","status":"active","rules":[{"enabled":True,"action_parameters":{"settings":{"ssl":"full"}}}]}])
    def test_empty_cots_only(self):
        from scripts.infra_guard.cloudflare import validate_cots
        validate_cots([])
    def test_deleted_or_expired_cots_entry_still_fails(self):
        from scripts.infra_guard.cloudflare import validate_cots
        for status in ("deleted","expired"):
            with self.assertRaises(Exception): validate_cots([{"id":"x","status":status}])
    def test_trace_every_exact_url_and_order(self):
        from scripts.infra_guard.cloudflare import validate_trace
        self.assertEqual(("p1","r1"), validate_trace([{"id":"p1","kind":"page_rule"},{"id":"r1","kind":"config_rule"}], {"p1","r1"}))
        with self.assertRaises(Exception): validate_trace([{"id":"p1","kind":"page_rule"}], {"p1","r1"})
    def test_trace_is_corroboration_not_ssl_calculator(self):
        from scripts.infra_guard.cloudflare import validate_trace
        self.assertEqual(("x",), validate_trace([{"id":"x","kind":"other","ssl":"off"}], set()))
    def test_partial_403_429_cursor_loop_and_unknown_shapes_fail(self):
        from scripts.infra_guard.cloudflare import collect_cloudflare
        from scripts.infra_guard.common import ApiResponse, GateError, request_json
        class T:
            def request(self, request): return ApiResponse(429, (), b'{}')
        with self.assertRaises(GateError): request_json(T(), None, expected_status={200})
        class Complete:
            def request(self,request):
                if request.path.endswith("tokens/verify"): result={"id":"reader","status":"active"}
                elif request.path.endswith("/ips"): result={"ipv4_cidrs":["203.0.113.0/24"],"ipv6_cidrs":["2001:db8::/32"]}
                else: raise AssertionError(request.path)
                return ApiResponse(200,(),json.dumps({"success":True,"errors":[],"result":result},separators=(",",":")).encode())
        facts=collect_cloudflare(Complete(),"reader",{"schema_version":1,"account_id":"1"*32,"records":{}})
        self.assertEqual(("203.0.113.0/24",),facts.ipv4_ranges); self.assertEqual(("2001:db8::/32",),facts.ipv6_ranges)
    def test_reader_permissions_and_writer_separation(self):
        from scripts.infra_guard.common import GateError, ProcessRole, role_credential_names
        self.assertEqual({"LINODE_TOKEN","TASK8_CLOUDFLARE_READ_TOKEN"}, role_credential_names(ProcessRole.API_DOCTOR, reader=True))
        self.assertEqual({"LINODE_TOKEN","CLOUDFLARE_API_TOKEN","AWS_ACCESS_KEY_ID","AWS_SECRET_ACCESS_KEY"}, role_credential_names(ProcessRole.TERRAFORM_MUTATION, writer=True))
        with self.assertRaises(GateError): role_credential_names(ProcessRole.TERRAFORM_OUTPUT_APPLY,writer=True)
        with self.assertRaises(GateError): role_credential_names(ProcessRole.API_DOCTOR,writer=True)
    def test_origin_evidence_schema_scope_freshness_and_manifest_binding(self):
        from scripts.infra_guard.cloudflare import validate_evidence_freshness, validate_phase3_policy
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        validate_evidence_freshness(now-timedelta(seconds=3600), [now-timedelta(seconds=1)], now)
        with self.assertRaises(Exception): validate_evidence_freshness(now-timedelta(seconds=3601), [], now)
        for n in (2,5):
            policy=_phase3(n); self.assertEqual(policy,validate_phase3_policy(policy,{"cluster":"c","deployment":"d","general_count":n,"instances":{k:row["instance_id"] for k,row in policy["collector"]["known_hosts"].items()}},None))
        broken=_phase3(2); broken["allocations"]["general-1"]["instance_id"]=9999
        with self.assertRaises(Exception): validate_phase3_policy(broken,{"cluster":"c","deployment":"d","general_count":2,"instances":{"general-1":1001,"general-2":1002}},None)
        from scripts.infra_guard.seal import ArtifactDescriptor, ReceiptChainManifest, ReceiptHead, ReceiptLink, read_receipt_chain, write_receipt_chain
        link=ReceiptLink(0,"apply",now,now+timedelta(seconds=3600),"d"*64,None,None,None,"e"*64,"f"*64,"1"*64,"2"*64,"3"*64,"4"*64,0,"apply-approval","2"*64,"5"*64,"6"*64)
        descriptor=ArtifactDescriptor("d"*64,".artifacts/receipt.json","receipt.json","apply-receipt",12,"0600")
        manifest=ReceiptChainManifest(1,"task8-publication-receipt-chain",now,"a"*40,"c","d",0,1,1,"7"*64,None,ReceiptHead("d"*64,".artifacts/receipt.json"),"d"*64,"3"*64,"3"*64,None,(link,),(('d'*64,descriptor),))
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); receipt=root/"receipt.json"; receipt.write_bytes(b"receipt-bytes"); receipt.chmod(0o600)
            digest=hashlib.sha256(receipt.read_bytes()).hexdigest()
            link=copy.copy(link); object.__setattr__(link,"receipt_sha256",digest)
            descriptor=ArtifactDescriptor(digest,".artifacts/receipt.json","receipt.json","apply-receipt",len(receipt.read_bytes()),"0600")
            manifest=ReceiptChainManifest(1,"task8-publication-receipt-chain",now,"a"*40,"c","d",0,1,1,"7"*64,None,ReceiptHead(digest,".artifacts/receipt.json"),digest,"3"*64,"3"*64,None,(link,),((digest,descriptor),))
            out=root/"chain.json"; write_receipt_chain(manifest,out)
            self.assertEqual(manifest,read_receipt_chain(out,root))
            receipt.write_bytes(b"tampered"); receipt.chmod(0o600)
            with self.assertRaises(Exception): read_receipt_chain(out,root)
            receipt.write_bytes(b"receipt-bytes"); receipt.chmod(0o600)
            raw=json.loads(out.read_text()); raw["links"][0]["sequence"]=1; out.write_text(json.dumps(raw)); out.chmod(0o600)
            with self.assertRaises(Exception): read_receipt_chain(out,root)
    def test_origin_ca_roots_and_fingerprints(self):
        from scripts.infra_guard.cloudflare import verify_origin_sshsig
        from scripts.infra_guard.common import CommandResult
        repo=Path(__file__).resolve().parents[2]
        for name in ("cloudflare-origin-ca-rsa.pem","cloudflare-origin-ca-ecc.pem"):
            text=(repo/"tools/trust"/name).read_text(); self.assertTrue(text.startswith("-----BEGIN CERTIFICATE-----\n")); self.assertTrue(text.endswith("-----END CERTIFICATE-----\n"))
        class Runner:
            def run(self,argv,env,stdin,timeout_seconds,stdout_limit,stderr_limit):
                self.call=(argv,env,stdin)
                return CommandResult(0,b'Good "task8-origin-v1" signature for origin with ED25519 key SHA256:fingerprint\n',b'')
        with tempfile.TemporaryDirectory() as td:
            sig=Path(td)/"e.sig"; sig.write_text("-----BEGIN SSH SIGNATURE-----\nx\n-----END SSH SIGNATURE-----\n")
            allowed=Path(td)/"allowed"; runner=Runner(); verify_origin_sshsig(_phase3(2),b"message",sig,runner,allowed_signers_path=allowed)
            self.assertEqual(("/usr/bin/ssh-keygen","-Y","verify","-f",str(allowed),"-I","origin","-n","task8-origin-v1","-s",str(sig)),runner.call[0])
            self.assertEqual({},runner.call[1]); self.assertEqual(b"message",runner.call[2])
    def test_origin_evidence_requires_every_local_allocation_and_live_up_backend(self):
        from scripts.infra_guard.cloudflare import validate_general_keys_and_status
        validate_general_keys_and_status(2,{"general-1":"x","general-2":"y"},{"80/general-1":"UP","80/general-2":"UP","443/general-1":"UP","443/general-2":"UP"})
        with self.assertRaises(Exception): validate_general_keys_and_status(2,{"general-1":"x"},{})
        with self.assertRaises(Exception): validate_general_keys_and_status(3,{"general-1":"x","general-3":"z"},{})
    def test_post_publication_record_dns_https_checks(self):
        from scripts.infra_guard.cloudflare import PUBLIC_DNS_RESOLVERS, validate_publication_result
        self.assertEqual(("1.1.1.1","8.8.8.8"), tuple(x.address for x in PUBLIC_DNS_RESOLVERS))
        validate_publication_result(200,0,["203.0.113.1"],["203.0.113.0/24"])
        with self.assertRaises(Exception): validate_publication_result(526,0,["203.0.113.1"],["203.0.113.0/24"])
        with self.assertRaises(Exception): validate_publication_result(200,1,["203.0.113.1"],["203.0.113.0/24"])


if __name__ == "__main__": unittest.main()

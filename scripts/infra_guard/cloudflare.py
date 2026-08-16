from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Final, Literal
from urllib.parse import urlsplit

from .common import ApiRequest, GateError, GATE_LIMITS, Runner, Transport, canonical_json, request_json
from .linode import LinodeFacts
from .plan import PlanFacts


@dataclass(frozen=True)
class PublicDnsResolver:
    key:Literal["cloudflare-public-dns","google-public-dns"]
    operator:Literal["Cloudflare","Google"]
    address:Literal["1.1.1.1","8.8.8.8"]
    port:Literal[53]
PUBLIC_DNS_RESOLVERS:Final[tuple[PublicDnsResolver,PublicDnsResolver]]=(
    PublicDnsResolver("cloudflare-public-dns","Cloudflare","1.1.1.1",53),
    PublicDnsResolver("google-public-dns","Google","8.8.8.8",53),
)

FrozenValue=str|int|float|bool|None|tuple[str|int|float|bool|None,...]|tuple["FrozenApiObject",...]
@dataclass(frozen=True)
class FrozenApiObject: fields:tuple[tuple[str,FrozenValue],...]
@dataclass(frozen=True)
class CloudflareFacts:
    token_id:str; zones:tuple[FrozenApiObject,...]; dns_records:tuple[FrozenApiObject,...]
    zone_settings:tuple[FrozenApiObject,...]; page_rules:tuple[FrozenApiObject,...]
    config_rules:tuple[FrozenApiObject,...]; cots_entries:tuple[FrozenApiObject,...]
    request_traces:tuple[FrozenApiObject,...]; ipv4_ranges:tuple[str,...]; ipv6_ranges:tuple[str,...]


_HEX32=re.compile(r"^[0-9a-f]{32}$")
_HOST=re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_TRUST={"public","cloudflare-origin-ca-rsa","cloudflare-origin-ca-ecc"}


def hostname_in_zone(hostname:str,zone:str)->bool: return hostname==zone or hostname.endswith("."+zone)


def validate_manifest(value:dict[str,object])->dict[str,object]:
    if set(value)!={"schema_version","account_id","records"} or value.get("schema_version")!=1 or not _HEX32.fullmatch(str(value.get("account_id",""))):
        raise GateError("manifest top-level schema invalid")
    records=value["records"]
    if not isinstance(records,dict) or len(records)>GATE_LIMITS["DNS_RECORD_MAX"]: raise GateError("manifest records invalid")
    hosts=set(); urls=set()
    for key,row in records.items():
        if not isinstance(key,str) or not key or not isinstance(row,dict) or set(row)!={"zone_id","hostname","readiness_url","origin_trust"}: raise GateError("record schema invalid")
        host=row["hostname"]; url=row["readiness_url"]
        if not isinstance(host,str) or not host.isascii() or host.endswith(".") or not _HOST.fullmatch(host): raise GateError("hostname invalid")
        try: ipaddress.ip_address(host); raise GateError("IP literal hostname rejected")
        except ValueError: pass
        parsed=urlsplit(str(url))
        if parsed.scheme!="https" or parsed.hostname!=host or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.port not in (None,443) or not parsed.path.startswith("/"):
            raise GateError("readiness URL invalid")
        if not _HEX32.fullmatch(str(row["zone_id"])) or row["origin_trust"] not in _TRUST or host in hosts or url in urls: raise GateError("record identity invalid")
        hosts.add(host); urls.add(url)
    return value


def _envelope(value:dict, *, exact:set[str]) -> object:
    if set(value) not in (exact,exact|{"messages"}) or value.get("messages",[])!=[] or value.get("success") is not True or value.get("errors")!=[]: raise GateError("Cloudflare envelope invalid")
    return value.get("result")


def validate_zone_ssl(zone:dict,setting:dict,account_id:str)->None:
    if zone.get("status")!="active" or not isinstance(zone.get("account"),dict) or zone["account"].get("id")!=account_id or not isinstance(zone.get("name"),str): raise GateError("zone identity invalid")
    if set(setting)!={"id","value"} or setting!={"id":"ssl","value":"strict"}: raise GateError("zone SSL must be strict")


def parse_page_rules(value:dict)->tuple[FrozenApiObject,...]:
    result=_envelope(value,exact={"success","errors","result"})
    if not isinstance(result,list): raise GateError("Page Rules result must be complete array")
    out=[]
    for row in result:
        if not isinstance(row,dict) or row.get("status") not in {"active","disabled"} or not isinstance(row.get("actions"),list): raise GateError("Page Rule schema/status invalid")
        if row["status"]=="active":
            for action in row["actions"]:
                if not isinstance(action,dict): raise GateError("Page Rule action invalid")
                if action.get("id")=="ssl" and action.get("value")!="strict": raise GateError("active Page Rule weakens SSL")
        out.append(FrozenApiObject(tuple(sorted((str(k),_freeze(v)) for k,v in row.items()))))
    return tuple(out)


def validate_config_rules(entrypoints:list[dict])->None:
    matches=[x for x in entrypoints if x.get("phase")=="http_config_settings"]
    if len(matches)>1: raise GateError("multiple config-rule entrypoints")
    for entry in matches:
        if entry.get("status") not in {"active","disabled"} or not isinstance(entry.get("rules"),list): raise GateError("config rules malformed")
        for rule in entry["rules"]:
            if not isinstance(rule,dict) or type(rule.get("enabled")) is not bool: raise GateError("config rule malformed")
            settings=rule.get("action_parameters",{}).get("settings",{})
            if not isinstance(settings,dict): raise GateError("opaque config settings")
            if rule["enabled"] and "ssl" in settings and settings["ssl"]!="strict": raise GateError("enabled config rule weakens SSL")


def validate_cots(entries:list[dict])->None:
    if entries: raise GateError("custom origin trust store must be empty")


def validate_trace(steps:list[dict],required_ids:set[str])->tuple[str,...]:
    ids=[]
    for step in steps:
        if not isinstance(step,dict) or not isinstance(step.get("id"),str) or step["id"] in ids: raise GateError("trace is opaque or duplicate")
        ids.append(step["id"])
    if not required_ids.issubset(ids): raise GateError("trace misses relevant rule")
    return tuple(ids)


def _freeze(value):
    if isinstance(value,dict): return FrozenApiObject(tuple(sorted((str(k),_freeze(v)) for k,v in value.items())))
    if isinstance(value,list): return tuple(_freeze(x) for x in value)
    if type(value) in {str,int,float,bool,type(None)}: return value
    raise GateError("unsupported API value")


def collect_cloudflare(transport:Transport,reader_token:str,manifest:dict[str,object])->CloudflareFacts:
    validate_manifest(manifest)
    headers=(("Authorization",f"Bearer {reader_token}"),("Accept","application/json"))
    def get(path,query=()):
        _,value=request_json(transport,ApiRequest("GET","https://api.cloudflare.com",path,query,headers,None),expected_status={200})
        return value
    verify=get("/client/v4/user/tokens/verify")
    result=_envelope(verify,exact={"success","errors","result"})
    if not isinstance(result,dict) or result.get("status")!="active" or not isinstance(result.get("id"),str) or not result["id"]: raise GateError("reader token inactive")
    ips=get("/client/v4/ips")
    if not isinstance(ips,dict): raise GateError("Cloudflare IP envelope malformed")
    ipresult=_envelope(ips,exact=set(ips)) if set(ips) in ({"success","errors","result"},{"success","errors","messages","result"}) else (_ for _ in ()).throw(GateError("Cloudflare IP envelope malformed"))
    if not isinstance(ipresult,dict) or not isinstance(ipresult.get("ipv4_cidrs"),list) or not isinstance(ipresult.get("ipv6_cidrs"),list): raise GateError("Cloudflare IP result malformed")
    zones=[]; dns=[]; settings=[]; page_rules=[]; config_rules=[]; cots=[]; traces=[]
    for key,row in manifest["records"].items():
        zone_id=row["zone_id"]
        zone_doc=get(f"/client/v4/zones/{zone_id}")
        zone=_envelope(zone_doc,exact={"success","errors","result"})
        if not isinstance(zone,dict): raise GateError("zone result malformed")
        ssl_doc=get(f"/client/v4/zones/{zone_id}/settings/ssl")
        ssl=_envelope(ssl_doc,exact={"success","errors","result"})
        if not isinstance(ssl,dict): raise GateError("SSL setting result malformed")
        validate_zone_ssl(zone,ssl,str(manifest["account_id"]))
        if not hostname_in_zone(str(row["hostname"]),str(zone["name"])): raise GateError("hostname outside zone")
        def page_dns(n:int)->tuple[list[dict],int]:
            doc=get(f"/client/v4/zones/{zone_id}/dns_records",(("page",str(n)),("per_page",str(GATE_LIMITS["CLOUDFLARE_DNS_PAGE_SIZE"]))))
            if not isinstance(doc,dict) or set(doc)!={"success","errors","result","result_info"} or doc.get("success") is not True or doc.get("errors")!=[]: raise GateError("DNS page envelope malformed")
            info=doc["result_info"]
            if not isinstance(info,dict) or set(info)!={"page","per_page","count","total_count","total_pages"} or info["page"]!=n or info["per_page"]!=GATE_LIMITS["CLOUDFLARE_DNS_PAGE_SIZE"]: raise GateError("DNS pagination metadata invalid")
            if not isinstance(doc["result"],list) or info["count"]!=len(doc["result"]): raise GateError("DNS page count mismatch")
            return doc["result"],int(info["total_pages"])
        seen=set(); n=1
        while True:
            rows,total=page_dns(n)
            for item in rows:
                if not isinstance(item,dict) or not isinstance(item.get("id"),str) or item["id"] in seen: raise GateError("DNS identity invalid")
                seen.add(item["id"]); dns.append(FrozenApiObject(tuple(sorted((str(k),_freeze(v)) for k,v in item.items()))))
            if n==total: break
            n+=1
            if n>GATE_LIMITS["API_MAX_PAGES"]: raise GateError("DNS page limit")
        page_doc=get(f"/client/v4/zones/{zone_id}/pagerules")
        parsed_pages=parse_page_rules(page_doc); page_rules.extend(parsed_pages)
        ruleset_rows=[]; cursor=None; cursors=set()
        for _ in range(GATE_LIMITS["API_MAX_PAGES"]):
            query_args=(("per_page",str(GATE_LIMITS["CLOUDFLARE_RULESETS_PAGE_SIZE"])),) if cursor is None else (("cursor",cursor),("per_page",str(GATE_LIMITS["CLOUDFLARE_RULESETS_PAGE_SIZE"])))
            rules_doc=get(f"/client/v4/zones/{zone_id}/rulesets",query_args)
            if not isinstance(rules_doc,dict) or set(rules_doc) not in ({"success","errors","result","result_info"},{"success","errors","messages","result","result_info"}) or rules_doc.get("messages",[])!=[] or rules_doc.get("success") is not True or rules_doc.get("errors")!=[] or not isinstance(rules_doc.get("result"),list): raise GateError("Rulesets envelope malformed")
            ruleset_rows.extend(rules_doc["result"])
            info=rules_doc["result_info"]
            if not isinstance(info,dict) or set(info)!={"cursors"} or not isinstance(info["cursors"],dict) or set(info["cursors"])-{"after"}: raise GateError("Rulesets cursor metadata malformed")
            after=info["cursors"].get("after")
            if after is None: break
            if not isinstance(after,str) or not after or len(after.encode())>GATE_LIMITS["API_CURSOR_BYTES"] or after in cursors: raise GateError("Rulesets cursor invalid/loop")
            cursors.add(after); cursor=after
        else: raise GateError("Rulesets page limit")
        entries=[]
        for item in ruleset_rows:
            if item.get("phase")=="http_config_settings":
                detail=get(f"/client/v4/zones/{zone_id}/rulesets/{item['id']}")
                entry=_envelope(detail,exact={"success","errors","result"})
                if not isinstance(entry,dict): raise GateError("Ruleset detail malformed")
                entries.append(entry)
        validate_config_rules(entries)
        config_rules.extend(FrozenApiObject(tuple(sorted((str(k),_freeze(v)) for k,v in x.items()))) for x in entries)
        cots_rows=[]; expected_total=None
        for page_number in range(1,GATE_LIMITS["API_MAX_PAGES"]+1):
            cots_doc=get(f"/client/v4/zones/{zone_id}/acm/custom_trust_store",(("page",str(page_number)),("per_page",str(GATE_LIMITS["CLOUDFLARE_COTS_PAGE_SIZE"]))))
            if not isinstance(cots_doc,dict) or set(cots_doc) not in ({"success","errors","result","result_info"},{"success","errors","messages","result","result_info"}) or cots_doc.get("messages",[])!=[] or cots_doc.get("success") is not True or cots_doc.get("errors")!=[] or not isinstance(cots_doc.get("result"),list): raise GateError("COTS envelope malformed")
            info=cots_doc["result_info"]
            if not isinstance(info,dict) or set(info)!={"page","per_page","count","total_count","total_pages"} or info["page"]!=page_number or info["per_page"]!=GATE_LIMITS["CLOUDFLARE_COTS_PAGE_SIZE"] or info["count"]!=len(cots_doc["result"]): raise GateError("COTS pagination invalid")
            expected_total=info["total_count"] if expected_total is None else expected_total
            if info["total_count"]!=expected_total: raise GateError("COTS total changed")
            cots_rows.extend(cots_doc["result"])
            if page_number==info["total_pages"]: break
        else: raise GateError("COTS page limit")
        if len(cots_rows)!=expected_total: raise GateError("COTS total mismatch")
        validate_cots(cots_rows)
        body=canonical_json({"method":"GET","skip_response":True,"url":row["readiness_url"]})
        _,trace_doc=request_json(transport,ApiRequest("POST","https://api.cloudflare.com",f"/client/v4/accounts/{manifest['account_id']}/request-tracer/trace",(),headers,body),expected_status={200})
        trace_result=_envelope(trace_doc,exact={"success","errors","result"})
        if not isinstance(trace_result,dict) or not isinstance(trace_result.get("steps"),list): raise GateError("trace result malformed")
        required={str(dict(x.fields).get("id")) for x in (*parsed_pages,*config_rules) if dict(x.fields).get("id") is not None}
        validate_trace(trace_result["steps"],required)
        traces.append(FrozenApiObject(tuple(sorted((str(k),_freeze(v)) for k,v in trace_result.items()))))
        zones.append(FrozenApiObject(tuple(sorted((str(k),_freeze(v)) for k,v in zone.items())))); settings.append(FrozenApiObject(tuple(sorted((str(k),_freeze(v)) for k,v in ssl.items()))))
    return CloudflareFacts(result["id"],tuple(zones),tuple(dns),tuple(settings),tuple(page_rules),tuple(config_rules),tuple(cots),tuple(traces),tuple(ipresult["ipv4_cidrs"]),tuple(ipresult["ipv6_cidrs"]))


def validate_cloudflare(facts:CloudflareFacts,manifest:dict[str,object],plan:PlanFacts)->dict[str,object]:
    validate_manifest(manifest)
    if not facts.token_id: raise GateError("reader token identity missing")
    if not facts.ipv4_ranges or not facts.ipv6_ranges: raise GateError("Cloudflare IP families incomplete")
    try:
        for value in facts.ipv4_ranges:
            if ipaddress.ip_network(value).version!=4: raise GateError("invalid Cloudflare IPv4 range")
        for value in facts.ipv6_ranges:
            if ipaddress.ip_network(value).version!=6: raise GateError("invalid Cloudflare IPv6 range")
    except ValueError as exc: raise GateError("invalid Cloudflare range") from exc
    records=manifest["records"]
    if records and (len(facts.zones)!=len(records) or len(facts.zone_settings)!=len(records) or len(facts.request_traces)!=len(records)):
        raise GateError("Cloudflare zone capability inventory incomplete")
    return {"token_id":facts.token_id,"ipv4_ranges":facts.ipv4_ranges,"ipv6_ranges":facts.ipv6_ranges}


def _general_keys(n:int)->tuple[str,...]:
    if type(n) is not int or not GATE_LIMITS["PHASE3_GENERAL_MIN"]<=n<=GATE_LIMITS["PHASE3_GENERAL_MAX"]: raise GateError("general count out of bounds")
    return tuple(f"general-{i}" for i in range(1,n+1))


def validate_general_keys_and_status(n:int,allocations:dict,statuses:dict)->None:
    keys=_general_keys(n)
    if tuple(sorted(allocations))!=keys: raise GateError("allocation keys must be contiguous")
    expected={f"{port}/{key}" for port in (80,443) for key in keys}
    if set(statuses)!=expected or any(v!="UP" for v in statuses.values()): raise GateError("every exact backend must be UP")


def validate_phase3_policy(value:dict[str,object],state:dict[str,object],linode:LinodeFacts)->dict[str,object]:
    required={"schema_version","cluster","deployment","general_count","signer","phase3","collector","allocations"}
    if set(value)!=required or value.get("schema_version")!=1: raise GateError("Phase 3 policy schema invalid")
    keys=_general_keys(value.get("general_count"))
    if not isinstance(value.get("allocations"),dict) or tuple(sorted(value["allocations"]))!=keys: raise GateError("Phase 3 allocation keys invalid")
    if not isinstance(state,dict) or state.get("cluster")!=value.get("cluster") or state.get("deployment")!=value.get("deployment") or state.get("general_count")!=value.get("general_count"): raise GateError("Phase 3 state identity mismatch")
    collector=value.get("collector")
    if not isinstance(collector,dict) or set(collector)!={"route","management_source_cidr","bastion_identity","strict_known_hosts_sha256","known_hosts"} or collector.get("route") not in {"management-cidr","vpn","bastion"} or not isinstance(collector.get("known_hosts"),dict) or tuple(sorted(collector["known_hosts"]))!=keys: raise GateError("known-host set invalid")
    try: ipaddress.ip_network(str(collector["management_source_cidr"]),strict=True)
    except ValueError as exc: raise GateError("management source CIDR invalid") from exc
    signer=value.get("signer")
    if not isinstance(signer,dict) or set(signer)!={"principal","key_id","public_key_fingerprint","allowed_signer"} or not all(isinstance(signer.get(x),str) and signer[x] for x in signer) or "namespaces=\"task8-origin-v1\"" not in signer["allowed_signer"] or "ssh-ed25519" not in signer["allowed_signer"] or "\n" in signer["allowed_signer"] or not signer["allowed_signer"].startswith(signer["principal"]+" "): raise GateError("allowed signer invalid")
    phase3=value.get("phase3")
    if not isinstance(phase3,dict) or set(phase3)!={"deployment_sha256","job_id","task_group","task_name","job_version","task_config_sha256"} or phase3.get("job_version")!=1: raise GateError("Phase 3 deployment schema invalid")
    instances=state.get("instances")
    if not isinstance(instances,dict) or tuple(sorted(instances))!=keys: raise GateError("state instance map invalid")
    live_by_id={x.id:x for x in linode.instances} if linode is not None else {}
    for key in keys:
        known=collector["known_hosts"][key]; allocation=value["allocations"][key]
        known_keys={"map_key","instance_id","instance_label","management_address","host_key_algorithm","host_key_fingerprint"}
        alloc_keys={"map_key","instance_id","instance_label","nomad_client_id","allocation_id","source_allocation_id","job_id","task_group","task_name","job_version","task_config_sha256","backend_address","ingress_bind_ip","ingress_bind_port","ssh_host_key_fingerprint","listener_backends"}
        if not isinstance(known,dict) or set(known)!=known_keys or not isinstance(allocation,dict) or set(allocation)!=alloc_keys: raise GateError("Phase 3 nested schema invalid")
        if known["map_key"]!=key or allocation["map_key"]!=key or known["instance_id"]!=instances[key] or allocation["instance_id"]!=known["instance_id"] or allocation["instance_label"]!=known["instance_label"]: raise GateError("Phase 3 instance cross-link mismatch")
        if known["host_key_algorithm"]!="ssh-ed25519" or allocation["ssh_host_key_fingerprint"]!=known["host_key_fingerprint"]: raise GateError("Phase 3 host key mismatch")
        if allocation["allocation_id"]!=allocation["source_allocation_id"] or any(allocation[name]!=phase3[name] for name in ("job_id","task_group","task_name","job_version","task_config_sha256")): raise GateError("Phase 3 allocation provenance mismatch")
        if allocation["backend_address"]!=allocation["ingress_bind_ip"] or allocation["ingress_bind_port"]!=443: raise GateError("Phase 3 bind mismatch")
        listeners=allocation["listener_backends"]
        if not isinstance(listeners,dict) or set(listeners)!={"80","443"}: raise GateError("listener set invalid")
        for port in (80,443):
            listener=listeners[str(port)]
            if not isinstance(listener,dict) or set(listener)!={"nodebalancer_id","config_id","node_id","listener_port","backend_address","subnet_id","mode"} or listener["listener_port"]!=port or listener["backend_address"]!=f'{allocation["backend_address"]}:{port}' or listener["mode"]!="accept": raise GateError("listener cross-link invalid")
        if live_by_id and (known["instance_id"] not in live_by_id or live_by_id[known["instance_id"]].label!=known["instance_label"]): raise GateError("Phase 3 live instance mismatch")
    return value


def verify_origin_sshsig(policy:dict[str,object],message:bytes,signature:Path,runner:Runner,*,allowed_signers_path:Path|None=None)->dict[str,object]:
    signer=policy.get("signer",{}); principal=signer.get("principal"); fingerprint=signer.get("public_key_fingerprint")
    expected=f'Good "task8-origin-v1" signature for {principal} with ED25519 key {fingerprint}\n'.encode()
    raw=signature.read_bytes()
    if len(raw)>GATE_LIMITS["SSHSIG_BYTES"] or not raw.startswith(b"-----BEGIN SSH SIGNATURE-----\n") or not raw.endswith(b"-----END SSH SIGNATURE-----\n"): raise GateError("SSHSIG armor invalid")
    fd=None
    if allowed_signers_path is None:
        fd,name=tempfile.mkstemp(prefix="task8-allowed-signers-"); allowed_signers_path=Path(name)
    else:
        fd=os.open(allowed_signers_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        os.write(fd,(str(signer["allowed_signer"])+"\n").encode()); os.fsync(fd)
    finally: os.close(fd)
    argv=("/usr/bin/ssh-keygen","-Y","verify","-f",str(allowed_signers_path),"-I",str(principal),"-n","task8-origin-v1","-s",str(signature))
    try: result=runner.run(argv,{},message,GATE_LIMITS["SUBPROCESS_SHORT_SECONDS"],GATE_LIMITS["COMMAND_DIAGNOSTIC_BYTES"],GATE_LIMITS["COMMAND_DIAGNOSTIC_BYTES"])
    finally:
        try: allowed_signers_path.unlink()
        except FileNotFoundError: pass
    if result.returncode!=0 or result.stderr or result.stdout!=expected: raise GateError("SSHSIG verification failed")
    return {"principal":principal,"fingerprint":fingerprint,"signature_sha256":hashlib.sha256(raw).hexdigest()}


def validate_evidence_freshness(generated_at:datetime,probe_times:list[datetime],now:datetime)->None:
    for stamp in [generated_at,*probe_times]:
        if stamp>now or now-stamp>timedelta(seconds=GATE_LIMITS["PHASE3_EVIDENCE_TTL_SECONDS"]): raise GateError("origin evidence is stale/future")


def validate_origin_evidence(value:dict[str,object],policy:dict[str,object],manifest:dict[str,object],plan:PlanFacts,linode:LinodeFacts,now:datetime)->dict[str,object]:
    required={"schema_version","producer","phase3_policy_sha256","cluster","deployment","general_count","manifest_sha256","url_hashes","url_set_sha256","origin_ipv4","nodebalancer_id","phase3_deployment_sha256","generated_at","collector","allocations","nodebalancer"}
    if set(value)!=required or value.get("schema_version")!=1 or value.get("producer")!="phase3-ssh-origin-readiness-v1": raise GateError("origin evidence schema invalid")
    generated=datetime.fromisoformat(str(value["generated_at"]).replace("Z","+00:00")); validate_evidence_freshness(generated,[],now)
    if value.get("phase3_policy_sha256")!=hashlib.sha256(canonical_json(policy)).hexdigest(): raise GateError("policy hash mismatch")
    if value.get("manifest_sha256")!=hashlib.sha256(canonical_json(manifest)).hexdigest(): raise GateError("manifest hash mismatch")
    nb=value.get("nodebalancer",{}); validate_general_keys_and_status(value.get("general_count"),value.get("allocations",{}),nb.get("nodes",{}) if isinstance(nb,dict) else {})
    return value


def validate_publication_result(status:int,redirect_count:int,addresses:list[str],cloudflare_ranges:list[str])->None:
    if not 200<=status<=299 or status in {521,525,526} or redirect_count!=0 or not addresses: raise GateError("HTTPS publication check failed")
    nets=[ipaddress.ip_network(x) for x in cloudflare_ranges]
    for address in addresses:
        ip=ipaddress.ip_address(address)
        if not any(ip in net for net in nets): raise GateError("DNS answer outside Cloudflare ranges")

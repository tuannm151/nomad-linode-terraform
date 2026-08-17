from __future__ import annotations

import hashlib
import http.client
import http.server
import errno
import json
import os
import platform
import re
import shutil
import socket
import stat
import subprocess
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, Mapping, Sequence
from urllib.parse import parse_qsl, urlsplit

from .common import (GATE_LIMITS, GateError, TRACKED_TERRAFORM_SOURCES,
    canonical_json, sha256_file)


@dataclass(frozen=True)
class PlanFacts:
    intent:Literal["bootstrap","outputs-only","dns-publish","edge-replace"]
    effect:Literal["mutating","already-current"]
    managed_addresses:tuple[str,...]; changed_addresses:tuple[str,...]; output_names:tuple[str,...]
    plan_json_sha256:str; provider_computed_unknowns_sha256:str
    dependency_unknowns_sha256:str; output_unknowns_sha256:str
    normal_drift_structural_sha256:str|None; normal_drift_volatile_sha256:str|None


@dataclass(frozen=True)
class UnknownContract:
    terraform_lockfile_sha256:str; provider_schema_projection_sha256:str
    configuration_dependency_graph_sha256:str; reviewed_plan_shape_contract_sha256:str
    action_projections:tuple[tuple[str,str,str,str,tuple[str,...],str|None],...]
    noop_projections:tuple[tuple[str,str,str],...]
    provider_computed_pointers:tuple[tuple[str,str],...]
    dependency_pointer_edges:tuple[tuple[str,str,str,str],...]
    output_pointer_producer_sets:tuple[tuple[str,str,tuple[tuple[str,str],...]],...]
    endpoint_multisets:tuple[tuple[str,tuple[tuple[str,str,str,int],...]],...]
    endpoint_header_projections:tuple[tuple[str,str,str,str,tuple[tuple[str,str],...]],...]
    endpoint_partial_orders:tuple[tuple[str,str,str],...]
    shape_projections:tuple[tuple[str,object],...]=()


REVIEWED_PLAN_SHAPE_CONTRACT_V1:Final[bytes]=b"UNREVIEWED"
OUTPUTS=("ansible_inventory","cluster","dns_records","firewall_ids","nodebalancer","nodes","placement_group_ids")


def expected_managed_addresses(general_count:int, dns_keys:tuple[str,...]=()) -> tuple[str,...]:
    if type(general_count) is not int or not 2 <= general_count <= 5:
        raise GateError("general_count outside reviewed contiguous range")
    if tuple(sorted(set(dns_keys))) != dns_keys or any(not isinstance(key,str) or not key for key in dns_keys):
        raise GateError("DNS keys must be unique, nonempty and sorted")
    fixed = [
        "module.fabric.linode_vpc.main",
        "module.fabric.linode_vpc_subnet.client",
        "module.fabric.linode_vpc_subnet.server",
        'module.firewalls.linode_firewall.role["general"]',
        'module.firewalls.linode_firewall.role["server"]',
        'module.firewalls.linode_firewall.role["worker"]',
        "module.server_pool.linode_placement_group.server",
        *[f'module.server_pool.linode_instance.server["server-{i}"]' for i in range(1,4)],
        *[f'module.server_pool.linode_volume.server_data["server-{i}"]' for i in range(1,4)],
        'module.client_pools["general"].linode_placement_group.pool',
        'module.client_pools["worker"].linode_placement_group.pool',
        *[f'module.client_pools["general"].linode_instance.client["general-{i}"]'
          for i in range(1,general_count+1)],
        'module.edge["production"].linode_firewall.edge',
        'module.edge["production"].linode_nodebalancer.ingress',
        'module.edge["production"].linode_nodebalancer_config.listener["80"]',
        'module.edge["production"].linode_nodebalancer_config.listener["443"]',
        *[f'module.edge["production"].linode_nodebalancer_node.backend["{port}/general-{i}"]'
          for port in (80,443) for i in range(1,general_count+1)],
        *[f'module.edge["production"].cloudflare_dns_record.ingress[{json.dumps(key)}]'
          for key in dns_keys],
    ]
    result=tuple(sorted(fixed))
    expected=19+3*general_count+len(dns_keys)
    if len(result)!=expected or len(set(result))!=expected:
        raise GateError("reviewed managed-address formula violated")
    return result


def _true_pointers(value:object,prefix:str="") -> tuple[str,...]:
    found=[]
    if value is True:
        found.append(prefix or "/")
    elif isinstance(value,dict):
        for key,child in sorted(value.items()):
            escaped=str(key).replace("~","~0").replace("/","~1")
            found.extend(_true_pointers(child,f"{prefix}/{escaped}"))
    elif isinstance(value,list):
        for index,child in enumerate(value): found.extend(_true_pointers(child,f"{prefix}/{index}"))
    elif value not in (False,None):
        raise GateError("after_unknown masks must contain only containers/booleans")
    return tuple(found)


def _configuration_resources(root:object) -> dict[str,dict[str,object]]:
    out={}
    def walk(module:object)->None:
        if not isinstance(module,dict): return
        for row in module.get("resources",[]) or []:
            if isinstance(row,dict) and isinstance(row.get("address"),str): out[row["address"]]=row
        calls=module.get("module_calls",{}) or {}
        if isinstance(calls,dict):
            for call in calls.values():
                if isinstance(call,dict): walk(call.get("module"))
    if isinstance(root,dict): walk(root.get("root_module"))
    return out


def _configuration_outputs(configuration:object) -> dict[str,tuple[str,...]]:
    if not isinstance(configuration,dict): return {}
    root=configuration.get("root_module")
    if not isinstance(root,dict): return {}
    outputs=root.get("outputs",{})
    if not isinstance(outputs,dict): return {}
    result={}
    for name,row in outputs.items():
        expression=row.get("expression",{}) if isinstance(row,dict) else {}
        refs=expression.get("references",[]) if isinstance(expression,dict) else []
        if not isinstance(refs,list) or any(not isinstance(ref,str) for ref in refs):
            raise GateError("configuration output references malformed")
        result[str(name)]=tuple(sorted(set(refs)))
    return result


def _expression_references(resource:dict[str,object],pointer:str)->tuple[str,...]:
    segment=pointer.lstrip("/").split("/",1)[0].replace("~1","/").replace("~0","~")
    expressions=resource.get("expressions",{})
    if not isinstance(expressions,dict): return ()
    row=expressions.get(segment)
    if not isinstance(row,dict): return ()
    refs=row.get("references",[])
    if not isinstance(refs,list) or any(not isinstance(ref,str) for ref in refs):
        raise GateError("configuration references malformed")
    return tuple(sorted(set(refs)))


_VOLATILE_LEAVES={"/status","/node_status","/transfer"}


def _diff_pointers(before:object,after:object,prefix:str="") -> tuple[str,...]:
    if type(before) is not type(after): return (prefix or "/",)
    if isinstance(before,dict):
        pointers=[]
        for key in sorted(set(before)|set(after)):
            child=f'{prefix}/{str(key).replace("~","~0").replace("/","~1")}'
            if key not in before or key not in after: pointers.append(child)
            else: pointers.extend(_diff_pointers(before[key],after[key],child))
        return tuple(pointers)
    if isinstance(before,list):
        if len(before)!=len(after): return (prefix or "/",)
        pointers=[]
        for index,(left,right) in enumerate(zip(before,after)):
            pointers.extend(_diff_pointers(left,right,f"{prefix}/{index}"))
        return tuple(pointers)
    return () if before==after else (prefix or "/",)


def project_reviewed_plan_shape(plan:dict[str,object],shape:str)->dict[str,object]:
    if not re.fullmatch(r"(?:bootstrap|populated-noop|dns-publish|edge-replace)-(?:2|5)",shape):
        raise GateError("reviewed shape name invalid")
    if any(plan.get(k)!=v for k,v in {"format_version":"1.2","terraform_version":"1.15.5","complete":True,"errored":False}.items()):
        raise GateError("reviewed shape plan incomplete")
    changes=plan.get("resource_changes")
    if not isinstance(changes,list): raise GateError("reviewed shape lacks resource changes")
    configuration=plan.get("configuration",{})
    config_resources=_configuration_resources(configuration)
    actions=[]; noops=[]; provider_unknowns=[]; dependency_unknowns=[]
    for row in changes:
        if not isinstance(row,dict) or not isinstance(row.get("address"),str): raise GateError("resource change malformed")
        change=row.get("change")
        if not isinstance(change,dict) or not isinstance(change.get("actions"),list): raise GateError("resource change action malformed")
        projection=[row["address"],row.get("mode"),row.get("type"),row.get("provider_name"),change["actions"],row.get("action_reason")]
        actions.append(projection)
        if change["actions"]==["no-op"]:
            if canonical_json(change.get("before"))!=canonical_json(change.get("after")) or _true_pointers(change.get("after_unknown",{})):
                raise GateError("reviewed no-op is not complete/equal")
            noops.append([row["address"],row.get("mode"),row.get("type"),row.get("provider_name")])
        for pointer in _true_pointers(change.get("after_unknown",{})):
            refs=_expression_references(config_resources.get(row["address"],{}),pointer)
            if refs:
                dependency_unknowns.append([row["address"],pointer,list(refs)])
            else:
                provider_unknowns.append([row["address"],pointer])
    output_config=_configuration_outputs(configuration)
    output_unknowns=[]
    outputs=plan.get("output_changes",{})
    if not isinstance(outputs,dict): raise GateError("reviewed output changes malformed")
    for name,change in sorted(outputs.items()):
        if not isinstance(change,dict): raise GateError("reviewed output change malformed")
        for pointer in _true_pointers(change.get("after_unknown",{})):
            output_unknowns.append([name,pointer,list(output_config.get(name,()))])
    structural=[]; volatile=[]
    drift=plan.get("resource_drift",[]) or []
    if not isinstance(drift,list): raise GateError("reviewed resource drift malformed")
    for row in drift:
        if not isinstance(row,dict) or not isinstance(row.get("change"),dict): raise GateError("reviewed drift row malformed")
        pointers=_diff_pointers(row["change"].get("before"),row["change"].get("after"))
        target=volatile if pointers and all(any(pointer==leaf or pointer.endswith(leaf) for leaf in _VOLATILE_LEAVES) for pointer in pointers) else structural
        target.append([row.get("address"),row.get("mode"),row.get("type"),row.get("provider_name"),row["change"].get("actions"),row.get("action_reason"),list(pointers)])
    return {
        "shape":shape,"managed_count":len(changes),
        "action_projections":sorted(actions,key=lambda row:row[0]),
        "noop_projections":sorted(noops,key=lambda row:row[0]),
        "provider_computed_unknowns":sorted(provider_unknowns),
        "dependency_unknowns":sorted(dependency_unknowns),
        "output_unknowns":sorted(output_unknowns),
        "normal_drift_structural":sorted(structural,key=lambda row:str(row[0])),
        "normal_drift_volatile":sorted(volatile,key=lambda row:str(row[0])),
    }


def _hex(value:object)->str: return hashlib.sha256(canonical_json(value)).hexdigest()


def build_capture_envelope(contract:bytes,capture_attestation:dict[str,object])->dict[str,object]:
    """Build the sole reviewable first-capture payload, rejecting live/secret data."""
    try: value=json.loads(contract)
    except Exception as exc: raise GateError("capture contract is not JSON") from exc
    if canonical_json(value)!=contract: raise GateError("capture contract is not canonical")
    text=contract.decode("utf-8","strict")
    if len(contract)>GATE_LIMITS["REVIEWED_SHAPE_CANDIDATE_BYTES"]:
        raise GateError("capture contract exceeds bound")
    if re.search(r"(?i)(token|password|secret|authorization|private[_-]?key)",text):
        raise GateError("credential-shaped capture material")
    if re.search(r"127\.0\.0\.1:\d+",text): raise GateError("allocated loopback port leaked")
    if not isinstance(capture_attestation,dict) or not capture_attestation:
        raise GateError("capture attestation missing")
    return {"schema_version":1,"reviewed_shape_contract_bytes_utf8":text,
        "reviewed_shape_contract_sha256":hashlib.sha256(contract).hexdigest(),
        "capture_attestation":capture_attestation}


def render_capture_log(envelope:dict[str,object])->bytes:
    raw=canonical_json(envelope)
    if len(raw)>GATE_LIMITS["REVIEWED_SHAPE_CANDIDATE_BYTES"]: raise GateError("candidate exceeds bound")
    digest=hashlib.sha256(raw).hexdigest()
    return (f"TASK8_REVIEWED_SHAPE_CANDIDATE_BEGIN size={len(raw)} sha256={digest}\n".encode()+
            raw+b"\nTASK8_REVIEWED_SHAPE_CANDIDATE_END\n")


LOCKFILE_SHA256: Final[str] = "bb2df6ab7fbed9e3b3135c4f3555b678975246cd6783e91412c9cd95b7653d16"
PROVIDER_VERSIONS: Final[Mapping[str,str]] = {
    "registry.terraform.io/linode/linode":"4.2.0",
    "registry.terraform.io/cloudflare/cloudflare":"5.22.0",
}


def _bounded_process(argv:tuple[str,...],env:Mapping[str,str],*,cwd:Path|None=None,
        stdin:bytes|None=None,timeout:int=GATE_LIMITS["SUBPROCESS_TERRAFORM_SECONDS"],
        stdout_limit:int=GATE_LIMITS["COMMAND_DIAGNOSTIC_BYTES"])->subprocess.CompletedProcess[bytes]:
    if not argv or not Path(argv[0]).is_absolute(): raise GateError("harness command must use absolute argv[0]")
    try:
        result=subprocess.run(argv,cwd=cwd,env=dict(env),input=stdin,stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,timeout=timeout,check=False)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise GateError("harness subprocess failed or timed out") from exc
    if len(result.stdout)>stdout_limit or len(result.stderr)>GATE_LIMITS["COMMAND_DIAGNOSTIC_BYTES"]:
        raise GateError("harness subprocess diagnostic exceeds bound")
    if result.returncode:
        raise GateError("harness subprocess returned nonzero")
    return result


def _lock_archive_hashes(lock_bytes:bytes)->dict[str,set[str]]:
    try: text=lock_bytes.decode("utf-8","strict")
    except UnicodeDecodeError as exc: raise GateError("provider lock is not UTF-8") from exc
    blocks={}
    pattern=re.compile(r'provider "([^"]+)"\s*\{(.*?)\n\}',re.DOTALL)
    for provider,body in pattern.findall(text):
        hashes=set(re.findall(r'"zh:([0-9a-f]{64})"',body))
        version=re.search(r'(?m)^\s*version\s*=\s*"([^"]+)"\s*$',body)
        if provider in PROVIDER_VERSIONS:
            if version is None or version.group(1)!=PROVIDER_VERSIONS[provider] or not hashes:
                raise GateError("provider lock version/hash set invalid")
            blocks[provider]=hashes
    if set(blocks)!=set(PROVIDER_VERSIONS): raise GateError("provider lock set invalid")
    return blocks


def acquire_provider_mirror(repo:Path,terraform:Path,destination:Path,
        env:Mapping[str,str])->dict[str,object]:
    """Acquire the two lock-selected packages before entering the net namespace."""
    lock=repo/"infrastructure"/".terraform.lock.hcl"
    if sha256_file(lock)!=LOCKFILE_SHA256: raise GateError("Terraform lockfile hash changed")
    if destination.exists() or destination.is_symlink(): raise GateError("provider mirror destination must be absent")
    destination.mkdir(mode=0o700)
    argv=(str(terraform),f"-chdir={repo/'infrastructure'}","providers","mirror",
          "-platform=linux_amd64",str(destination))
    _bounded_process(argv,env,timeout=GATE_LIMITS["STATIC_PROVIDER_GATE_SECONDS"])
    admitted=_lock_archive_hashes(lock.read_bytes()); packages={}
    seen=set()
    for provider,version in PROVIDER_VERSIONS.items():
        namespace,name=provider.split("/")[-2:]
        directory=destination/"registry.terraform.io"/namespace/name
        archives=list(directory.glob(f"terraform-provider-{name}_{version}_linux_amd64.zip"))
        if len(archives)!=1: raise GateError("mirror package selection is not exact")
        archive=archives[0]
        st=archive.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_uid!=os.getuid():
            raise GateError("mirror archive identity invalid")
        digest=sha256_file(archive)
        if digest not in admitted[provider]: raise GateError("mirror archive is not lock-admitted")
        if (provider,version) in seen: raise GateError("duplicate mirror package")
        seen.add((provider,version)); packages[provider]={"version":version,"archive_sha256":digest}
    for path in destination.rglob("*"):
        st=path.lstat()
        if stat.S_ISLNK(st.st_mode): raise GateError("mirror symlink rejected")
        if stat.S_ISREG(st.st_mode): path.chmod(0o444)
    for path in sorted((p for p in destination.rglob("*") if p.is_dir()),key=lambda p:len(p.parts),reverse=True):
        path.chmod(0o555)
    destination.chmod(0o555)
    return {"terraform_lockfile_sha256":LOCKFILE_SHA256,"packages":packages}


_LINODE_TYPES=(b'{"data":[],"page":100,"pages":100,"results":0}\n')
_LINODE_REGION=(b'{"capabilities":["Placement Group"],"country":"us","id":"us-ord",'
    b'"label":"Chicago, IL, USA","monitors":{"alerts":[],"metrics":[]},'
    b'"placement_group_limits":{"maximum_linodes_per_pg":5,"maximum_pgs_per_customer":3},'
    b'"resolvers":{"ipv4":"192.0.2.53","ipv6":"2001:db8::53"},'
    b'"site_type":"core","status":"ok"}\n')
_CLOUDFLARE_IPS=(b'{"errors":[],"messages":[],"result":{"etag":"task8-fixture-v1",'
    b'"ipv4_cidrs":["203.0.113.0/24"],"ipv6_cidrs":["2001:db8::/32"],'
    b'"jdcloud_cidrs":[]},"success":true}\n')
if (len(_LINODE_TYPES),hashlib.sha256(_LINODE_TYPES).hexdigest())!=(47,"2a98260494e4b1c8ebfdc0c083a76f80d4ecf1f728ec00320fda1b32ae949cdd"):
    raise RuntimeError("Linode types fixture bytes changed")
if (len(_LINODE_REGION),hashlib.sha256(_LINODE_REGION).hexdigest())!=(303,"4193c14ec8bc210565eca15361b35e7ed098ef9269c8d8d3cd5ed6d4d79d6809"):
    raise RuntimeError("Linode region fixture bytes changed")
if (len(_CLOUDFLARE_IPS),hashlib.sha256(_CLOUDFLARE_IPS).hexdigest())!=(162,"c79bd46d9d1eb75e960f0ebecde3a187867dca6b535d133b2191fa933f6df53d"):
    raise RuntimeError("Cloudflare IP fixture bytes changed")


class LoopbackProviderLedger:
    """Strict post-drop fake provider endpoints and order-independent ledger."""
    def __init__(self)->None:
        self._lock=threading.Lock(); self._phase="unassigned"; self._rows=[]; self._errors=[]
        self._ports:dict[str,int]={}

    def bind_port(self,provider:str,port:int)->None:
        if provider not in {"linode","cloudflare"} or type(port) is not int or port<=0:
            raise GateError("fake endpoint port invalid")
        self._ports[provider]=port

    def reset(self,phase:str)->None:
        if not re.fullmatch(r"(?:bootstrap|populated-noop|dns-publish|edge-replace)-(?:2|5)|outputs-only-(?:plan|apply)",phase):
            raise GateError("ledger phase invalid")
        with self._lock: self._phase=phase; self._rows=[]; self._errors=[]

    def _record_error(self,message:str)->None:
        with self._lock: self._errors.append(message)

    def handle(self,provider:str,handler:http.server.BaseHTTPRequestHandler)->tuple[int,bytes]:
        try:
            if handler.command!="GET": raise GateError("fake endpoint method rejected")
            if handler.headers.get("Transfer-Encoding") is not None: raise GateError("fake endpoint transfer encoding rejected")
            length=handler.headers.get("Content-Length")
            if length not in (None,"0"): raise GateError("fake endpoint request body rejected")
            forbidden={"authorization","cookie","proxy-authorization"}
            for name in handler.headers:
                lower=name.lower()
                if lower in forbidden or lower.startswith("x-auth-") or any(word in lower for word in ("token","secret","credential")):
                    raise GateError("credential-shaped fake endpoint header rejected")
                values=handler.headers.get_all(name)
                if values is None or len(values)!=1 or any(ord(ch)<32 or ord(ch)>126 for ch in values[0]):
                    raise GateError("fake endpoint header multiplicity/bytes rejected")
            port=self._ports.get(provider)
            if handler.headers.get("Host")!=f"127.0.0.1:{port}": raise GateError("fake endpoint Host mismatch")
            allowed_linode={"host","accept","content-type","user-agent","accept-encoding"}
            allowed_cloudflare={"host","accept","user-agent","x-stainless-arch","x-stainless-lang",
                "x-stainless-os","x-stainless-package-version","x-stainless-retry-count",
                "x-stainless-runtime","x-stainless-runtime-version","accept-encoding"}
            names={name.lower() for name in handler.headers}
            allowed=allowed_linode if provider=="linode" else allowed_cloudflare
            if not names.issubset(allowed): raise GateError("fake endpoint header set changed")
            parsed=urlsplit(handler.path); query=tuple(sorted(parse_qsl(parsed.query,keep_blank_values=True)))
            if provider=="linode" and parsed.path=="/v4beta/linode/types" and query==(("page","100"),): body=_LINODE_TYPES
            elif provider=="linode" and parsed.path=="/v4beta/regions/us-ord" and not query: body=_LINODE_REGION
            elif provider=="cloudflare" and parsed.path=="/client/v4/ips" and not query: body=_CLOUDFLARE_IPS
            else: raise GateError("fake endpoint target rejected")
            normalized=[]
            for name in sorted(handler.headers,key=str.lower):
                value=handler.headers[name]
                if name.lower()=="host": value=f"127.0.0.1:<{provider.upper()}_PORT>"
                normalized.append((name,value))
            row={"phase":self._phase,"provider":provider,"method":"GET","path":parsed.path,
                 "query":"&".join(f"{k}={v}" for k,v in query),"headers":normalized}
            with self._lock: self._rows.append(row)
            return 200,body
        except GateError as exc:
            self._record_error(str(exc)); return 500,b'{"error":"blocked"}\n'

    def projection(self,phase:str)->tuple[tuple[str,str,str,int],...]:
        with self._lock:
            if self._errors: raise GateError("fake endpoint ledger rejected traffic")
            rows=[row for row in self._rows if row["phase"]==phase]
        counts={}
        for row in rows:
            key=(row["method"],row["path"],row["query"]); counts[key]=counts.get(key,0)+1
        return tuple((*key,count) for key,count in sorted(counts.items()))

    def header_projection(self,phase:str)->tuple[tuple[str,str,str,str,tuple[tuple[str,str],...]],...]:
        with self._lock:
            if self._errors: raise GateError("fake endpoint ledger rejected traffic")
            rows=[row for row in self._rows if row["phase"]==phase]
        return tuple(sorted((str(row["provider"]),str(row["method"]),str(row["path"]),str(row["query"]),
            tuple(tuple(pair) for pair in row["headers"])) for row in rows))

    def assert_expected(self,phase:str)->None:
        actual=self.projection(phase)
        if phase.startswith("bootstrap-"):
            expected=(("GET","/client/v4/ips","",1),("GET","/v4beta/linode/types","page=100",1),("GET","/v4beta/regions/us-ord","",1))
        else:
            expected=(("GET","/v4beta/linode/types","page=100",1),)
        if actual!=expected: raise GateError("provider endpoint multiset changed")


class _ProviderHandler(http.server.BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"; server_version=""; sys_version=""
    def version_string(self)->str: return ""
    def log_message(self,format:str,*args:object)->None: return
    def send_response(self,code:int,message:str|None=None)->None:
        self.log_request(code)
        self.send_response_only(code,message)
    def _all(self)->None:
        ledger=getattr(self.server,"task8_ledger"); provider=getattr(self.server,"task8_provider")
        if self.path=="/__task8_ready__" and self.command=="GET":
            self.send_response(204); self.send_header("Connection","close"); self.end_headers(); self.close_connection=True; return
        status,body=ledger.handle(provider,self)
        self.send_response(status); self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body))); self.send_header("Connection","close")
        self.end_headers(); self.wfile.write(body); self.close_connection=True
    do_GET=_all; do_POST=_all; do_PUT=_all; do_PATCH=_all; do_DELETE=_all; do_HEAD=_all; do_OPTIONS=_all


def _start_provider_server(provider:str,ledger:LoopbackProviderLedger)->tuple[http.server.ThreadingHTTPServer,threading.Thread]:
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),_ProviderHandler)
    server.daemon_threads=True; server.task8_ledger=ledger; server.task8_provider=provider
    port=int(server.server_address[1]); ledger.bind_port(provider,port)
    thread=threading.Thread(target=server.serve_forever,name=f"task8-{provider}-fixture",daemon=True); thread.start()
    connection=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
    try:
        connection.request("GET","/__task8_ready__")
        response=connection.getresponse(); response.read()
        if response.status!=204: raise GateError("fake endpoint readiness failed")
    finally: connection.close()
    return server,thread


def _planned_resources(root:object)->list[dict[str,object]]:
    rows=[]
    def walk(module:object)->None:
        if not isinstance(module,dict): return
        resources=module.get("resources",[]) or []
        if not isinstance(resources,list): raise GateError("planned resource collection malformed")
        for row in resources:
            if not isinstance(row,dict): raise GateError("planned resource row malformed")
            rows.append(row)
        children=module.get("child_modules",[]) or []
        if not isinstance(children,list): raise GateError("planned child-module collection malformed")
        for child in children: walk(child)
    if not isinstance(root,dict): raise GateError("planned values root module missing")
    walk(root)
    return rows


def _resource_number(address:str)->int:
    if address=="module.fabric.linode_vpc.main": return 100
    if address.endswith("linode_vpc_subnet.client"): return 700
    if address.endswith("linode_vpc_subnet.server"): return 701
    firewall={"server":201,"general":202,"worker":203}
    for key,value in firewall.items():
        if address.endswith(f'linode_firewall.role["{key}"]'): return value
    if address.endswith("linode_firewall.edge"): return 204
    if address.endswith("linode_placement_group.server"): return 301
    if 'module.client_pools["general"]' in address and address.endswith("linode_placement_group.pool"): return 302
    if 'module.client_pools["worker"]' in address and address.endswith("linode_placement_group.pool"): return 303
    match=re.search(r'linode_instance\.server\["server-(\d+)"\]',address)
    if match: return 1000+int(match.group(1))
    match=re.search(r'linode_volume\.server_data\["server-(\d+)"\]',address)
    if match: return 3000+int(match.group(1))
    match=re.search(r'linode_instance\.client\["general-(\d+)"\]',address)
    if match: return 2000+int(match.group(1))
    if address.endswith("linode_nodebalancer.ingress"): return 500
    match=re.search(r'linode_nodebalancer_config\.listener\["(80|443)"\]',address)
    if match: return 580 if match.group(1)=="80" else 5443
    match=re.search(r'linode_nodebalancer_node\.backend\["(80|443)/general-(\d+)"\]',address)
    if match: return int(match.group(2))*10000+(580 if match.group(1)=="80" else 5443)
    if "cloudflare_dns_record.ingress" in address: return int("2"*16)
    digest=hashlib.sha256(address.encode()).digest()
    return 100000+int.from_bytes(digest[:4],"big")%800000000


def _cty_kind(type_spec:object)->str:
    if isinstance(type_spec,str): return type_spec
    if isinstance(type_spec,list) and type_spec and isinstance(type_spec[0],str): return type_spec[0]
    return "dynamic"


def _schema_type(provider_schema:dict[str,object],provider:str,mode:str,resource_type:str,path:tuple[str,...])->object:
    schemas=provider_schema.get("provider_schemas")
    if not isinstance(schemas,dict) or provider not in schemas or not isinstance(schemas[provider],dict): return "dynamic"
    category="data_source_schemas" if mode=="data" else "resource_schemas"
    table=schemas[provider].get(category)
    if not isinstance(table,dict) or resource_type not in table or not isinstance(table[resource_type],dict): return "dynamic"
    block=table[resource_type].get("block")
    current_type:object="dynamic"
    for index,segment in enumerate(path):
        if isinstance(block,dict):
            attrs=block.get("attributes",{})
            nested=block.get("block_types",{})
            if isinstance(attrs,dict) and segment in attrs and isinstance(attrs[segment],dict):
                current_type=attrs[segment].get("type","dynamic"); block=None
            elif isinstance(nested,dict) and segment in nested and isinstance(nested[segment],dict):
                child=nested[segment]; block=child.get("block"); current_type=[child.get("nesting_mode","list"),"dynamic"]
            else: return "dynamic"
        elif isinstance(current_type,list) and len(current_type)>1:
            kind=current_type[0]; element=current_type[1]
            if kind=="object" and isinstance(element,dict): current_type=element.get(segment,"dynamic")
            elif kind in {"list","set","map","tuple"}: current_type=element
            else: return "dynamic"
        if index==len(path)-1: return current_type
    return current_type


def _dependency_number(address:str,path:tuple[str,...])->int|None:
    name=path[-1] if path else ""
    if name=="vpc_id": return 100
    if name=="subnet_id": return 701 if "server" in address and "nodebalancer" not in address else 700
    if name=="nodebalancer_id": return 500
    if name=="config_id": return 580 if '"80/' in address else 5443
    if name=="linode_id":
        match=re.search(r'server-(\d+)',address); return 1000+int(match.group(1)) if match else None
    if name=="firewall_id":
        if "server_pool" in address: return 201
        if 'client_pools["general"]' in address: return 202
        if 'client_pools["worker"]' in address: return 203
        if "nodebalancer" in address: return 204
    if name=="id" and path and "placement_group" in "/".join(path):
        if "server_pool" in address: return 301
        if 'client_pools["general"]' in address: return 302
        if 'client_pools["worker"]' in address: return 303
    return None


def _unknown_value(address:str,path:tuple[str,...],type_spec:object,general_count:int)->object:
    name=path[-1] if path else ""
    dependency=_dependency_number(address,path)
    if dependency is not None: return dependency
    own=_resource_number(address); kind=_cty_kind(type_spec)
    if name=="id": return str(own) if kind=="string" or "cloudflare" in address else own
    if name=="private_ip_address":
        match=re.search(r'(?:server|general)-(\d+)',address); index=int(match.group(1)) if match else 1
        return f"192.168.128.{index+10}"
    if name=="ipv4":
        if "nodebalancer" in address: return "192.0.2.80"
        if kind in {"list","set","tuple"}: return [f"192.0.2.{own%200+1}",f"192.168.128.{own%200+1}"]
        return f"192.0.2.{own%200+1}"
    if name=="ipv6": return "2001:db8::80" if "nodebalancer" in address else "2001:db8::1/128"
    if name=="hostname": return "task8-ingress.invalid"
    if name=="filesystem_path": return f"/dev/disk/by-id/scsi-0Linode_Volume_{own}"
    if name=="io_ready": return True
    if name=="status": return "UP" if "nodebalancer_node" in address else "running"
    if name=="members":
        if "server_pool" in address: return [1001,1002,1003]
        if 'client_pools["general"]' in address: return [2000+i for i in range(1,general_count+1)]
        return []
    if name=="node_status":
        port=80 if '"80"' in address else 443
        return {str(i*10000+(580 if port==80 else 5443)):"UP" for i in range(1,general_count+1)}
    if name=="transfer": return {"in":0.0,"out":0.0,"total":0.0}
    if name=="content": return "192.0.2.80"
    if name in {"created","updated"}: return "2026-01-01T00:00:00"
    if name=="specs": return {"disk":81920,"memory":4096,"transfer":4000,"vcpus":2,"gpus":0,"accelerators":0}
    if kind in {"number"}: return 0
    if kind=="bool": return False
    if kind in {"list","set","tuple"}: return []
    if kind=="map": return {}
    if kind=="object" and isinstance(type_spec,list) and len(type_spec)>1 and isinstance(type_spec[1],dict):
        return {key:_unknown_value(address,path+(str(key),),child,general_count) for key,child in sorted(type_spec[1].items())}
    return f"task8-{name or 'computed'}-{own}"


def _fill_unknowns(value:object,mask:object,address:str,path:tuple[str,...],
        provider_schema:dict[str,object],provider:str,mode:str,resource_type:str,
        general_count:int)->object:
    if mask is True:
        return _unknown_value(address,path,_schema_type(provider_schema,provider,mode,resource_type,path),general_count)
    if mask is None or mask is False or mask=={} or mask==[]: return value
    if isinstance(mask,dict):
        current=dict(value) if isinstance(value,dict) else {}
        for key,child in mask.items():
            current[key]=_fill_unknowns(current.get(key),child,address,path+(str(key),),provider_schema,provider,mode,resource_type,general_count)
        return current
    if isinstance(mask,list):
        current=list(value) if isinstance(value,list) else [None]*len(mask)
        while len(current)<len(mask): current.append(None)
        for index,child in enumerate(mask):
            current[index]=_fill_unknowns(current[index],child,address,path+(str(index),),provider_schema,provider,mode,resource_type,general_count)
        return current
    raise GateError("synthetic after_unknown mask malformed")


def _resource_module(address:str,row:dict[str,object])->str|None:
    supplied=row.get("module_address")
    if isinstance(supplied,str): return supplied
    resource_type=str(row.get("type")); name=str(row.get("name")); mode=str(row.get("mode","managed"))
    suffix=("data." if mode=="data" else "")+resource_type+"."+name
    position=address.rfind(suffix)
    if position<0: raise GateError("planned resource address cannot be split")
    prefix=address[:position].rstrip(".")
    return prefix or None


def _output_values(general_count:int,dns_keys:tuple[str,...],variables:dict[str,object])->dict[str,object]:
    deployment=str(variables["deployment_name"]); cluster=str(variables["cluster_name"])
    region=str(variables["region"]); tags=sorted([f"nomad-cluster:{cluster}",f"nomad-deployment:{deployment}"])
    backend_mode=str(variables["nodebalancer_backend_mode"]); source=str(variables["nodebalancer_vpc_ipv4_cidr"])
    servers={}
    for i in range(1,4):
        servers[f"server-{i}"]={"id":1000+i,"label":f"{deployment}-server-{i}","role":"server","pool":"server",
            "instance_key":f"server-{i}","vpc_ipv4":f"10.82.10.{9+i}","private_ipv4":f"192.168.128.{10+i}",
            "volume":{"id":3000+i,"label":f"{deployment}-server-{i}-data","size":50,"encryption":"enabled","attached_instance_id":1000+i}}
    generals={}
    for i in range(1,general_count+1):
        generals[f"general-{i}"]={"id":2000+i,"label":f"{deployment}-general-{i}","role":"client","pool":"general",
            "instance_key":f"general-{i}","subnet_id":700,"vpc_ipv4":f"10.82.120.{69+i}",
            "private_ipv4":f"192.168.128.{10+i}","ingress_bind_ip":f"10.82.120.{69+i}"}
    listeners={str(port):{"id":580 if port==80 else 5443,"port":port,"protocol":"tcp","proxy_protocol":"v2",
        "algorithm":"roundrobin","stickiness":"none","check":"connection","check_passive":True,
        "check_interval":5,"check_timeout":3,"check_attempts":3} for port in (80,443)}
    backends={}
    for port in (80,443):
        for i in range(1,general_count+1):
            key=f"{port}/general-{i}"; backends[key]={"id":i*10000+(580 if port==80 else 5443),
                "label":f"{deployment}-general-{i}-{port}","instance_id":2000+i,"node_key":f"general-{i}",
                "listener_port":port,"address":f"10.82.120.{69+i}:{port}","subnet_id":700,"mode":"accept"}
    nodebalancer={"id":500,"label":f"{deployment}-ingress","region":region,"hostname":"task8-ingress.invalid",
        "ipv4":"192.0.2.80","ipv6":"2001:db8::80","tags":tags,"firewall_id":204,
        "firewall_label":f"{deployment}-edge-fw","backend_mode":backend_mode,
        "backend_source_ipv4_cidr":source,"vpc_subnet_id":700,"vpc_ipv4_cidr":source}
    dns={key:{"id":"2"*32,"zone_id":str(variables["dns_records"][key]["zone_id"]),
        "name":str(variables["dns_records"][key]["name"]),"type":"A","content":"192.0.2.80","proxied":True,"ttl":1}
        for key in dns_keys}
    cluster_value={"cluster_name":cluster,"deployment_name":deployment,"region":region,"recovery_only":False,
        "identity_tags":tags,"vpc":{"id":100,"label":f"{deployment}-vpc","cidr":variables["vpc_cidr"],"cluster_name":cluster,"deployment_name":deployment},
        "subnets":{"server":{"id":701,"label":f"{deployment}-server-subnet","cidr":variables["server_subnet_cidr"],"cluster_name":cluster,"deployment_name":deployment},
                   "client":{"id":700,"label":f"{deployment}-client-subnet","cidr":variables["client_subnet_cidr"],"cluster_name":cluster,"deployment_name":deployment}},
        "nodebalancer_backend_mode":backend_mode,"nodebalancer_backend_source_cidr":source,
        "edge":{"cloudflare_trust":{"ipv4_cidrs":["203.0.113.0/24"],"ipv6_cidrs":["2001:db8::/32"]},
                "listener_endpoints":listeners,"backend_endpoints":backends}}
    server_hosts={key:{"ansible_host":row["vpc_ipv4"],"node_private_ip":row["vpc_ipv4"],"linode_id":row["id"],
        "linode_label":row["label"],"instance_key":row["instance_key"],"nomad_role":"server","nomad_pool":"server",
        "data_volume":row["volume"]} for key,row in servers.items()}
    general_hosts={key:{"ansible_host":row["vpc_ipv4"],"node_private_ip":row["vpc_ipv4"],"linode_id":row["id"],
        "linode_label":row["label"],"instance_key":row["instance_key"],"nomad_role":"client","nomad_pool":"general",
        "ingress_bind_ip":row["ingress_bind_ip"]} for key,row in generals.items()}
    inventory={"all":{"vars":{"cluster_name":cluster,"deployment_name":deployment,"region":region,"recovery_only":False,
        "vpc_cidr":variables["vpc_cidr"],"server_subnet_cidr":variables["server_subnet_cidr"],"client_subnet_cidr":variables["client_subnet_cidr"],
        "management_ipv4_cidrs":variables["management_ipv4_cidrs"],"vault_ipv4_cidrs":variables["vault_ipv4_cidrs"],
        "nodebalancer_backend_mode":backend_mode,"nodebalancer_backend_source_cidr":source,
        "nodebalancer_vpc_ipv4_cidr":source,"cloudflare_ipv4_cidrs":["203.0.113.0/24"],"cloudflare_ipv6_cidrs":["2001:db8::/32"]},
        "children":{"nomad_servers":{"hosts":server_hosts},"nomad_clients":{"children":{"general":{"hosts":general_hosts},"worker":{"hosts":{}}}}}}}
    return {"cluster":cluster_value,"nodes":{**servers,**generals},"nodebalancer":{"present":True,"value":nodebalancer},
        "dns_records":dns,"firewall_ids":{"server":201,"general":202,"worker":203,"edge":204},
        "placement_group_ids":{"server":301,"general":302,"worker":303},"ansible_inventory":inventory}


def _fallback_cty(value:object)->object:
    if value is None: return "dynamic"
    if type(value) is bool: return "bool"
    if type(value) in {int,float}: return "number"
    if isinstance(value,str): return "string"
    if isinstance(value,list): return ["tuple",[_fallback_cty(item) for item in value]]
    if isinstance(value,dict): return ["object",{key:_fallback_cty(child) for key,child in sorted(value.items())}]
    raise GateError("cannot derive output cty type")


def synthesize_provider_state(bootstrap_plan:dict[str,object],provider_schema:dict[str,object],
        variables:dict[str,object],general_count:int,*,dns_plan:dict[str,object]|None=None,
        stale_dns_output_id:str|None=None)->bytes:
    """Materialize the reviewed production graph, never an arbitrary schema filler."""
    source=dns_plan if dns_plan is not None else bootstrap_plan
    planned=source.get("planned_values")
    if not isinstance(planned,dict) or not isinstance(planned.get("root_module"),dict):
        raise GateError("real plan lacks planned values")
    changes=source.get("resource_changes")
    if not isinstance(changes,list): raise GateError("real plan lacks resource changes")
    masks={row.get("address"):row.get("change",{}).get("after_unknown",{}) for row in changes if isinstance(row,dict) and isinstance(row.get("change"),dict)}
    rows=_planned_resources(planned["root_module"])
    dns_keys=tuple(sorted(str(key) for key in variables.get("dns_records",{})))
    expected=set(expected_managed_addresses(general_count,dns_keys))
    managed={str(row.get("address")) for row in rows if row.get("mode","managed")=="managed"}
    if managed!=expected: raise GateError("planned managed graph is not exact production topology")
    grouped={}
    schemas=provider_schema.get("provider_schemas",{})
    for row in rows:
        address=str(row.get("address")); provider=str(row.get("provider_name")); mode=str(row.get("mode","managed")); resource_type=str(row.get("type")); name=str(row.get("name"))
        if provider not in PROVIDER_VERSIONS or mode not in {"managed","data"} or not name:
            raise GateError("planned provider resource identity invalid")
        values=row.get("values")
        if not isinstance(values,dict): raise GateError("planned resource values missing")
        attributes=_fill_unknowns(values,masks.get(address,{}),address,(),provider_schema,provider,mode,resource_type,general_count)
        table=schemas.get(provider,{}).get("data_source_schemas" if mode=="data" else "resource_schemas",{}) if isinstance(schemas,dict) else {}
        schema_version=table.get(resource_type,{}).get("version",0) if isinstance(table,dict) else 0
        module=_resource_module(address,row)
        key=(module,mode,resource_type,name,provider)
        instance={"schema_version":schema_version,"attributes":attributes,"sensitive_attributes":[],"private":""}
        if "index" in row: instance["index_key"]=row["index"]
        grouped.setdefault(key,[]).append(instance)
    state_resources=[]
    for (module,mode,resource_type,name,provider),instances in sorted(grouped.items(),key=lambda item:str(item[0])):
        resource={"mode":mode,"type":resource_type,"name":name,"provider":f'provider["{provider}"]',"instances":instances}
        if module is not None: resource["module"]=module
        state_resources.append(resource)
    output_values=_output_values(general_count,dns_keys,variables)
    if stale_dns_output_id is not None:
        if dns_keys!=("nomad",) or not re.fullmatch(r"[0-9a-f]{32}",stale_dns_output_id): raise GateError("stale output fixture invalid")
        output_values["dns_records"]["nomad"]["id"]=stale_dns_output_id
    planned_outputs=planned.get("outputs",{})
    outputs={}
    for name in OUTPUTS:
        row=planned_outputs.get(name,{}) if isinstance(planned_outputs,dict) else {}
        type_spec=row.get("type") if isinstance(row,dict) else None
        outputs[name]={"value":output_values[name],"type":type_spec if type_spec is not None else _fallback_cty(output_values[name])}
    lineage=str(uuid.uuid5(uuid.UUID("d83d1b84-5a32-4f54-b6b5-3597d1881000"),f"task8-{general_count}-{'dns' if dns_keys else 'empty'}"))
    state={"version":4,"terraform_version":"1.15.5","serial":1,"lineage":lineage,
           "outputs":outputs,"resources":state_resources,"check_results":None}
    raw=canonical_json(state)
    if len(raw)>GATE_LIMITS["TERRAFORM_STATE_BYTES"]: raise GateError("synthetic state exceeds bound")
    return raw


_TRACKED_BACKEND_BYTES:Final[bytes]=(b'terraform {\n  backend "s3" {\n'
    b'    use_lockfile                = true\n'
    b'    use_path_style              = true\n'
    b'    skip_credentials_validation = true\n'
    b'    skip_region_validation      = true\n'
    b'    skip_requesting_account_id  = true\n'
    b'    skip_metadata_api_check     = true\n'
    b'    skip_s3_checksum            = true\n  }\n}\n')


def _decode_json_bytes(raw:bytes,label:str,limit:int)->dict[str,object]:
    if len(raw)>limit: raise GateError(f"{label} exceeds bound")
    def pairs(rows:list[tuple[str,object]])->dict[str,object]:
        value={}
        for key,child in rows:
            if key in value: raise GateError(f"{label} has duplicate JSON key")
            value[key]=child
        return value
    try:
        value=json.loads(raw,object_pairs_hook=pairs,
            parse_constant=lambda _value: (_ for _ in ()).throw(GateError(f"{label} has non-finite JSON")))
    except GateError: raise
    except Exception as exc: raise GateError(f"{label} is not JSON") from exc
    if not isinstance(value,dict): raise GateError(f"{label} must be an object")
    return value


def _write_exclusive(path:Path,raw:bytes,mode:int)->None:
    if path.parent.resolve(strict=True)!=path.parent or path.name in {"",".",".."}:
        raise GateError("harness output path invalid")
    flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0)
    fd=os.open(path,flags,mode)
    try:
        view=memoryview(raw)
        while view:
            count=os.write(fd,view)
            if count<=0: raise GateError("short harness artifact write")
            view=view[count:]
        os.fsync(fd)
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode)!=mode or st.st_nlink!=1 or st.st_uid!=os.getuid():
            raise GateError("harness artifact identity changed")
    finally: os.close(fd)


def _admit_root_binary(requested:Path)->tuple[Path,str]:
    if not requested.is_absolute() or len(str(requested).encode())>GATE_LIMITS["PATH_BYTES"]:
        raise GateError("system-tool path invalid")
    current=Path("/")
    for component in requested.parts[1:-1]:
        current=current/component
        st=current.lstat()
        if stat.S_ISLNK(st.st_mode):
            if st.st_uid!=0 or st.st_gid!=0: raise GateError("system-tool symlink owner invalid")
        elif not stat.S_ISDIR(st.st_mode) or st.st_uid!=0 or st.st_gid!=0 or stat.S_IMODE(st.st_mode)&0o022:
            raise GateError("system-tool parent unsafe")
    resolved=requested.resolve(strict=True)
    st=resolved.stat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_gid!=0 or
            stat.S_IMODE(st.st_mode)&0o022 or not stat.S_IMODE(st.st_mode)&0o111):
        raise GateError("system-tool binary unsafe")
    return resolved,sha256_file(resolved)


def system_tool_admission()->dict[str,object]:
    """Describe the mutable hosted-runner TCB without pretending it is pinned."""
    requested=(
        (Path("/usr/bin/sudo"),"sudo",("--version",)),
        (Path("/usr/bin/unshare"),"util-linux",("--version",)),
        (Path("/usr/bin/setpriv"),"util-linux",("--version",)),
        (Path("/bin/dash"),"dash",("-c","printf 'dash-feature:%s\\n' \"$((1+1))\"")),
        (Path("/usr/sbin/ip"),"iproute2",("-Version",)),
    )
    base_env={"PATH":"/usr/bin:/bin","LC_ALL":"C","LANG":"C","TZ":"UTC"}
    package_rows={}; rows=[]
    for path,package,version_argv in requested:
        resolved,digest=_admit_root_binary(path)
        if package not in package_rows:
            result=_bounded_process(("/usr/bin/dpkg-query","-W",'-f=${db:Status-Abbrev}\\t${Architecture}\\t${Version}\\n',package),
                base_env,timeout=GATE_LIMITS["SUBPROCESS_SHORT_SECONDS"])
            try: status,architecture,version=result.stdout.decode("utf-8","strict").rstrip("\n").split("\t")
            except ValueError as exc: raise GateError("system-tool package status malformed") from exc
            if status!="ii " or architecture!="amd64" or not re.fullmatch(r"[A-Za-z0-9.+:~_-]+",version):
                raise GateError("system-tool package status rejected")
            manifest=_bounded_process(("/usr/bin/dpkg-query","-L",package),base_env,
                timeout=GATE_LIMITS["SUBPROCESS_SHORT_SECONDS"])
            admitted=set()
            for line in manifest.stdout.decode("utf-8","strict").splitlines():
                candidate=Path(line)
                if candidate.is_absolute() and candidate.exists():
                    try: admitted.add(str(candidate.resolve(strict=True)))
                    except OSError: pass
            package_rows[package]=(version,admitted)
        version,admitted=package_rows[package]
        if str(resolved) not in admitted: raise GateError("system-tool not owned by required package manifest")
        probe=_bounded_process((str(path),)+version_argv,base_env,
            timeout=GATE_LIMITS["SUBPROCESS_SHORT_SECONDS"])
        lines=(probe.stdout+probe.stderr).decode("utf-8","strict").splitlines()
        if not lines or len(lines[0])>512 or any(ord(ch)<32 or ord(ch)>126 for ch in lines[0]):
            raise GateError("system-tool version line malformed")
        rows.append({"requested_path":str(path),"resolved_path":str(resolved),"sha256":digest,
            "package":package,"package_version":version,"version_line":lines[0],
            "feature_result":"passed"})
    os_release={}
    for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key,value=line.split("=",1)
            if re.fullmatch(r"[A-Z_]+",key): os_release[key]=value.strip('"')
    result={"tools":rows,"os_release":os_release,"kernel":platform.release(),
        "image_version_or_null":os.environ.get("ImageVersion")}
    result["system_tool_admission_sha256"]=hashlib.sha256(canonical_json(result)).hexdigest()
    return result


def verify_netns_isolation(parent_token:str,caller_uid:int,caller_gid:int)->None:
    if not re.fullmatch(r"net:\[[0-9]+\]",parent_token): raise GateError("parent netns token malformed")
    status={line.split(":",1)[0]:line.split(":",1)[1].strip()
        for line in Path("/proc/self/status").read_text(encoding="ascii").splitlines() if ":" in line}
    expected_uid="\t".join([str(caller_uid)]*4); expected_gid="\t".join([str(caller_gid)]*4)
    if status.get("Uid")!=expected_uid or status.get("Gid")!=expected_gid or status.get("Groups")!="":
        raise GateError("network namespace uid/gid drop invalid")
    if status.get("NoNewPrivs")!="1" or any(not re.fullmatch(r"0+",status.get(name,""))
            for name in ("CapInh","CapPrm","CapEff","CapBnd","CapAmb")):
        raise GateError("network namespace capability drop invalid")
    if os.readlink("/proc/self/ns/net")==parent_token: raise GateError("network namespace was not changed")
    if {path.name for path in Path("/sys/class/net").iterdir()}!={"lo"}:
        raise GateError("network namespace is not loopback-only")
    env={"PATH":"/usr/bin:/bin","LC_ALL":"C","LANG":"C","TZ":"UTC"}
    # ip emits an array, unlike the private object documents above.
    try: link_rows=json.loads(_bounded_process(("/usr/sbin/ip","-json","link","show"),env,
        timeout=GATE_LIMITS["SUBPROCESS_SHORT_SECONDS"]).stdout)
    except Exception as exc: raise GateError("ip link JSON malformed") from exc
    if (not isinstance(link_rows,list) or len(link_rows)!=1 or link_rows[0].get("ifname")!="lo" or
            not {"UP","LOOPBACK"}.issubset(set(link_rows[0].get("flags",[])))):
        raise GateError("loopback link is not exclusively UP")
    for family in ("-4","-6"):
        raw=_bounded_process(("/usr/sbin/ip","-json",family,"route","show","table","all"),env,
            timeout=GATE_LIMITS["SUBPROCESS_SHORT_SECONDS"]).stdout
        try: routes=json.loads(raw)
        except Exception as exc: raise GateError("ip route JSON malformed") from exc
        if not isinstance(routes,list) or any(not isinstance(row,dict) or row.get("dev")!="lo" for row in routes):
            raise GateError("outbound route exists in provider namespace")
    for family,address in ((socket.AF_INET,("198.51.100.1",443)),
                           (socket.AF_INET6,("2001:db8::1",443,0,0))):
        sock=socket.socket(family,socket.SOCK_STREAM)
        try:
            sock.setblocking(False)
            if sock.connect_ex(address)!=errno.ENETUNREACH: raise GateError("outbound connect was not ENETUNREACH")
        finally: sock.close()


def _copy_shape_configuration(repo:Path,shape_root:Path,state_path:Path)->None:
    shape_root.mkdir(mode=0o700)
    for relative,expected_hash in TRACKED_TERRAFORM_SOURCES.items():
        source=repo/relative
        if sha256_file(source)!=expected_hash: raise GateError("tracked Terraform source changed")
        destination=shape_root/Path(relative).relative_to("infrastructure")
        destination.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        raw=source.read_bytes()
        if relative=="infrastructure/backend.tf":
            if raw!=_TRACKED_BACKEND_BYTES: raise GateError("tracked S3 backend bytes changed")
            quoted=json.dumps(str(state_path),ensure_ascii=True)
            raw=f'terraform {{\n  backend "local" {{\n    path = {quoted}\n  }}\n}}\n'.encode()
        _write_exclusive(destination,raw,0o600)
    lock_source=repo/"infrastructure"/".terraform.lock.hcl"
    if sha256_file(lock_source)!=LOCKFILE_SHA256: raise GateError("Terraform lockfile hash changed")
    _write_exclusive(shape_root/".terraform.lock.hcl",lock_source.read_bytes(),0o600)


def _shape_env(shape_root:Path,mirror:Path,linode_port:int,cloudflare_port:int)->dict[str,str]:
    roots={}
    for name in ("home","config","cache","data","tmp","tfdata"):
        path=shape_root/f".task8-{name}"; path.mkdir(mode=0o700); roots[name]=path
    config=shape_root/".task8-terraform.rc"
    config_raw=("disable_checkpoint = true\nprovider_installation {\n  filesystem_mirror {\n"
        f"    path = {json.dumps(str(mirror))}\n"
        '    include = ["registry.terraform.io/linode/linode", "registry.terraform.io/cloudflare/cloudflare"]\n'
        "  }\n}\n").encode()
    _write_exclusive(config,config_raw,0o600)
    return {"HOME":str(roots["home"]),"XDG_CONFIG_HOME":str(roots["config"]),
        "XDG_CACHE_HOME":str(roots["cache"]),"XDG_DATA_HOME":str(roots["data"]),
        "TMPDIR":str(roots["tmp"]),"PATH":"/usr/bin:/bin","LC_ALL":"C","LANG":"C","TZ":"UTC",
        "TF_IN_AUTOMATION":"1","TF_DATA_DIR":str(roots["tfdata"]),"TF_CLI_CONFIG_FILE":str(config),
        "PYTHONNOUSERSITE":"1","PYTHONDONTWRITEBYTECODE":"1",
        "LINODE_URL":f"http://127.0.0.1:{linode_port}",
        "CLOUDFLARE_BASE_URL":f"http://127.0.0.1:{cloudflare_port}/client/v4/"}


def _run_shape(terraform:Path,repo:Path,mirror:Path,harness_root:Path,ledger:LoopbackProviderLedger,
        phase:str,variables:dict[str,object],state_bytes:bytes|None,linode_port:int,
        cloudflare_port:int,*,replace_edge:bool=False)->tuple[dict[str,object],dict[str,object],bytes]:
    shape_root=harness_root/phase; state_path=shape_root/"task8.synthetic.tfstate"
    _copy_shape_configuration(repo,shape_root,state_path)
    tfvars=shape_root/"shape.private.tfvars.json"; _write_exclusive(tfvars,canonical_json(variables),0o600)
    env=_shape_env(shape_root,mirror,linode_port,cloudflare_port)
    base=(str(terraform),f"-chdir={shape_root}")
    _bounded_process(base+("init","-reconfigure","-input=false","-lockfile=readonly"),env)
    if _bounded_process(base+("workspace","show"),env).stdout!=b"default\n":
        raise GateError("reviewed shape workspace is not exact default")
    if sha256_file(shape_root/".terraform.lock.hcl")!=LOCKFILE_SHA256:
        raise GateError("reviewed shape lockfile changed during init")
    if state_path.exists() or state_path.is_symlink(): raise GateError("reviewed shape state was not initially absent")
    schema_raw=_bounded_process(base+("providers","schema","-json"),env,
        stdout_limit=GATE_LIMITS["TERRAFORM_SCHEMA_BYTES"]).stdout
    schema=_decode_json_bytes(schema_raw,"provider schema",GATE_LIMITS["TERRAFORM_SCHEMA_BYTES"])
    if state_bytes is not None:
        _bounded_process(base+("state","push","-lock=false","-"),env,stdin=state_bytes,
            stdout_limit=GATE_LIMITS["COMMAND_DIAGNOSTIC_BYTES"])
        first=_bounded_process(base+("state","pull"),env,
            stdout_limit=GATE_LIMITS["TERRAFORM_STATE_BYTES"]).stdout
        second=_bounded_process(base+("state","pull"),env,
            stdout_limit=GATE_LIMITS["TERRAFORM_STATE_BYTES"]).stdout
        if first!=second: raise GateError("synthetic state consecutive pulls changed")
        emitted=_decode_json_bytes(state_bytes,"synthetic state",GATE_LIMITS["TERRAFORM_STATE_BYTES"])
        pulled=_decode_json_bytes(first,"pulled synthetic state",GATE_LIMITS["TERRAFORM_STATE_BYTES"])
        if canonical_json(emitted)!=canonical_json(pulled): raise GateError("synthetic state push/pull changed semantics")
    ledger.reset(phase)
    out=shape_root/f"plan-{uuid.uuid4().hex}.bin"
    argv=base+("plan","-refresh=false","-input=false","-lock=false",f"-var-file={tfvars}",
        f"-state={state_path}")
    if replace_edge: argv+=("-replace=module.edge[\"production\"].linode_nodebalancer.ingress",)
    argv+=(f"-out={out}",)
    _bounded_process(argv,env)
    if not out.is_file() or out.is_symlink() or stat.S_IMODE(out.stat().st_mode)!=0o600:
        raise GateError("reviewed shape binary plan identity invalid")
    shown=_bounded_process(base+("show","-json",str(out)),env,
        stdout_limit=GATE_LIMITS["TERRAFORM_SHOW_BYTES"]).stdout
    plan=_decode_json_bytes(shown,"reviewed shape plan",GATE_LIMITS["TERRAFORM_SHOW_BYTES"])
    ledger.assert_expected(phase)
    return plan,schema,first if state_bytes is not None else b""


def _assert_shape_cardinality(plan:dict[str,object],phase:str,general_count:int)->None:
    changes=plan.get("resource_changes")
    if not isinstance(changes,list): raise GateError("reviewed shape resource changes missing")
    dns=phase.startswith("dns-publish-")
    expected_count=19+3*general_count+(1 if dns else 0)
    if len(changes)!=expected_count: raise GateError("reviewed shape managed cardinality changed")
    changed=[row for row in changes if isinstance(row,dict) and row.get("change",{}).get("actions")!=["no-op"]]
    if phase.startswith("bootstrap-"):
        if len(changed)!=expected_count or any(row.get("change",{}).get("actions")!=["create"] for row in changed):
            raise GateError("bootstrap shape is not pure create")
    elif phase.startswith("populated-noop-"):
        if changed: raise GateError("populated shape is not a complete no-op")
    elif dns:
        if len(changed)!=1 or changed[0].get("change",{}).get("actions")!=["create"] or not str(changed[0].get("address","")).endswith('cloudflare_dns_record.ingress["nomad"]'):
            raise GateError("DNS shape is not one pure create")
    else:
        expected=3+2*general_count
        allowed_prefix='module.edge["production"].linode_nodebalancer'
        if len(changed)!=expected or any(not str(row.get("address","")).startswith(allowed_prefix) for row in changed):
            raise GateError("edge shape replacement surface changed")


def _assert_outputs_only_apply(terraform:Path,repo:Path,mirror:Path,harness_root:Path,
        ledger:LoopbackProviderLedger,bootstrap_plan:dict[str,object],dns_plan:dict[str,object],
        schema:dict[str,object],base_variables:dict[str,object],linode_port:int,cloudflare_port:int)->None:
    variables=json.loads(canonical_json(base_variables)); variables["dns_records"]={"nomad":{
        "zone_id":"1"*32,"name":"nomad.invalid"}}
    current_state=synthesize_provider_state(bootstrap_plan,schema,variables,2,dns_plan=dns_plan,
        stale_dns_output_id="3"*32)
    phase="outputs-only-plan"; shape_root=harness_root/phase; state_path=shape_root/"task8.synthetic.tfstate"
    _copy_shape_configuration(repo,shape_root,state_path)
    tfvars=shape_root/"shape.private.tfvars.json"; _write_exclusive(tfvars,canonical_json(variables),0o600)
    env=_shape_env(shape_root,mirror,linode_port,cloudflare_port); base=(str(terraform),f"-chdir={shape_root}")
    _bounded_process(base+("init","-reconfigure","-input=false","-lockfile=readonly"),env)
    if _bounded_process(base+("workspace","show"),env).stdout!=b"default\n": raise GateError("outputs-only workspace changed")
    _bounded_process(base+("state","push","-lock=false","-"),env,stdin=current_state)
    before_raw=_bounded_process(base+("state","pull"),env,stdout_limit=GATE_LIMITS["TERRAFORM_STATE_BYTES"]).stdout
    before=_decode_json_bytes(before_raw,"outputs-only state before",GATE_LIMITS["TERRAFORM_STATE_BYTES"])
    ledger.reset(phase); out=shape_root/f"plan-{uuid.uuid4().hex}.bin"
    _bounded_process(base+("plan","-refresh=false","-input=false","-lock=false",f"-var-file={tfvars}",
        f"-state={state_path}",f"-out={out}"),env)
    plan=_decode_json_bytes(_bounded_process(base+("show","-json",str(out)),env,
        stdout_limit=GATE_LIMITS["TERRAFORM_SHOW_BYTES"]).stdout,"outputs-only plan",GATE_LIMITS["TERRAFORM_SHOW_BYTES"])
    ledger.assert_expected(phase)
    changes=plan.get("resource_changes")
    if not isinstance(changes,list) or len(changes)!=26 or any(row.get("change",{}).get("actions")!=["no-op"] for row in changes if isinstance(row,dict)):
        raise GateError("outputs-only managed projection is not 26 no-ops")
    outputs=plan.get("output_changes")
    if not isinstance(outputs,dict) or set(outputs)!=set(OUTPUTS) or not plan.get("applyable"):
        raise GateError("outputs-only output projection changed")
    change=outputs["dns_records"]
    if not isinstance(change,dict) or _diff_pointers(change.get("before"),change.get("after"))!=("/nomad/id",):
        raise GateError("outputs-only changed more than the stale DNS ID")
    if any(name!="dns_records" and (not isinstance(row,dict) or row.get("actions")!=["no-op"] or
            canonical_json(row.get("before"))!=canonical_json(row.get("after")))
            for name,row in outputs.items()):
        raise GateError("outputs-only changed another root output")
    ledger.reset("outputs-only-apply")
    _bounded_process(base+("apply","-input=false","-lock=false",str(out)),env)
    ledger.assert_expected("outputs-only-apply")
    after=_decode_json_bytes(_bounded_process(base+("state","pull"),env,
        stdout_limit=GATE_LIMITS["TERRAFORM_STATE_BYTES"]).stdout,"outputs-only state after",GATE_LIMITS["TERRAFORM_STATE_BYTES"])
    if after.get("lineage")!=before.get("lineage") or after.get("serial")!=before.get("serial",0)+1:
        raise GateError("outputs-only apply lineage/serial changed unexpectedly")
    if canonical_json(after.get("resources"))!=canonical_json(before.get("resources")):
        raise GateError("outputs-only apply changed provider resource bytes")
    output=after.get("outputs",{}).get("dns_records",{}).get("value",{}) if isinstance(after.get("outputs"),dict) else {}
    if not isinstance(output,dict) or output.get("nomad",{}).get("id")!="2"*32:
        raise GateError("outputs-only apply did not repair stale DNS output")


def run_reviewed_shape_harness_netns(repo:Path,terraform:Path,mirror:Path,harness_root:Path,
        runtime_tmpdir:Path,ledger:LoopbackProviderLedger,linode_port:int,cloudflare_port:int,
        capture_attestation:dict[str,object])->tuple[int,bytes,bytes]:
    """Run eight real plans and the isolated output-only apply assertion."""
    for path in (repo,terraform,mirror,harness_root,runtime_tmpdir):
        if not path.is_absolute(): raise GateError("harness path must be absolute")
    if harness_root.exists() or harness_root.is_symlink(): raise GateError("harness root must be absent")
    harness_root.mkdir(mode=0o700)
    example=_decode_json_bytes((repo/"infrastructure/environments/example/terraform.tfvars.json.example").read_bytes(),
        "reviewed tfvars example",GATE_LIMITS["PRIVATE_JSON_BYTES"])
    plans=[]; endpoint_multisets={}; header_rows=[]; bootstrap_by_n={}; dns_by_n={}; schema_by_n={}
    for general_count in (2,5):
        base_variables=json.loads(canonical_json(example))
        base_variables["client_pools"]["general"]["count"]=general_count
        base_variables["dns_records"]={}
        state_bytes=None
        for intent in ("bootstrap","populated-noop","dns-publish","edge-replace"):
            phase=f"{intent}-{general_count}"
            variables=json.loads(canonical_json(base_variables))
            if intent=="dns-publish": variables["dns_records"]={"nomad":{"zone_id":"0"*32,"name":"nomad.invalid"}}
            if intent!="bootstrap" and state_bytes is None: raise GateError("bootstrap state synthesis order failed")
            plan,schema,_pulled=_run_shape(terraform,repo,mirror,harness_root,ledger,phase,variables,
                None if intent=="bootstrap" else state_bytes,linode_port,cloudflare_port,
                replace_edge=intent=="edge-replace")
            _assert_shape_cardinality(plan,phase,general_count)
            plans.append(plan); endpoint_multisets[phase]=ledger.projection(phase)
            header_rows.extend((phase,)+row for row in ledger.header_projection(phase))
            if intent=="bootstrap":
                bootstrap_by_n[general_count]=plan; schema_by_n[general_count]=schema
                state_bytes=synthesize_provider_state(plan,schema,base_variables,general_count)
            elif intent=="dns-publish": dns_by_n[general_count]=plan
    if canonical_json(schema_by_n[2])!=canonical_json(schema_by_n[5]):
        raise GateError("provider schema changed across reviewed endpoints")
    partial_orders=(("bootstrap-2","linode:types","linode:region"),
                    ("bootstrap-5","linode:types","linode:region"))
    contract=generate_reviewed_shape_contract(schema_by_n[2],repo/"infrastructure",tuple(plans),
        LOCKFILE_SHA256,endpoint_multisets,tuple(sorted(header_rows)),partial_orders)
    _assert_outputs_only_apply(terraform,repo,mirror,harness_root,ledger,bootstrap_by_n[2],dns_by_n[2],
        schema_by_n[2],example,linode_port,cloudflare_port)
    if REVIEWED_PLAN_SHAPE_CONTRACT_V1==b"UNREVIEWED":
        envelope=build_capture_envelope(contract,capture_attestation); raw=canonical_json(envelope)
        candidate=runtime_tmpdir/"task8-reviewed-shape-candidate.v1.json"
        _write_exclusive(candidate,raw,0o600)
        return 78,render_capture_log(envelope),b"BLOCKED: reviewed shape constant is UNREVIEWED\n"
    if contract!=REVIEWED_PLAN_SHAPE_CONTRACT_V1:
        raise GateError("reviewed plan shape contract changed")
    built=build_unknown_contract(schema_by_n[2],repo/"infrastructure",contract)
    evidence={"shape_count":8,"intent_template_count":4,"general_counts":[2,5],
        "managed_count_by_general":{"2":25,"5":34},"outputs_only_apply_protocol_assertion_count":1,
        "terraform_lockfile_sha256":LOCKFILE_SHA256,"contract_sha256":built.reviewed_plan_shape_contract_sha256,
        "provider_schema_projection_sha256":built.provider_schema_projection_sha256,
        "configuration_dependency_graph_sha256":built.configuration_dependency_graph_sha256,
        "action_projection_sha256":_hex(built.action_projections),"noop_projection_sha256":_hex(built.noop_projections),
        "endpoint_ledger_sha256":_hex(built.endpoint_multisets),
        "endpoint_header_projection_sha256":_hex(built.endpoint_header_projections),
        "endpoint_partial_orders_sha256":_hex(built.endpoint_partial_orders),
        "system_tool_admission_sha256":capture_attestation.get("system_tool_admission_sha256"),"passed":True}
    return 0,canonical_json(evidence)+b"\n",b""


def _tuple_tree(value:object)->object:
    if isinstance(value,list): return tuple(_tuple_tree(x) for x in value)
    if isinstance(value,dict): return tuple((k,_tuple_tree(v)) for k,v in sorted(value.items()))
    return value


def _untuple_tree(value:object)->object:
    if isinstance(value,tuple):
        if value and all(isinstance(item,tuple) and len(item)==2 and isinstance(item[0],str) for item in value):
            return {item[0]:_untuple_tree(item[1]) for item in value}
        return [_untuple_tree(item) for item in value]
    return value


def _configuration_sha256(path:Path)->str:
    if path.is_file(): return hashlib.sha256(path.read_bytes()).hexdigest()
    if not path.is_dir(): raise GateError("tracked configuration path invalid")
    rows=[]
    for child in sorted(path.rglob("*.tf")):
        if any(part in {".terraform","tests"} for part in child.relative_to(path).parts): continue
        rows.append([str(child.relative_to(path)),hashlib.sha256(child.read_bytes()).hexdigest()])
    if not rows: raise GateError("tracked configuration is empty")
    return hashlib.sha256(canonical_json(rows)).hexdigest()


def _infer_shape_name(plan:dict[str,object])->str:
    changes=plan.get("resource_changes")
    if not isinstance(changes,list): raise GateError("cannot infer reviewed shape")
    addresses=[row.get("address") for row in changes if isinstance(row,dict)]
    indices=[]
    for address in addresses:
        if isinstance(address,str):
            match=re.search(r'general-(\d+)"\]',address)
            if match: indices.append(int(match.group(1)))
    general=max(indices,default=0)
    if general not in {2,5}: raise GateError("reviewed endpoint general count missing")
    changed=[]
    for row in changes:
        if not isinstance(row,dict) or not isinstance(row.get("change"),dict): raise GateError("cannot infer reviewed actions")
        if row["change"].get("actions")!=["no-op"]: changed.append(row)
    if changes and len(changed)==len(changes) and all(row["change"].get("actions")==["create"] for row in changes): intent="bootstrap"
    elif not changed: intent="populated-noop"
    elif len(changed)==1 and str(changed[0].get("address","")).startswith('module.edge["production"].cloudflare_dns_record.ingress[') and changed[0]["change"].get("actions")==["create"]: intent="dns-publish"
    elif any(row.get("address")=='module.edge["production"].linode_nodebalancer.ingress' for row in changed): intent="edge-replace"
    else: raise GateError("reviewed plan intent cannot be inferred")
    return f"{intent}-{general}"


def generate_reviewed_shape_contract(provider_schema:dict[str,object], tracked_configuration:Path,
        real_plan_json:tuple[dict[str,object],...], terraform_lockfile_sha256:str,
        endpoint_multisets:Mapping[str,tuple[tuple[str,str,str,int],...]],
        endpoint_header_projections:tuple[tuple[str,str,str,str,tuple[tuple[str,str],...]],...],
        endpoint_partial_orders:tuple[tuple[str,str,str],...])->bytes:
    if len(real_plan_json)!=8: raise GateError("exactly eight reviewed plan shapes required")
    if len(terraform_lockfile_sha256)!=64: raise GateError("invalid lock hash")
    shapes={}
    for p in real_plan_json:
        name=_infer_shape_name(p)
        if name in shapes: raise GateError("duplicate reviewed plan shape")
        shapes[name]=project_reviewed_plan_shape(p,name)
    expected={f"{intent}-{n}" for n in (2,5) for intent in ("bootstrap","populated-noop","dns-publish","edge-replace")}
    if set(shapes)!=expected: raise GateError("reviewed plan shape set incomplete")
    if set(endpoint_multisets)!=expected: raise GateError("endpoint multiset shape set incomplete")
    dependency_rows=[row for shape in shapes.values() for row in shape["dependency_unknowns"]]
    provider_rows=[row for shape in shapes.values() for row in shape["provider_computed_unknowns"]]
    output_rows=[row for shape in shapes.values() for row in shape["output_unknowns"]]
    noop_rows=[row for shape in shapes.values() for row in shape["noop_projections"]]
    if not all((dependency_rows,provider_rows,output_rows,noop_rows,endpoint_header_projections,endpoint_partial_orders)):
        raise GateError("reviewed shape mandatory projection family is empty")
    graph_hash=_configuration_sha256(tracked_configuration)
    value={"schema_version":1,"terraform_lockfile_sha256":terraform_lockfile_sha256,
        "provider_schema_projection_sha256":_hex(provider_schema),
        "configuration_dependency_graph_sha256":graph_hash,
        "general_counts":[2,5],"shapes":[shapes[name] for name in sorted(shapes)],
        "action_projections":sorted({canonical_json(row).decode():tuple(_tuple_tree(row)) for shape in shapes.values() for row in shape["action_projections"]}.values(),key=str),
        "noop_projections":sorted({canonical_json(row).decode():tuple(_tuple_tree(row)) for shape in shapes.values() for row in shape["noop_projections"]}.values(),key=str),
        "provider_computed_pointers":sorted({tuple(row) for row in provider_rows}),
        "dependency_pointer_edges":sorted((row[0],row[1],ref,"/") for row in dependency_rows for ref in row[2]),
        "output_pointer_producer_sets":sorted((row[0],row[1],tuple((ref,"/") for ref in row[2])) for row in output_rows),
        "endpoint_multisets":[[k,v] for k,v in sorted(endpoint_multisets.items())],
        "endpoint_header_projections":endpoint_header_projections,"endpoint_partial_orders":endpoint_partial_orders}
    raw=canonical_json(value)
    if b"127.0.0.1:" in raw: raise GateError("allocated port leaked into contract")
    return raw


def build_unknown_contract(provider_schema:dict[str,object], tracked_configuration:Path,
                           reviewed_shape_contract:bytes=REVIEWED_PLAN_SHAPE_CONTRACT_V1)->UnknownContract:
    if reviewed_shape_contract==b"UNREVIEWED": raise GateError("reviewed shape constant is UNREVIEWED")
    try:
        import json; obj=json.loads(reviewed_shape_contract)
    except Exception as exc: raise GateError("reviewed shape constant invalid") from exc
    if canonical_json(obj)!=reviewed_shape_contract: raise GateError("shape constant not canonical")
    required={"terraform_lockfile_sha256","provider_schema_projection_sha256",
        "configuration_dependency_graph_sha256","action_projections","noop_projections",
        "provider_computed_pointers","dependency_pointer_edges","output_pointer_producer_sets",
        "endpoint_multisets","endpoint_header_projections","endpoint_partial_orders"}
    if not required.issubset(obj): raise GateError("shape contract projection incomplete")
    if obj["provider_schema_projection_sha256"]!=_hex(provider_schema): raise GateError("provider schema projection changed")
    graph=_configuration_sha256(tracked_configuration)
    if obj["configuration_dependency_graph_sha256"]!=graph: raise GateError("configuration graph changed")
    fields=[_tuple_tree(obj[k]) for k in ("action_projections","noop_projections","provider_computed_pointers",
        "dependency_pointer_edges","output_pointer_producer_sets","endpoint_multisets",
        "endpoint_header_projections","endpoint_partial_orders")]
    shapes=obj.get("shapes")
    if not isinstance(shapes,list) or len(shapes)!=8 or any(not isinstance(row,dict) or not isinstance(row.get("shape"),str) for row in shapes):
        raise GateError("shape contract per-shape projection invalid")
    shape_rows=tuple((row["shape"],_tuple_tree(row)) for row in sorted(shapes,key=lambda row:row["shape"]))
    return UnknownContract(str(obj["terraform_lockfile_sha256"]),str(obj["provider_schema_projection_sha256"]),
        graph,hashlib.sha256(reviewed_shape_contract).hexdigest(),*fields,shape_rows)


def validate_intent_changes(intent:str, changed:tuple[str,...])->None:
    if intent=="dns-publish":
        if not changed or any(not x.startswith('cloudflare_dns_record.ingress[') for x in changed): raise GateError("DNS plan is not narrow")
    elif intent=="edge-replace":
        exact='module.edge["production"].linode_nodebalancer.ingress'
        allowed=lambda x: x==exact or (x.startswith('module.edge["production"].linode_nodebalancer_config.') or x.startswith('module.edge["production"].linode_nodebalancer_node.'))
        if exact not in changed or any(not allowed(x) for x in changed): raise GateError("edge replacement is not narrow")
    elif intent not in {"bootstrap","outputs-only"}: raise GateError("unknown intent")


def inspect_simple_plan(plan:dict[str,object],intent:str)->PlanFacts:
    changes=plan.get("resource_changes",[])
    if not isinstance(changes,list): raise GateError("resource_changes must be list")
    addresses=[]; changed=[]
    for rc in changes:
        address=rc.get("address"); actions=rc.get("change",{}).get("actions")
        if not isinstance(address,str) or not isinstance(actions,list): raise GateError("malformed resource change")
        addresses.append(address)
        if actions!=["no-op"]: changed.append(address)
        elif rc["change"].get("before")!=rc["change"].get("after") or rc["change"].get("after_unknown") not in ({},None): raise GateError("malformed no-op")
    if len(addresses)!=len(set(addresses)): raise GateError("duplicate resource address")
    outputs=plan.get("output_changes",{})
    if not isinstance(outputs,dict): raise GateError("output_changes must be object")
    if intent=="bootstrap":
        if len(changes)!=25 or any(rc["change"]["actions"]!=["create"] for rc in changes): raise GateError("bootstrap requires exact 25 creates")
        effect="mutating"
    elif intent=="outputs-only":
        if changed: raise GateError("outputs-only managed resource change")
        effect="mutating" if any(v.get("actions")!=["no-op"] for v in outputs.values()) else "already-current"
    else:
        validate_intent_changes(intent,tuple(changed)); effect="mutating"
    if any(name not in OUTPUTS for name in outputs): raise GateError("unknown root output")
    provider_unknown=[]; output_unknown=[]
    for rc in changes:
        mask=rc["change"].get("after_unknown",{})
        if mask: provider_unknown.append((rc["address"],mask))
    for name,change in outputs.items():
        if not isinstance(change,dict): raise GateError("malformed output change")
        mask=change.get("after_unknown",{})
        if mask: output_unknown.append((name,mask))
    return PlanFacts(intent,effect,tuple(sorted(addresses)),tuple(sorted(changed)),tuple(sorted(outputs)),_hex(plan),_hex(provider_unknown),_hex(()),_hex(output_unknown),None,None)


def inspect_plan(plan:dict[str,object],intent:str,inputs:dict[str,object],unknowns:UnknownContract)->PlanFacts:
    required={"format_version":"1.2","terraform_version":"1.15.5","complete":True,"errored":False}
    if any(plan.get(k)!=v for k,v in required.items()) or plan.get("deferred_changes") not in (None,[]): raise GateError("unsupported/incomplete Terraform plan")
    facts=inspect_simple_plan(plan,intent)
    required_contract=(unknowns.action_projections,unknowns.provider_computed_pointers,
        unknowns.dependency_pointer_edges,unknowns.output_pointer_producer_sets,
        unknowns.endpoint_multisets,unknowns.endpoint_header_projections,unknowns.endpoint_partial_orders)
    if any(not value for value in required_contract): raise GateError("reviewed unknown/endpoint contract incomplete")
    general_count=inputs.get("general_count")
    if general_count is not None and (type(general_count) is not int or not 2<=general_count<=5): raise GateError("general_count outside reviewed template")
    changes=plan.get("resource_changes",[])
    projections=tuple(sorted((str(rc.get("address")),str(rc.get("mode","managed")),str(rc.get("type","")),
        str(rc.get("provider_name","")),tuple(rc.get("change",{}).get("actions",[])),rc.get("action_reason")) for rc in changes))
    noops=tuple(sorted((str(rc.get("address")),str(rc.get("mode","managed")),str(rc.get("type","")),
        str(rc.get("provider_name",""))) for rc in changes if rc.get("change",{}).get("actions")==["no-op"]))
    expected_shape=None
    projected=None
    if unknowns.shape_projections:
        if type(general_count) is not int: raise GateError("general_count required for reviewed shape")
        shape_intent={"bootstrap":"bootstrap","outputs-only":"populated-noop",
                      "dns-publish":"dns-publish","edge-replace":"edge-replace"}.get(intent)
        if shape_intent is None: raise GateError("intent has no reviewed shape")
        endpoint=2 if general_count in {2,3,4} else 5
        # Middle cardinalities are instantiated from the N=5 endpoint by
        # removing only general indices above N; N=2 retains its independent
        # endpoint capture so fixed-surface drift is cross-checked.
        endpoint=general_count if general_count in {2,5} else 5
        shape_name=f"{shape_intent}-{endpoint}"
        rows={name:_untuple_tree(row) for name,row in unknowns.shape_projections}
        expected_shape=rows.get(shape_name)
        if not isinstance(expected_shape,dict): raise GateError("reviewed per-shape projection missing")
        projected=project_reviewed_plan_shape(plan,f"{shape_intent}-{2 if general_count<5 else 5}")
        def keep(address:str)->bool:
            matches=[int(x) for x in re.findall(r'general-(\d+)',address)]
            return not matches or max(matches)<=general_count
        expected_actions=[]
        for row in expected_shape["action_projections"]:
            if keep(str(row[0])): expected_actions.append(tuple(_tuple_tree(x) for x in row))
        expected_noops=[]
        for row in expected_shape["noop_projections"]:
            if keep(str(row[0])): expected_noops.append(tuple(str(x) for x in row))
        if projections!=tuple(sorted(expected_actions)):
            raise GateError("plan action projection changed")
        if noops!=tuple(sorted(expected_noops)):
            raise GateError("plan no-op projection changed")
    else:
        if projections!=tuple(sorted(unknowns.action_projections)):
            raise GateError("plan action projection changed")
        # Legacy injected unit contracts retain their historical three-column
        # hash projection; production contracts always use per-shape rows.
        legacy=tuple(sorted((str(rc.get("address")),_hex(rc.get("change",{}).get("before")),
            _hex(rc.get("change",{}).get("after"))) for rc in changes if rc.get("change",{}).get("actions")==["no-op"]))
        if legacy!=tuple(sorted(unknowns.noop_projections)):
            raise GateError("plan no-op projection changed")
    drift=plan.get("resource_drift",[])
    if not isinstance(drift,list): raise GateError("resource_drift must be list")
    structural=[]; volatile=[]
    for row in drift:
        if not isinstance(row,dict) or not isinstance(row.get("address"),str): raise GateError("malformed resource drift")
        change=row.get("change",{})
        if not isinstance(change,dict): raise GateError("malformed resource drift change")
        projection={"address":row["address"],"actions":change.get("actions"),"before":change.get("before"),"after":change.get("after")}
        target=volatile if any(k in row["address"] for k in ("nodebalancer","nodebalancer_node")) and set(change.get("changed_paths",())) <= {"/transfer","/node_status","/status"} else structural
        target.append(projection)
    if projected is not None:
        assert isinstance(projected,dict)
        provider_projection=projected["provider_computed_unknowns"]
        dependency_projection=projected["dependency_unknowns"]
        output_projection=projected["output_unknowns"]
        assert isinstance(expected_shape,dict)
        for key,actual in (("provider_computed_unknowns",provider_projection),
                           ("dependency_unknowns",dependency_projection),
                           ("output_unknowns",output_projection)):
            expected=[row for row in expected_shape[key]
                      if not row or not isinstance(row[0],str) or keep(row[0])]
            if canonical_json(actual)!=canonical_json(expected):
                raise GateError(f"plan {key} projection changed")
    else:
        provider_projection=unknowns.provider_computed_pointers
        dependency_projection=unknowns.dependency_pointer_edges
        output_projection=unknowns.output_pointer_producer_sets
    return PlanFacts(facts.intent,facts.effect,facts.managed_addresses,facts.changed_addresses,facts.output_names,
        facts.plan_json_sha256,_hex(provider_projection),
        _hex(dependency_projection),_hex(output_projection),
        _hex(structural),_hex(volatile))

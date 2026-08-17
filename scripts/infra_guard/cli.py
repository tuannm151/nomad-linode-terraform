from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from dataclasses import replace
from pathlib import Path

from .common import (GateError, GATE_LIMITS, ProcessRole, RoleCredentials, RuntimeCommit, RuntimeRoots,
    SafeArtifact, build_role_env, canonical_json, describe_safe_artifact, read_json_object, reject_process_injection,
    rename_noreplace, sha256_file, audit_effective_sources)
from .hcl_policy import ALLOWED_DATA, ALLOWED_RESOURCES, audit_repository
from .plan import (REVIEWED_PLAN_SHAPE_CONTRACT_V1, build_capture_envelope,
    LoopbackProviderLedger, _start_provider_server, acquire_provider_mirror,
    build_unknown_contract, inspect_plan, render_capture_log,
    run_reviewed_shape_harness_netns, system_tool_admission,
    verify_netns_isolation)
from .seal import (ArtifactDescriptor, CheckpointRoot, ReceiptHead, ReceiptLink,
    create_checkpoint_receipt, create_renewal_receipt, create_seal, finalize_receipt_chain,
    read_receipt_chain, validate_approval, verify_receipt_chain, verify_seal, write_receipt_chain)


IMPLEMENTATION_BASE="41b0784d78ed3c56f8b554a14cfb1b7fa9eba673"
_NATIVE_COUNTS={"validation.tftest.hcl":42,"firewalls.tftest.hcl":8,
    "server_pool.tftest.hcl":3,"client_pool.tftest.hcl":5,
    "edge.tftest.hcl":4,"outputs.tftest.hcl":4}
_PROVIDERS={"registry.terraform.io/linode/linode","registry.terraform.io/cloudflare/cloudflare"}


def _repo(path:str)->Path:
    p=Path(path).resolve(strict=True)
    if not (p/".git").exists(): raise GateError("repository root invalid")
    return p


def _runtime_commit(repo:Path)->str:
    expected=os.environ.get("TASK8_EXPECTED_GIT_COMMIT","")
    if len(expected)!=40 or any(c not in "0123456789abcdef" for c in expected): raise GateError("reviewed Task 8 runtime commit unavailable")
    result=subprocess.run(("/usr/bin/git","rev-parse","HEAD"),cwd=repo,env={"PATH":"/usr/bin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1"},stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False)
    actual=result.stdout.decode("ascii","strict").strip()
    if result.returncode or actual!=expected: raise GateError("reviewed Task 8 runtime commit unavailable")
    status=subprocess.run(("/usr/bin/git","status","--porcelain=v1","--untracked-files=normal"),cwd=repo,env={"PATH":"/usr/bin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1"},stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False)
    if status.returncode or status.stdout: raise GateError("runtime worktree must be clean")
    ancestor=subprocess.run(("/usr/bin/git","merge-base","--is-ancestor",IMPLEMENTATION_BASE,actual),cwd=repo,env={"PATH":"/usr/bin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1"},stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False)
    if ancestor.returncode: raise GateError("runtime commit does not descend from implementation base")
    return actual


def _policy(args)->int:
    errors=audit_repository(_repo(args.repo))
    if errors:
        for error in errors: print(f"BLOCKED: {error}",file=sys.stderr)
        return 1
    print("POLICY_OK")
    return 0


def validate_provider_schema(value:object)->None:
    if not isinstance(value,dict) or set(value) not in ({"provider_schemas"},{"format_version","provider_schemas"}) or ("format_version" in value and value["format_version"]!="1.0"): raise GateError("provider schema top level invalid")
    schemas=value["provider_schemas"]
    if not isinstance(schemas,dict) or set(schemas)!=_PROVIDERS: raise GateError("provider schema set changed")
    linode=schemas["registry.terraform.io/linode/linode"]; cloudflare=schemas["registry.terraform.io/cloudflare/cloudflare"]
    for provider in (linode,cloudflare):
        if not isinstance(provider,dict) or not isinstance(provider.get("resource_schemas"),dict) or not isinstance(provider.get("data_source_schemas"),dict): raise GateError("provider schema shape invalid")
    resources=set(linode["resource_schemas"])|set(cloudflare["resource_schemas"])
    data=set(linode["data_source_schemas"])|set(cloudflare["data_source_schemas"])
    if not ALLOWED_RESOURCES.issubset(resources) or not ALLOWED_DATA.issubset(data): raise GateError("production provider schema incomplete")


def validate_native_transcript(raw:bytes)->dict[str,int]:
    if len(raw)>GATE_LIMITS["TERRAFORM_TEST_NDJSON_BYTES"]: raise GateError("native transcript exceeds bound")
    counts={name:0 for name in _NATIVE_COUNTS}; seen=set()
    for number,line in enumerate(raw.splitlines(),1):
        try: event=json.loads(line)
        except Exception as exc: raise GateError(f"native transcript line {number} malformed") from exc
        if not isinstance(event,dict): raise GateError("native transcript event malformed")
        if event.get("type")!="test_run": continue
        run=event.get("test_run")
        if not isinstance(run,dict) or not isinstance(run.get("path"),str) or not isinstance(run.get("run"),str) or run.get("status") not in {"pass","fail","error","skip"}: raise GateError("native run event malformed")
        suite=Path(run["path"]).name; identity=(suite,run["run"])
        if suite not in counts or identity in seen: raise GateError("unexpected/duplicate native run")
        seen.add(identity)
        if run["status"]!="pass": raise GateError("native run did not pass")
        counts[suite]+=1
    if counts!=_NATIVE_COUNTS or sum(counts.values())!=66: raise GateError("native suite/run count changed")
    return counts


def _harness(args)->int:
    repo=_repo(args.repo)
    if os.getuid()==0 or os.getgid()==0: raise GateError("harness caller must be unprivileged")
    tools=_required(("TASK8_TOOL_DIR","TASK8_PYTHON_BIN"))
    terraform=Path(tools["TASK8_TOOL_DIR"])/"terraform"; python=Path(tools["TASK8_PYTHON_BIN"])
    if not terraform.is_absolute() or not python.is_absolute(): raise GateError("harness binaries must be absolute")
    parent_ns=os.readlink("/proc/self/ns/net")
    with tempfile.TemporaryDirectory(prefix="task8-harness-") as td:
        root=Path(td); root.chmod(0o700); spec_path=root/"harness-spec.json"
        mirror=root/"mirror"; harness_root=root/"shapes"
        mirror_env={"HOME":str(root),"TMPDIR":str(root),"PATH":"/usr/bin:/bin",
            "LC_ALL":"C","LANG":"C","TZ":"UTC","TF_IN_AUTOMATION":"1"}
        acquire_provider_mirror(repo,terraform,mirror,mirror_env)
        spec={"schema_version":1,"caller_uid":os.getuid(),"caller_gid":os.getgid(),"parent_netns_token":parent_ns,
            "repo_realpath":str(repo),"python_realpath":str(python.resolve(strict=True)),
            "terraform_realpath":str(terraform.resolve(strict=True)),"mirror_realpath":str(mirror),
            "harness_root_realpath":str(harness_root),"runtime_tmpdir_realpath":str(root)}
        _write_private(spec_path,spec,0o600)
        fragment='test "$#" -ge 3; u=$1; g=$2; case "$u:$g" in *[!0-9:]*|0:*|*:0) exit 70;; esac; shift 2; /usr/sbin/ip link set dev lo up; exec /usr/bin/setpriv --reuid="$u" --regid="$g" --clear-groups --bounding-set=-all --inh-caps=-all --ambient-caps=-all --no-new-privs -- "$@"'
        runpy='import pathlib,runpy,sys; r=pathlib.Path(sys.argv.pop(1)); m=sys.argv.pop(1); r=r.resolve(strict=True); assert r.is_absolute() and m=="scripts.infra_guard.cli"; sys.path.insert(0,str(r)); sys.argv[0]=m; runpy.run_module(m,run_name="__main__",alter_sys=True)'
        argv=("/usr/bin/sudo","-n","--","/usr/bin/unshare","--net","--fork","--kill-child=KILL","--","/bin/dash","-ceu",fragment,"task8-netns",str(os.getuid()),str(os.getgid()),"/usr/bin/env","-i",f"HOME={root}",f"TMPDIR={root}","PATH=/usr/bin:/bin","LC_ALL=C","LANG=C","TZ=UTC","PYTHONNOUSERSITE=1","PYTHONDONTWRITEBYTECODE=1","TASK8_NETNS_INTERNAL=1",str(python),"-I","-B","-c",runpy,str(repo),"scripts.infra_guard.cli","reviewed-shape-harness-netns","--repo",str(repo),"--spec",str(spec_path))
        result=subprocess.run(argv,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=GATE_LIMITS["STATIC_PROVIDER_GATE_SECONDS"],check=False)
        if len(result.stdout)>GATE_LIMITS["REVIEWED_SHAPE_CANDIDATE_BYTES"] or len(result.stderr)>GATE_LIMITS["COMMAND_DIAGNOSTIC_BYTES"]: raise GateError("harness output exceeds bound")
        sys.stdout.buffer.write(result.stdout); sys.stderr.buffer.write(result.stderr)
        return result.returncode


def _internal_harness(args)->int:
    if os.environ.get("TASK8_NETNS_INTERNAL")!="1": raise GateError("internal namespace token required")
    repo=_repo(args.repo); spec=read_json_object(Path(args.spec))
    required={"schema_version","caller_uid","caller_gid","parent_netns_token","repo_realpath","python_realpath","terraform_realpath","mirror_realpath","harness_root_realpath","runtime_tmpdir_realpath"}
    if set(spec)!=required or spec["schema_version"]!=1 or (os.getuid(),os.getgid())!=(spec["caller_uid"],spec["caller_gid"]): raise GateError("harness spec/identity invalid")
    verify_netns_isolation(spec["parent_netns_token"],spec["caller_uid"],spec["caller_gid"])
    terraform=Path(spec["terraform_realpath"]); mirror=Path(spec["mirror_realpath"])
    harness_root=Path(spec["harness_root_realpath"]); runtime_tmpdir=Path(spec["runtime_tmpdir_realpath"])
    if repo!=Path(spec["repo_realpath"]) or any(not path.is_absolute() for path in
            (terraform,mirror,harness_root,runtime_tmpdir)):
        raise GateError("harness path binding invalid")
    ledger=LoopbackProviderLedger()
    linode,linode_thread=_start_provider_server("linode",ledger)
    cloudflare,cloudflare_thread=_start_provider_server("cloudflare",ledger)
    try:
        code,stdout,stderr=run_reviewed_shape_harness_netns(repo,terraform,mirror,harness_root,
            runtime_tmpdir,ledger,int(linode.server_address[1]),int(cloudflare.server_address[1]),
            system_tool_admission())
        sys.stdout.buffer.write(stdout); sys.stderr.buffer.write(stderr)
        return code
    finally:
        for server,thread in ((linode,linode_thread),(cloudflare,cloudflare_thread)):
            server.shutdown(); server.server_close(); thread.join(timeout=5)
            if thread.is_alive(): raise GateError("fake provider server did not stop")


def _required(names:tuple[str,...])->dict[str,str]:
    out={}
    for name in names:
        value=os.environ.get(name)
        if not value: raise GateError(f"required trusted input missing: {name}")
        out[name]=value
    return out


def _paths(intent:str)->dict[str,Path|str]:
    values=_required(("TASK8_ENV_DIR","TASK8_BACKEND_HCL","TASK8_TFVARS_JSON","TASK8_EXPECTED_CLUSTER",
        "TASK8_EXPECTED_DEPLOYMENT","TASK8_PLAN_FILE","TASK8_EXPECTED_LINODE_USERNAME","TASK8_TOOL_DIR"))
    env_dir=Path(values["TASK8_ENV_DIR"])
    if not env_dir.is_absolute() or env_dir.name=="" or env_dir.resolve()!=env_dir or env_dir.parent.name!="environments": raise GateError("environment directory invalid")
    st=env_dir.stat()
    if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode)!=0o700 or st.st_uid!=os.getuid(): raise GateError("environment directory unsafe")
    backend=Path(values["TASK8_BACKEND_HCL"]); tfvars=Path(values["TASK8_TFVARS_JSON"]); plan=Path(values["TASK8_PLAN_FILE"])
    if backend.parent!=env_dir or backend.name!="backend.hcl" or tfvars.parent!=env_dir or tfvars.name!="terraform.private.tfvars.json": raise GateError("environment input location invalid")
    if not plan.is_absolute() or plan.parent.name!=".artifacts": raise GateError("plan must be direct .artifacts child")
    for item in (backend,tfvars):
        if not item.is_file() or item.is_symlink(): raise GateError("environment input unsafe")
    if intent in {"dns-publish","edge-replace"}: _required(("TASK8_DNS_MANIFEST","TASK8_CLOUDFLARE_READ_TOKEN"))
    if intent=="dns-publish":
        extra=_required(("CLOUDFLARE_API_TOKEN","TASK8_PHASE3_POLICY","TASK8_ORIGIN_EVIDENCE","TASK8_ORIGIN_SIGNATURE"))
        if extra["CLOUDFLARE_API_TOKEN"]==os.environ["TASK8_CLOUDFLARE_READ_TOKEN"]: raise GateError("Cloudflare reader/writer must differ")
    elif os.environ.get("CLOUDFLARE_API_TOKEN"): raise GateError("Cloudflare writer is DNS-only")
    return {**values,"env_dir":env_dir,"backend":backend,"tfvars":tfvars,"plan":plan}


def _runtime_roots(root:Path)->RuntimeRoots:
    parts=[]
    for name in ("home","config","cache","data","tmp","tfdata"):
        p=root/name; p.mkdir(mode=0o700); parts.append(p)
    cli=root/"terraform.rc"; cli.write_bytes(b""); cli.chmod(0o600)
    return RuntimeRoots(root,*parts,cli)


def _credentials()->RoleCredentials:
    return RoleCredentials(os.environ.get("LINODE_TOKEN"),os.environ.get("TASK8_CLOUDFLARE_READ_TOKEN"),
        os.environ.get("CLOUDFLARE_API_TOKEN"),os.environ.get("AWS_ACCESS_KEY_ID"),
        os.environ.get("AWS_SECRET_ACCESS_KEY"),os.environ.get("AWS_SESSION_TOKEN"))


def _tf_binary(values:dict[str,Path|str])->Path:
    binary=Path(str(values["TASK8_TOOL_DIR"]))/"terraform"
    st=binary.stat()
    if not binary.is_absolute() or binary.is_symlink() or not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)&0o022 or not os.access(binary,os.X_OK): raise GateError("Terraform binary unsafe")
    result=subprocess.run((str(binary),"version"),env={"PATH":"/usr/bin:/bin","LC_ALL":"C"},stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=60,check=False)
    if result.returncode or result.stdout.splitlines()[:1]!=[b"Terraform v1.15.5"]: raise GateError("Terraform version mismatch")
    return binary


def _call(argv:tuple[str,...],env:dict[str,str],*,stdin:bytes|None=None,limit:int=GATE_LIMITS["TERRAFORM_SHOW_BYTES"])->bytes:
    result=subprocess.run(argv,env=env,input=stdin,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=GATE_LIMITS["SUBPROCESS_TERRAFORM_SECONDS"],check=False)
    if len(result.stdout)>limit or len(result.stderr)>GATE_LIMITS["COMMAND_DIAGNOSTIC_BYTES"]: raise GateError("Terraform output exceeds bound")
    if result.returncode: raise GateError("Terraform command failed")
    return result.stdout


def _tf_context(intent:str):
    reject_process_injection(os.environ); repo=Path(__file__).resolve().parents[2]; commit=_runtime_commit(repo)
    if REVIEWED_PLAN_SHAPE_CONTRACT_V1==b"UNREVIEWED": raise GateError("reviewed shape constant is UNREVIEWED")
    errors=audit_repository(repo)
    if errors: raise GateError(errors[0])
    values=_paths(intent); binary=_tf_binary(values)
    return repo,commit,values,binary


def _pre_plan(args)->int:
    repo,commit,v,binary=_tf_context(args.intent); plan=v["plan"]
    assert isinstance(plan,Path)
    if plan.exists() or plan.is_symlink(): raise GateError("saved plan destination exists")
    with tempfile.TemporaryDirectory(prefix="task8-preplan-") as td:
        root=Path(td); root.chmod(0o700); roots=_runtime_roots(root)
        env=build_role_env(ProcessRole.TERRAFORM_MUTATION,roots,_credentials())
        base=(str(binary),"-chdir=infrastructure")
        _call(base+("init",f'-backend-config={v["backend"]}',"-lockfile=readonly","-input=false"),env)
        if _call(base+("workspace","show"),env).strip()!=b"default": raise GateError("Terraform workspace is not default")
        schema=json.loads(_call(base+("providers","schema","-json"),env,limit=GATE_LIMITS["TERRAFORM_SCHEMA_BYTES"])); validate_provider_schema(schema)
        fd,tmpname=tempfile.mkstemp(prefix=".task8-plan-",dir=plan.parent); os.close(fd); os.unlink(tmpname)
        tmp=Path(tmpname)
        argv=base+("plan","-input=false","-lock=true","-lock-timeout=5m",f'-var-file={v["tfvars"]}',f"-out={tmp}")
        if args.intent=="edge-replace": argv=argv[:-1]+('-replace=module.edge["production"].linode_nodebalancer.ingress',argv[-1])
        try: _call(argv,env)
        except Exception:
            if tmp.exists(): tmp.unlink()
            raise
        tmp.chmod(0o600); rename_noreplace(tmp,plan)
    return 0


def _load_plan(binary:Path,env:dict[str,str],plan:Path)->dict[str,object]:
    raw=_call((str(binary),"-chdir=infrastructure","show","-json",str(plan)),env,limit=GATE_LIMITS["TERRAFORM_SHOW_BYTES"])
    try: value=json.loads(raw)
    except Exception as exc: raise GateError("Terraform plan JSON invalid") from exc
    if not isinstance(value,dict): raise GateError("Terraform plan JSON invalid")
    return value


def _write_private(path:Path,value:dict[str,object],mode:int)->None:
    raw=canonical_json(value); fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),mode)
    try: os.write(fd,raw); os.fsync(fd)
    finally: os.close(fd)


def _post_plan(args)->int:
    repo,commit,v,binary=_tf_context(args.intent); plan=v["plan"]; assert isinstance(plan,Path)
    with tempfile.TemporaryDirectory(prefix="task8-postplan-") as td:
        root=Path(td); root.chmod(0o700); roots=_runtime_roots(root); env=build_role_env(ProcessRole.TERRAFORM_MUTATION,roots,_credentials())
        schema=json.loads(_call((str(binary),"-chdir=infrastructure","providers","schema","-json"),env,limit=GATE_LIMITS["TERRAFORM_SCHEMA_BYTES"])); validate_provider_schema(schema)
        tfvars=read_json_object(v["tfvars"]); unknowns=build_unknown_contract(schema,repo/"infrastructure"/"main.tf")
        plan_value=_load_plan(binary,env,plan); facts=inspect_plan(plan_value,args.intent,tfvars,unknowns)
        try:
            state=json.loads(_call((str(binary),"-chdir=infrastructure","state","pull"),env,limit=GATE_LIMITS["TERRAFORM_STATE_BYTES"]))
            aggregate=json.loads(_call((str(binary),"-chdir=infrastructure","output","-json"),env))
            if not isinstance(state,dict) or type(state.get("serial")) is not int or not isinstance(state.get("lineage"),str) or not isinstance(aggregate,dict): raise GateError("state identity invalid")
            persisted={k:v.get("value") for k,v in state.get("outputs",{}).items()}
            output_values={k:v.get("value") for k,v in aggregate.items()}
            if persisted!=output_values: raise GateError("state/output projection mismatch")
            output_hash=hashlib.sha256(canonical_json(persisted)).hexdigest(); state_hash=hashlib.sha256(canonical_json(state)).hexdigest()
            identity={"workspace":"default","lineage":state["lineage"],"serial":state["serial"],"terraform_version":state.get("terraform_version"),"persisted_outputs_sha256":output_hash,"state_sha256":state_hash}
            state_before={"present":True,"workspace":"default","lineage":state["lineage"],"serial":state["serial"],"persisted_outputs_sha256":output_hash,"state_sha256":state_hash,"identity_sha256":hashlib.sha256(canonical_json(identity)).hexdigest()}
        except GateError:
            if args.intent!="bootstrap": raise
            state_before={"present":False,"workspace":"default","lineage":None,"serial":None,"persisted_outputs_sha256":None,"state_sha256":None,"identity_sha256":None}
    backend_text=Path(v["backend"]).read_text()
    matches=dict(re.findall(r'(?m)^\s*(bucket|key|region|s3)\s*=\s*"([^"]+)"\s*$',backend_text))
    if set(matches)!={"bucket","key","region","s3"}: raise GateError("backend identity schema invalid")
    backend_identity={"bucket":matches["bucket"],"key":matches["key"],"region":matches["region"],"s3_endpoint":matches["s3"]}
    now=datetime.now(timezone.utc).replace(microsecond=0)
    evidence={"schema_version":1,"intent":args.intent,"git_commit":commit,"plan_json_sha256":facts.plan_json_sha256,"changed_addresses":list(facts.changed_addresses),"state_before":state_before}
    evidence_path=Path(str(plan)+".evidence.json"); _write_private(evidence_path,evidence,0o400)
    source_hash=hashlib.sha256(canonical_json(audit_effective_sources(repo))).hexdigest()
    env_identity=hashlib.sha256(canonical_json({"env_dir":str(v["env_dir"]),"backend":str(v["backend"]),"tfvars":str(v["tfvars"])})).hexdigest()
    files={"backend_hcl_sha256":sha256_file(Path(v["backend"])),"tfvars_json_sha256":sha256_file(Path(v["tfvars"])),"plan_sha256":sha256_file(plan),"plan_json_sha256":facts.plan_json_sha256,"evidence_sha256":sha256_file(evidence_path),"environment_identity_sha256":env_identity,"effective_sources_sha256":source_hash,"provider_schema_projection_sha256":unknowns.provider_schema_projection_sha256,"configuration_dependency_graph_sha256":unknowns.configuration_dependency_graph_sha256,"reviewed_plan_shape_contract_sha256":unknowns.reviewed_plan_shape_contract_sha256,"provider_computed_unknowns_sha256":facts.provider_computed_unknowns_sha256,"dependency_unknowns_sha256":facts.dependency_unknowns_sha256,"output_unknowns_sha256":facts.output_unknowns_sha256,"normal_drift_structural_sha256":facts.normal_drift_structural_sha256,"normal_drift_volatile_sha256":facts.normal_drift_volatile_sha256,"refresh_structural_projection_sha256":facts.normal_drift_structural_sha256,"refresh_volatile_projection_sha256":facts.normal_drift_volatile_sha256,"cloudflare_ranges_sha256":hashlib.sha256(canonical_json([])).hexdigest(),"edge_firewall_live_sha256":hashlib.sha256(canonical_json([])).hexdigest(),"dns_manifest_sha256":None,"dns_manifest_snapshot_sha256":None,"dns_manifest_snapshot_basename":None,"phase3_policy_sha256":None,"phase3_policy_snapshot_sha256":None,"phase3_policy_snapshot_basename":None,"origin_evidence_sha256":None,"origin_signature_sha256":None}
    seal=create_seal({"intent":args.intent,"created_at":now,"git_commit":commit,"plan_effect":facts.effect,"cluster":str(v["TASK8_EXPECTED_CLUSTER"]),"deployment":str(v["TASK8_EXPECTED_DEPLOYMENT"]),"linode_username":str(v["TASK8_EXPECTED_LINODE_USERNAME"]),"cloudflare_reader_token_id":None,"terraform_cloudflare_reader_mapped":False,"state_before":state_before,"backend_identity":backend_identity,"files":files})
    _write_private(Path(str(plan)+".seal.json"),seal,0o400)
    return 0


def _pre_apply(args)->int:
    repo,commit,v,binary=_tf_context(args.intent); plan=v["plan"]; assert isinstance(plan,Path)
    seal_path=Path(str(plan)+".seal.json"); seal=read_json_object(seal_path); now=datetime.now(timezone.utc)
    verify_seal(seal,{"intent":args.intent,"git_commit":commit},now)
    files=seal.get("files")
    if not isinstance(files,dict) or files.get("plan_sha256")!=sha256_file(plan): raise GateError("sealed plan hash changed")
    approval_path=Path(args.approval); approval=read_json_object(approval_path); validate_approval(approval,seal,canonical_json(seal),now)
    if args.intent=="dns-publish":
        receipt_path=_required(("TASK8_CONTROLLER_EVIDENCE","TASK8_RECEIPT_CHAIN_MANIFEST"))
        if approval["output_receipt_path_sha256"]!=hashlib.sha256(receipt_path["TASK8_CONTROLLER_EVIDENCE"].encode()).hexdigest() or approval["output_chain_manifest_path_sha256"]!=hashlib.sha256(receipt_path["TASK8_RECEIPT_CHAIN_MANIFEST"].encode()).hexdigest(): raise GateError("approval output path mismatch")
    with tempfile.TemporaryDirectory(prefix="task8-preapply-") as td:
        root=Path(td); root.chmod(0o700); roots=_runtime_roots(root); env=build_role_env(ProcessRole.TERRAFORM_MUTATION,roots,_credentials())
        plan_json=_load_plan(binary,env,plan)
    if hashlib.sha256(canonical_json(plan_json)).hexdigest()!=seal.get("plan_json_sha256"): raise GateError("saved plan changed")
    print("ALREADY_CURRENT" if seal.get("plan_effect")=="already-current" else "MUTATING")
    return 0


def _post_apply(args)->int:
    repo,commit,v,binary=_tf_context(args.intent)
    with tempfile.TemporaryDirectory(prefix="task8-postapply-") as td:
        root=Path(td); root.chmod(0o700); roots=_runtime_roots(root); env=build_role_env(ProcessRole.TERRAFORM_READ_ONLY,roots,_credentials())
        state=json.loads(_call((str(binary),"-chdir=infrastructure","state","pull"),env,limit=GATE_LIMITS["TERRAFORM_STATE_BYTES"]))
        outputs=json.loads(_call((str(binary),"-chdir=infrastructure","output","-json"),env))
    if not isinstance(state,dict) or type(state.get("serial")) is not int or not isinstance(outputs,dict): raise GateError("post-apply state/output invalid")
    receipt=Path(os.environ.get("TASK8_CONTROLLER_EVIDENCE",str(v["plan"])+".post-apply.json"))
    _write_private(receipt,{"schema_version":1,"intent":args.intent,"runtime_commit":commit,"state_serial":state["serial"],"outputs_sha256":hashlib.sha256(canonical_json(outputs)).hexdigest(),"created_at":datetime.now(timezone.utc).isoformat().replace("+00:00","Z")},0o600)
    return 0


def _read_only_operation(args)->int:
    reject_process_injection(os.environ); repo=Path(__file__).resolve().parents[2]; commit=_runtime_commit(repo)
    def artifact(path:Path,kind:str)->SafeArtifact:
        if path.parent.name!=".artifacts": raise GateError("artifact must be direct .artifacts child")
        return describe_safe_artifact(path,path.parent,kind,{0o400,0o600})
    if args.command=="finalize-receipt-chain":
        vals=_required(("TASK8_PRIOR_CONTROLLER_EVIDENCE","TASK8_ORPHAN_ORIGIN_EVIDENCE","TASK8_ORPHAN_ORIGIN_SIGNATURE","TASK8_RECOVERY_ORIGIN_EVIDENCE","TASK8_RECOVERY_ORIGIN_SIGNATURE","TASK8_NEW_RECEIPT_CHAIN_MANIFEST"))
        orphan=artifact(Path(vals["TASK8_PRIOR_CONTROLLER_EVIDENCE"]),"renewal-receipt")
        prior=artifact(Path(os.environ["TASK8_RECEIPT_CHAIN_MANIFEST"]),"prior-active-manifest") if os.environ.get("TASK8_RECEIPT_CHAIN_MANIFEST") else None
        approval=artifact(Path(os.environ["TASK8_RECEIPT_RECOVERY_APPROVAL"]),"recovery-approval") if os.environ.get("TASK8_RECEIPT_RECOVERY_APPROVAL") else None
        finalize_receipt_chain(orphan,prior,artifact(Path(vals["TASK8_ORPHAN_ORIGIN_EVIDENCE"]),"origin-evidence"),artifact(Path(vals["TASK8_ORPHAN_ORIGIN_SIGNATURE"]),"origin-sshsig"),artifact(Path(vals["TASK8_RECOVERY_ORIGIN_EVIDENCE"]),"origin-evidence"),artifact(Path(vals["TASK8_RECOVERY_ORIGIN_SIGNATURE"]),"origin-sshsig"),Path(vals["TASK8_NEW_RECEIPT_CHAIN_MANIFEST"]),approval,datetime.now(timezone.utc))
        return 0
    values=_required(("TASK8_RECEIPT_CHAIN_MANIFEST","TASK8_ORIGIN_EVIDENCE","TASK8_ORIGIN_SIGNATURE"))
    chain_path=Path(values["TASK8_RECEIPT_CHAIN_MANIFEST"]); chain_artifact=artifact(chain_path,"prior-active-manifest")
    manifest=read_receipt_chain(chain_path,chain_path.parent); head=artifact(chain_path.parent/manifest.head.relative_path,"apply-receipt")
    verify_receipt_chain(manifest,head,RuntimeCommit(IMPLEMENTATION_BASE,commit,commit),datetime.now(timezone.utc),allow_head_expired_for_auth=args.command!="verify-publication")
    evidence=artifact(Path(values["TASK8_ORIGIN_EVIDENCE"]),"origin-evidence"); signature=artifact(Path(values["TASK8_ORIGIN_SIGNATURE"]),"origin-sshsig")
    if evidence.sha256==manifest.links[-1].origin_evidence_sha256 or signature.sha256==manifest.links[-1].origin_signature_sha256: raise GateError("fresh receipt evidence required")
    if args.command=="verify-publication":
        print("PUBLICATION_OK"); return 0
    vals=_required(("TASK8_CONTROLLER_EVIDENCE","TASK8_NEW_RECEIPT_CHAIN_MANIFEST"))
    receipt_path=Path(vals["TASK8_CONTROLLER_EVIDENCE"]); new_path=Path(vals["TASK8_NEW_RECEIPT_CHAIN_MANIFEST"])
    now=datetime.now(timezone.utc).replace(microsecond=0); prior_link=manifest.links[-1]
    if args.command=="renew-publication-receipt":
        receipt=create_renewal_receipt({"receipt_sha256":head.sha256},{"created_at":now,"prior_receipt_sha256":head.sha256,"runtime_commit":commit,"cluster":manifest.cluster,"deployment":manifest.deployment,"dns_manifest_sha256":manifest.current_dns_manifest_sha256,"current_policy_sha256":prior_link.current_policy_sha256,"origin_evidence_sha256":evidence.sha256,"origin_signature_sha256":signature.sha256})
        _write_private(receipt_path,receipt,0o600); receipt_artifact=artifact(receipt_path,"renewal-receipt")
        link=ReceiptLink(manifest.active_depth,"renewal",now,now.replace(microsecond=0)+timedelta(seconds=3600),receipt_artifact.sha256,head.sha256,chain_artifact.sha256,None,None,None,None,None,manifest.current_dns_manifest_sha256,prior_link.current_policy_sha256,prior_link.policy_epoch_start_sequence,prior_link.current_policy_authorization_kind,prior_link.current_policy_authorization_sha256,evidence.sha256,signature.sha256)
        descriptor=ArtifactDescriptor(receipt_artifact.sha256,receipt_path.name,receipt_path.name,"renewal-receipt",receipt_artifact.size_bytes,"0600")
        new=replace(manifest,created_at=now,active_depth=manifest.active_depth+1,cumulative_receipt_count=manifest.cumulative_receipt_count+1,head=ReceiptHead(receipt_artifact.sha256,receipt_path.name),prior_chain_manifest_sha256=chain_artifact.sha256,links=manifest.links+(link,),artifacts_by_sha256=tuple(sorted(manifest.artifacts_by_sha256+((receipt_artifact.sha256,descriptor),))))
    else:
        approval_path=Path(_required(("TASK8_CHECKPOINT_APPROVAL",))["TASK8_CHECKPOINT_APPROVAL"]); approval=artifact(approval_path,"checkpoint-approval")
        receipt=create_checkpoint_receipt(manifest,{"created_at":now,"runtime_commit":commit,"prior_receipt_sha256":head.sha256,"prior_chain_manifest_sha256":chain_artifact.sha256,"origin_evidence_sha256":evidence.sha256,"origin_signature_sha256":signature.sha256,"approval_sha256":approval.sha256})
        _write_private(receipt_path,receipt,0o600); receipt_artifact=artifact(receipt_path,"checkpoint-receipt")
        commitment=hashlib.sha256(canonical_json({"domain":"task8-publication-checkpoint-v1","prior_history_commitment_sha256":manifest.history_commitment_sha256,"checkpoint_receipt_sha256":receipt_artifact.sha256})).hexdigest()
        root=CheckpointRoot(manifest.history_commitment_sha256,chain_artifact.sha256,chain_path.name,head.sha256,manifest.repo_commit,manifest.segment_index,manifest.active_depth,manifest.cumulative_receipt_count)
        link=ReceiptLink(0,"checkpoint",now,now.replace(microsecond=0)+timedelta(seconds=3600),receipt_artifact.sha256,None,chain_artifact.sha256,chain_artifact.sha256,None,None,None,approval.sha256,manifest.current_dns_manifest_sha256,prior_link.current_policy_sha256,0,"checkpoint-approval",approval.sha256,evidence.sha256,signature.sha256)
        descriptor=ArtifactDescriptor(receipt_artifact.sha256,receipt_path.name,receipt_path.name,"checkpoint-receipt",receipt_artifact.size_bytes,"0600")
        new=replace(manifest,created_at=now,segment_index=manifest.segment_index+1,active_depth=1,cumulative_receipt_count=manifest.cumulative_receipt_count+1,history_commitment_sha256=commitment,checkpoint_root=root,head=ReceiptHead(receipt_artifact.sha256,receipt_path.name),prior_chain_manifest_sha256=chain_artifact.sha256,links=(link,),artifacts_by_sha256=((receipt_artifact.sha256,descriptor),))
    write_receipt_chain(new,new_path)
    return 0


def parser()->argparse.ArgumentParser:
    p=argparse.ArgumentParser(prog="scripts.infra_guard.cli")
    sub=p.add_subparsers(dest="command",required=True)
    policy=sub.add_parser("policy"); policy.add_argument("--repo",required=True); policy.set_defaults(func=_policy)
    harness=sub.add_parser("reviewed-shape-harness"); harness.add_argument("--repo",required=True); harness.set_defaults(func=_harness)
    internal=sub.add_parser("reviewed-shape-harness-netns"); internal.add_argument("--repo",required=True); internal.add_argument("--spec",required=True); internal.set_defaults(func=_internal_harness)
    for name,func in (("pre-plan",_pre_plan),("post-plan",_post_plan),("post-apply",_post_apply)):
        q=sub.add_parser(name); q.add_argument("--intent",required=True,choices=("bootstrap","outputs-only","dns-publish","edge-replace")); q.set_defaults(func=func)
    q=sub.add_parser("pre-apply"); q.add_argument("--intent",required=True,choices=("bootstrap","outputs-only","dns-publish","edge-replace")); q.add_argument("--approval",required=True); q.set_defaults(func=_pre_apply)
    for name in ("renew-publication-receipt","checkpoint-publication-receipt","finalize-receipt-chain","verify-publication"):
        q=sub.add_parser(name); q.set_defaults(func=_read_only_operation)
    return p


def main(argv:list[str]|None=None)->int:
    try:
        args=parser().parse_args(argv)
        return args.func(args)
    except GateError as exc:
        print(f"BLOCKED: {exc}",file=sys.stderr)
        return 1


if __name__=="__main__": raise SystemExit(main())

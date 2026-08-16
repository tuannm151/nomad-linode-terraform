from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
from dataclasses import dataclass, fields, is_dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from .common import (GATE_LIMITS, GateError, RuntimeCommit, SafeArtifact,
    canonical_json, open_scoped_regular, read_json_object, rename_noreplace)


@dataclass(frozen=True)
class ArtifactDescriptor:
    sha256:str; relative_path:str; basename:str; artifact_kind:str; size_bytes:int; mode:Literal["0400","0600"]
@dataclass(frozen=True)
class ReceiptHead: receipt_sha256:str; relative_path:str
@dataclass(frozen=True)
class CheckpointRoot:
    prior_history_commitment_sha256:str; predecessor_manifest_sha256:str
    predecessor_manifest_relative_path:str; predecessor_head_receipt_sha256:str
    predecessor_repo_commit:str; predecessor_segment_index:int; predecessor_active_depth:int
    predecessor_cumulative_receipt_count:int
@dataclass(frozen=True)
class ReceiptLink:
    sequence:int; receipt_kind:Literal["apply","renewal","checkpoint"]; created_at:datetime; expires_at:datetime
    receipt_sha256:str; prior_receipt_sha256:str|None; prior_chain_manifest_sha256:str|None
    predecessor_segment_manifest_sha256:str|None; plan_sha256:str|None; seal_sha256:str|None
    post_plan_evidence_sha256:str|None; human_approval_sha256:str|None; dns_manifest_sha256:str
    current_policy_sha256:str; policy_epoch_start_sequence:int
    current_policy_authorization_kind:Literal["apply-approval","policy-change-approval","checkpoint-approval"]
    current_policy_authorization_sha256:str; origin_evidence_sha256:str; origin_signature_sha256:str
@dataclass(frozen=True)
class ReceiptChainManifest:
    schema_version:Literal[1]; manifest_kind:Literal["task8-publication-receipt-chain"]
    created_at:datetime; repo_commit:str; cluster:str; deployment:str; segment_index:int
    active_depth:int; cumulative_receipt_count:int; history_commitment_sha256:str
    checkpoint_root:CheckpointRoot|None; head:ReceiptHead; original_apply_receipt_sha256:str
    original_dns_manifest_sha256:str; current_dns_manifest_sha256:str
    prior_chain_manifest_sha256:str|None; links:tuple[ReceiptLink,...]
    artifacts_by_sha256:tuple[tuple[str,ArtifactDescriptor],...]


@dataclass(frozen=True)
class MutationWindow:
    apply_authorized_at: datetime
    apply_started_at: datetime
    monotonic_started_at: float
    monotonic_deadline: float
    minimum_expiry_remaining_at_start_seconds: int


@dataclass(frozen=True)
class MutationCompletion:
    apply_authorized_at: datetime
    apply_started_at: datetime
    created_at: datetime
    apply_post_elapsed_seconds: int
    minimum_expiry_remaining_at_start_seconds: int
    minimum_expiry_remaining_at_receipt_seconds: int


def _aware_utc(value:datetime,name:str)->datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise GateError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def authorize_mutation_window(now:datetime,monotonic_now:float,
        applicable_expiries:tuple[datetime,...])->MutationWindow:
    instant=_aware_utc(now,"apply authorization instant")
    if not applicable_expiries or not isinstance(monotonic_now,(int,float)) or not math.isfinite(monotonic_now):
        raise GateError("mutation authorization inputs invalid")
    remaining=[]
    for expiry in applicable_expiries:
        remaining.append(math.floor((_aware_utc(expiry,"applicable expiry")-instant).total_seconds()))
    minimum=min(remaining)
    if minimum<GATE_LIMITS["MUTATING_PREAPPLY_MIN_REMAINING_SECONDS"]:
        raise GateError("mutation authorization retains less than 2100 seconds")
    start=float(monotonic_now)
    return MutationWindow(instant,instant,start,start+GATE_LIMITS["APPLY_POST_RECEIPT_SECONDS"],minimum)


def finalize_mutation_window(window:MutationWindow,created_at:datetime,
        monotonic_now:float,applicable_expiries:tuple[datetime,...])->MutationCompletion:
    created=_aware_utc(created_at,"receipt creation instant")
    if created<window.apply_started_at or not isinstance(monotonic_now,(int,float)) or not math.isfinite(monotonic_now):
        raise GateError("mutation chronology invalid")
    elapsed=math.ceil(float(monotonic_now)-window.monotonic_started_at)
    wall_elapsed=math.ceil((created-window.apply_started_at).total_seconds())
    if elapsed<0 or elapsed>GATE_LIMITS["APPLY_POST_RECEIPT_SECONDS"] or wall_elapsed>GATE_LIMITS["APPLY_POST_RECEIPT_SECONDS"] or float(monotonic_now)>window.monotonic_deadline:
        raise GateError("apply/post-receipt deadline exceeded")
    if not applicable_expiries:
        raise GateError("receipt expiry set missing")
    remaining=min(math.floor((_aware_utc(expiry,"applicable expiry")-created).total_seconds())
                  for expiry in applicable_expiries)
    if remaining<GATE_LIMITS["POST_APPLY_FINAL_MARGIN_SECONDS"]:
        raise GateError("receipt final expiry margin below 300 seconds")
    return MutationCompletion(window.apply_authorized_at,window.apply_started_at,created,
        elapsed,window.minimum_expiry_remaining_at_start_seconds,remaining)


_SEAL_CONTEXT_KEYS={"intent","created_at","git_commit","plan_effect","cluster","deployment",
    "linode_username","cloudflare_reader_token_id","terraform_cloudflare_reader_mapped",
    "state_before","backend_identity","files"}
_STATE_KEYS={"present","workspace","lineage","serial","persisted_outputs_sha256","state_sha256","identity_sha256"}
_BACKEND_KEYS={"bucket","key","region","s3_endpoint"}
_FILE_KEYS={"backend_hcl_sha256","tfvars_json_sha256","plan_sha256","plan_json_sha256","evidence_sha256",
    "environment_identity_sha256","effective_sources_sha256","provider_schema_projection_sha256",
    "configuration_dependency_graph_sha256","reviewed_plan_shape_contract_sha256","provider_computed_unknowns_sha256",
    "dependency_unknowns_sha256","output_unknowns_sha256","normal_drift_structural_sha256",
    "normal_drift_volatile_sha256","refresh_structural_projection_sha256","refresh_volatile_projection_sha256",
    "cloudflare_ranges_sha256","edge_firewall_live_sha256","dns_manifest_sha256","dns_manifest_snapshot_sha256",
    "dns_manifest_snapshot_basename","phase3_policy_sha256","phase3_policy_snapshot_sha256",
    "phase3_policy_snapshot_basename","origin_evidence_sha256","origin_signature_sha256"}
_APPROVAL_KEYS={"schema_version","approved","approved_by","approved_at","expires_at","intent","plan_effect",
    "cluster","deployment","git_commit","plan_sha256","seal_sha256","state_identity_sha256",
    "normal_drift_structural_sha256","normal_drift_volatile_sha256","phase3_policy_sha256",
    "origin_evidence_sha256","origin_signature_sha256","output_receipt_path_sha256",
    "output_chain_manifest_path_sha256","acknowledged_downtime"}


def _stamp(dt:datetime)->str:
    if dt.tzinfo is None: raise GateError("timestamp must be timezone-aware")
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00","Z")
def _parse(value:object)->datetime:
    if not isinstance(value,str) or not value.endswith("Z"): raise GateError("invalid RFC3339 timestamp")
    try: dt=datetime.fromisoformat(value[:-1]+"+00:00")
    except ValueError as exc: raise GateError("invalid RFC3339 timestamp") from exc
    if dt.microsecond: raise GateError("timestamp must use seconds")
    return dt


def create_seal(context:dict[str,object])->dict[str,object]:
    if set(context)!=_SEAL_CONTEXT_KEYS: raise GateError("seal context schema invalid")
    created=context["created_at"]
    if not isinstance(created,datetime): raise GateError("created_at must be datetime")
    if context["intent"] not in {"bootstrap","outputs-only","dns-publish","edge-replace"}: raise GateError("invalid intent")
    commit=context["git_commit"]
    if not isinstance(commit,str) or len(commit)!=40 or any(c not in "0123456789abcdef" for c in commit): raise GateError("invalid runtime commit")
    if context["plan_effect"] not in {"mutating","already-current"} or (context["plan_effect"]=="already-current" and context["intent"]!="outputs-only"): raise GateError("seal plan effect invalid")
    if not all(isinstance(context[x],str) and context[x] for x in ("cluster","deployment","linode_username")): raise GateError("seal identity invalid")
    if context["cloudflare_reader_token_id"] is not None and not isinstance(context["cloudflare_reader_token_id"],str): raise GateError("reader identity invalid")
    if type(context["terraform_cloudflare_reader_mapped"]) is not bool: raise GateError("reader mapping invalid")
    state=context["state_before"]
    if not isinstance(state,dict) or set(state)!=_STATE_KEYS or type(state["present"]) is not bool or state["workspace"]!="default": raise GateError("state-before schema invalid")
    if state["present"]:
        if not isinstance(state["lineage"],str) or type(state["serial"]) is not int or state["serial"]<0 or any(not isinstance(state[x],str) or len(state[x])!=64 for x in ("persisted_outputs_sha256","state_sha256","identity_sha256")): raise GateError("present state identity invalid")
    elif any(state[x] is not None for x in ("lineage","serial","persisted_outputs_sha256","state_sha256","identity_sha256")): raise GateError("absent state identity invalid")
    backend=context["backend_identity"]
    if not isinstance(backend,dict) or set(backend)!=_BACKEND_KEYS or not all(isinstance(backend[x],str) and backend[x] for x in _BACKEND_KEYS) or not str(backend["s3_endpoint"]).startswith("https://") or not str(backend["s3_endpoint"]).endswith(".linodeobjects.com"): raise GateError("backend identity invalid")
    file_values=context["files"]
    if not isinstance(file_values,dict) or set(file_values)!=_FILE_KEYS: raise GateError("seal file table invalid")
    for key,value in file_values.items():
        if value is not None and (not isinstance(value,str) or (not key.endswith("_basename") and len(value)!=64)): raise GateError("seal file binding invalid")
    out={k:v for k,v in context.items() if k!="created_at"}
    out.update(schema_version=1,created_at=_stamp(created),expires_at=_stamp(created+timedelta(seconds=GATE_LIMITS["SEAL_TTL_SECONDS"])))
    return out


def verify_seal(seal:dict[str,object],context:dict[str,object],now:datetime)->None:
    if seal.get("schema_version")!=1 or _parse(seal.get("expires_at"))<now: raise GateError("seal expired or malformed")
    for key,value in context.items():
        if seal.get(key)!=value: raise GateError(f"seal mismatch: {key}")
    if _parse(seal["expires_at"])-_parse(seal["created_at"])!=timedelta(seconds=7200): raise GateError("seal lifetime changed")


def validate_approval(approval:dict[str,object],seal:dict[str,object],seal_bytes:bytes,now:datetime)->None:
    if set(approval)!=_APPROVAL_KEYS or approval.get("schema_version")!=1 or approval.get("approved") is not True or not isinstance(approval.get("approved_by"),str) or not approval["approved_by"]: raise GateError("approval schema invalid")
    for key in ("intent","plan_effect","cluster","deployment","git_commit"):
        if approval.get(key)!=seal.get(key): raise GateError(f"approval does not bind seal {key}")
    files=seal.get("files")
    state=seal.get("state_before")
    if not isinstance(files,dict) or not isinstance(state,dict): raise GateError("sealed bindings missing")
    bindings={"plan_sha256":files.get("plan_sha256"),"state_identity_sha256":state.get("identity_sha256"),
        "normal_drift_structural_sha256":files.get("normal_drift_structural_sha256"),
        "normal_drift_volatile_sha256":files.get("normal_drift_volatile_sha256"),
        "phase3_policy_sha256":files.get("phase3_policy_sha256"),"origin_evidence_sha256":files.get("origin_evidence_sha256"),
        "origin_signature_sha256":files.get("origin_signature_sha256")}
    if any(approval.get(key)!=value for key,value in bindings.items()): raise GateError("approval artifact binding mismatch")
    if approval.get("acknowledged_downtime") is not (seal.get("intent")=="edge-replace"): raise GateError("downtime acknowledgement invalid")
    if seal.get("intent")=="dns-publish":
        if any(not isinstance(approval.get(key),str) or len(approval[key])!=64 for key in ("output_receipt_path_sha256","output_chain_manifest_path_sha256")): raise GateError("publication output path approval missing")
    elif approval.get("output_receipt_path_sha256") is not None or approval.get("output_chain_manifest_path_sha256") is not None: raise GateError("unexpected output path approval")
    if approval.get("intent")!=seal.get("intent") or approval.get("git_commit")!=seal.get("git_commit"):
        raise GateError("approval does not bind seal")
    if approval.get("seal_sha256")!=hashlib.sha256(seal_bytes).hexdigest(): raise GateError("approval seal hash mismatch")
    approved=_parse(approval.get("approved_at")); expires=_parse(approval.get("expires_at"))
    if approved<_parse(seal.get("created_at")) or expires-approved!=timedelta(seconds=GATE_LIMITS["APPROVAL_TTL_SECONDS"]) or approved>now or expires<now:
        raise GateError("approval timing invalid")


def create_apply_receipt(context:dict[str,object])->dict[str,object]:
    created=context.get("created_at")
    if not isinstance(created,datetime): raise GateError("receipt creation instant required")
    if not context.get("runtime_commit") or not context.get("dns_manifest_sha256"): raise GateError("apply receipt binding incomplete")
    out={k:v for k,v in context.items() if k!="created_at"}
    out.update(schema_version=1,receipt_kind="apply",created_at=_stamp(created),expires_at=_stamp(created+timedelta(seconds=3600)))
    return out
def create_renewal_receipt(prior:dict[str,object],context:dict[str,object])->dict[str,object]:
    created=context.get("created_at")
    if not isinstance(created,datetime): raise GateError("receipt creation instant required")
    if prior.get("receipt_sha256")!=context.get("prior_receipt_sha256"): raise GateError("renewal predecessor mismatch")
    out={k:v for k,v in context.items() if k!="created_at"}; out.update(schema_version=1,receipt_kind="renewal",created_at=_stamp(created),expires_at=_stamp(created+timedelta(seconds=3600)))
    return out
def create_checkpoint_receipt(prior:ReceiptChainManifest,context:dict[str,object])->dict[str,object]:
    if prior.active_depth<GATE_LIMITS["RECEIPT_CHECKPOINT_AT_DEPTH"] or prior.active_depth>=GATE_LIMITS["RECEIPT_ACTIVE_SEGMENT_MAX_DEPTH"]: raise GateError("checkpoint depth invalid")
    created=context.get("created_at")
    if not isinstance(created,datetime): raise GateError("receipt creation instant required")
    out={k:v for k,v in context.items() if k!="created_at"}; out.update(schema_version=1,receipt_kind="checkpoint",checkpoint_kind="depth-rollover",created_at=_stamp(created),expires_at=_stamp(created+timedelta(seconds=3600)))
    return out


def _wire(value:object)->object:
    if isinstance(value,datetime): return _stamp(value)
    if is_dataclass(value): return {f.name:_wire(getattr(value,f.name)) for f in fields(value)}
    if isinstance(value,tuple): return [_wire(x) for x in value]
    return value


_DESCRIPTOR_KEYS={f.name for f in fields(ArtifactDescriptor)}
_LINK_KEYS={f.name for f in fields(ReceiptLink)}
_ROOT_KEYS={f.name for f in fields(CheckpointRoot)}
_MANIFEST_KEYS={f.name for f in fields(ReceiptChainManifest)}


def _exact(value:object,keys:set[str],name:str)->dict[str,object]:
    if not isinstance(value,dict) or set(value)!=keys: raise GateError(f"{name} schema invalid")
    return value


def _descriptor(value:object)->ArtifactDescriptor:
    row=_exact(value,_DESCRIPTOR_KEYS,"artifact descriptor")
    if not isinstance(row["sha256"],str) or not re.fullmatch(r"[0-9a-f]{64}",row["sha256"]) or row["mode"] not in {"0400","0600"} or type(row["size_bytes"]) is not int or row["size_bytes"]<1: raise GateError("artifact descriptor value invalid")
    rel=row["relative_path"]
    if (not isinstance(rel,str) or Path(rel).is_absolute()
            or Path(rel).parts != (".artifacts",row["basename"])
            or not isinstance(row["basename"],str) or row["basename"] in {"",".",".."}
            or "/" in row["basename"] or "\\" in row["basename"]):
        raise GateError("artifact descriptor path invalid")
    modes={
        "seal":"0400","post-plan-evidence":"0400","dns-manifest-snapshot":"0400",
        "phase3-policy-snapshot":"0400","plan":"0600","apply-approval":"0600",
        "policy-change-approval":"0600","checkpoint-approval":"0600","recovery-approval":"0600",
        "origin-evidence":"0600","origin-sshsig":"0600","apply-receipt":"0600",
        "renewal-receipt":"0600","checkpoint-receipt":"0600","prior-active-manifest":"0600",
        "predecessor-segment-manifest":"0600",
    }
    if row["artifact_kind"] not in modes or row["mode"]!=modes[row["artifact_kind"]]:
        raise GateError("artifact descriptor kind/mode invalid")
    return ArtifactDescriptor(**row)


def _descriptor_limit(kind:str)->int:
    if kind=="plan": return GATE_LIMITS["TERRAFORM_PLAN_BYTES"]
    if kind=="origin-sshsig": return GATE_LIMITS["SSHSIG_BYTES"]
    return GATE_LIMITS["PRIVATE_JSON_BYTES"]


def _authenticate_descriptor(descriptor:ArtifactDescriptor,artifacts_dir:Path)->tuple[int,int]:
    path=artifacts_dir/descriptor.basename
    with open_scoped_regular(path,artifacts_dir) as stream:
        before=os.fstat(stream.fileno())
        if stat.S_IMODE(before.st_mode)!=int(descriptor.mode,8): raise GateError("descriptor file mode changed")
        digest=hashlib.sha256(); size=0; limit=_descriptor_limit(descriptor.artifact_kind)
        while chunk:=stream.read(1024*1024):
            size+=len(chunk)
            if size>limit: raise GateError("descriptor file exceeds kind bound")
            digest.update(chunk)
        after=os.fstat(stream.fileno())
    if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
        raise GateError("descriptor file changed during authentication")
    if size!=descriptor.size_bytes or digest.hexdigest()!=descriptor.sha256:
        raise GateError("descriptor file size/hash mismatch")
    return before.st_dev,before.st_ino


def _link(value:object)->ReceiptLink:
    row=_exact(value,_LINK_KEYS,"receipt link")
    created=_parse(row["created_at"]); expires=_parse(row["expires_at"])
    if expires-created!=timedelta(seconds=GATE_LIMITS["CONTROLLER_RECEIPT_TTL_SECONDS"]): raise GateError("receipt lifetime invalid")
    if type(row["sequence"]) is not int or row["sequence"]<0: raise GateError("receipt sequence invalid")
    return ReceiptLink(**{**row,"created_at":created,"expires_at":expires})


def _manifest_from_wire(value:object,artifacts_dir:Path)->ReceiptChainManifest:
    row=_exact(value,_MANIFEST_KEYS,"receipt-chain")
    if row["schema_version"]!=1 or row["manifest_kind"]!="task8-publication-receipt-chain": raise GateError("receipt-chain schema invalid")
    links_raw=row["links"]
    if not isinstance(links_raw,list): raise GateError("receipt links invalid")
    links=tuple(_link(x) for x in links_raw)
    active=row["active_depth"]
    if type(active) is not int or active!=len(links) or not 1<=active<=GATE_LIMITS["RECEIPT_ACTIVE_SEGMENT_MAX_DEPTH"] or tuple(x.sequence for x in links)!=tuple(range(active)): raise GateError("active segment invalid")
    if type(row["segment_index"]) is not int or not 0<=row["segment_index"]<=GATE_LIMITS["RECEIPT_SEGMENT_INDEX_MAX"]: raise GateError("segment index invalid")
    if type(row["cumulative_receipt_count"]) is not int or not active<=row["cumulative_receipt_count"]<=GATE_LIMITS["RECEIPT_CUMULATIVE_COUNT_MAX"] or row["segment_index"]>=row["cumulative_receipt_count"]: raise GateError("cumulative receipt count invalid")
    root_raw=row["checkpoint_root"]
    root=None if root_raw is None else CheckpointRoot(**_exact(root_raw,_ROOT_KEYS,"checkpoint root"))
    if (row["segment_index"]==0)!=(root is None): raise GateError("checkpoint root/segment mismatch")
    if (row["segment_index"]==0 and links[0].receipt_kind!="apply") or (row["segment_index"]>0 and links[0].receipt_kind!="checkpoint") or any(x.receipt_kind!="renewal" for x in links[1:]): raise GateError("receipt kind sequence invalid")
    head_raw=_exact(row["head"],{"receipt_sha256","relative_path"},"receipt head")
    head=ReceiptHead(**head_raw)
    artifacts_raw=row["artifacts_by_sha256"]
    if not isinstance(artifacts_raw,dict) or not artifacts_raw: raise GateError("artifact table invalid")
    descriptors=[]; identities=set(); paths=set()
    for digest,raw in artifacts_raw.items():
        descriptor=_descriptor(raw)
        if digest!=descriptor.sha256 or digest in {x[0] for x in descriptors}: raise GateError("artifact descriptor key mismatch")
        if descriptor.basename in paths: raise GateError("duplicate descriptor path")
        identity=_authenticate_descriptor(descriptor,artifacts_dir)
        if identity in identities: raise GateError("duplicate descriptor inode")
        identities.add(identity); paths.add(descriptor.basename)
        descriptors.append((digest,descriptor))
    if head.receipt_sha256 not in dict(descriptors) or dict(descriptors)[head.receipt_sha256].relative_path!=head.relative_path: raise GateError("head descriptor missing")
    if links[-1].receipt_sha256!=head.receipt_sha256: raise GateError("head link mismatch")
    hash_fields=("history_commitment_sha256","original_apply_receipt_sha256","original_dns_manifest_sha256","current_dns_manifest_sha256")
    if any(not isinstance(row[x],str) or len(row[x])!=64 for x in hash_fields): raise GateError("manifest hash invalid")
    return ReceiptChainManifest(1,row["manifest_kind"],_parse(row["created_at"]),row["repo_commit"],row["cluster"],row["deployment"],row["segment_index"],active,row["cumulative_receipt_count"],row["history_commitment_sha256"],root,head,row["original_apply_receipt_sha256"],row["original_dns_manifest_sha256"],row["current_dns_manifest_sha256"],row["prior_chain_manifest_sha256"],links,tuple(sorted(descriptors)))


def read_receipt_chain(path:Path,artifacts_dir:Path)->ReceiptChainManifest:
    value=read_json_object(path)
    return _manifest_from_wire(value,artifacts_dir)


def write_receipt_chain(manifest:ReceiptChainManifest,destination:Path)->None:
    if destination.exists() or destination.is_symlink(): raise GateError("manifest destination exists")
    value=_wire(manifest)
    assert isinstance(value,dict)
    value["artifacts_by_sha256"]={digest:_wire(descriptor) for digest,descriptor in manifest.artifacts_by_sha256}
    # Validate the exact lossless projection before committing bytes.
    if _manifest_from_wire(value,destination.parent)!=manifest: raise GateError("manifest projection not lossless")
    raw=canonical_json(value)
    fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),0o600)
    try:
        os.write(fd,raw); os.fsync(fd)
    finally: os.close(fd)
    dfd=os.open(destination.parent,os.O_RDONLY|getattr(os,"O_DIRECTORY",0)); os.fsync(dfd); os.close(dfd)


def verify_receipt_chain(manifest:ReceiptChainManifest,head:SafeArtifact,runtime:RuntimeCommit,now:datetime,*,allow_head_expired_for_auth:bool=False)->None:
    if manifest.repo_commit!=runtime.actual or runtime.expected!=runtime.actual: raise GateError("runtime commit mismatch")
    if manifest.active_depth!=len(manifest.links) or manifest.head.receipt_sha256!=head.sha256: raise GateError("receipt chain head mismatch")
    if manifest.links[-1].receipt_sha256 not in dict(manifest.artifacts_by_sha256): raise GateError("receipt descriptor absent")
    for i,link in enumerate(manifest.links):
        if link.sequence!=i or link.expires_at-link.created_at!=timedelta(seconds=3600): raise GateError("receipt chronology invalid")
        if i and link.prior_receipt_sha256!=manifest.links[i-1].receipt_sha256: raise GateError("receipt predecessor mismatch")
        if i and link.created_at<manifest.links[i-1].created_at: raise GateError("receipt time regressed")
    if not allow_head_expired_for_auth and manifest.links[-1].expires_at<now: raise GateError("current receipt expired")


def finalize_receipt_chain(orphan:SafeArtifact,prior_manifest:SafeArtifact|None,historical_evidence:SafeArtifact,
        historical_signature:SafeArtifact,recovery_evidence:SafeArtifact,recovery_signature:SafeArtifact,
        destination:Path,recovery_approval:SafeArtifact|None,now:datetime)->ReceiptChainManifest:
    if destination.exists(): raise GateError("destination already exists")
    if historical_evidence.sha256==recovery_evidence.sha256 or historical_signature.sha256==recovery_signature.sha256:
        raise GateError("historical and recovery evidence must be distinct")
    value=read_json_object(orphan.path)
    embedded=value.get("receipt_chain_manifest")
    if embedded is None: raise GateError("orphan lacks committed receipt-chain projection")
    manifest=_manifest_from_wire(embedded,destination.parent)
    if manifest.head.receipt_sha256!=orphan.sha256: raise GateError("orphan/head mismatch")
    if prior_manifest is None and manifest.prior_chain_manifest_sha256 is not None: raise GateError("predecessor manifest missing")
    if prior_manifest is not None and manifest.prior_chain_manifest_sha256!=prior_manifest.sha256: raise GateError("predecessor manifest mismatch")
    if recovery_approval is None and value.get("original_output_manifest_path_sha256")!=hashlib.sha256(str(destination).encode()).hexdigest(): raise GateError("recovery approval required")
    write_receipt_chain(manifest,destination)
    return manifest

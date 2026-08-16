from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import re
import stat
import uuid
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import BinaryIO, Final, Literal, Mapping, Protocol
from urllib.parse import urlsplit


class GateError(RuntimeError):
    pass


class ProcessRole(Enum):
    SHELL = "shell"
    REPOSITORY_TEST = "repository-test"
    TERRAFORM_STATIC = "terraform-static"
    PROVIDER_CI = "provider-ci"
    PROVIDER_SHAPE_TEST = "provider-shape-test"
    TERRAFORM_MUTATION = "terraform-mutation"
    TERRAFORM_READ_ONLY = "terraform-read-only"
    TERRAFORM_OUTPUT_APPLY = "terraform-output-apply"
    API_DOCTOR = "api-doctor"
    SSHSIG_VERIFY = "sshsig-verify"


GATE_LIMITS: Final[Mapping[str, int]] = MappingProxyType({
    "DOWNLOAD_ARCHIVE_BYTES": 268435456, "DOWNLOAD_CONNECT_SECONDS": 10,
    "DOWNLOAD_READ_SECONDS": 60, "DOWNLOAD_TOTAL_SECONDS": 300,
    "API_CONNECT_SECONDS": 5, "API_READ_SECONDS": 20, "API_TOTAL_SECONDS": 30,
    "API_BODY_BYTES": 8388608, "API_MAX_PAGES": 1000, "API_TOTAL_ITEMS": 100000,
    "LINODE_PAGE_SIZE": 500, "CLOUDFLARE_DNS_PAGE_SIZE": 500,
    "CLOUDFLARE_RULESETS_PAGE_SIZE": 50, "CLOUDFLARE_COTS_PAGE_SIZE": 50,
    "CLOUDFLARE_COTS_PAGE_MIN": 5, "API_CURSOR_BYTES": 2048, "PATH_BYTES": 4096,
    "URL_BYTES": 2048, "HEADER_BYTES": 32768, "PRIVATE_JSON_BYTES": 16777216,
    "JSON_MAX_DEPTH": 64, "TERRAFORM_PLAN_BYTES": 536870912,
    "TERRAFORM_STATE_BYTES": 268435456, "TERRAFORM_SHOW_BYTES": 536870912,
    "TERRAFORM_SCHEMA_BYTES": 134217728, "TERRAFORM_TEST_NDJSON_BYTES": 536870912,
    "COMMAND_DIAGNOSTIC_BYTES": 1048576, "SSHSIG_BYTES": 131072,
    "REVIEWED_SHAPE_CANDIDATE_BYTES": 4194304, "WORKFLOW_TIMEOUT_MINUTES": 30,
    "STATIC_PROVIDER_GATE_SECONDS": 1800, "PREAPPLY_SECONDS": 600,
    "MUTATING_GATE_SECONDS": 2400, "SUBPROCESS_SHORT_SECONDS": 60,
    "SUBPROCESS_TERRAFORM_SECONDS": 1200, "SUBPROCESS_TEST_SECONDS": 1200,
    "TERRAFORM_LOCK_TIMEOUT_SECONDS": 300, "SEAL_TTL_SECONDS": 7200,
    "APPROVAL_TTL_SECONDS": 7200, "PHASE3_EVIDENCE_TTL_SECONDS": 3600,
    "CONTROLLER_RECEIPT_TTL_SECONDS": 3600, "TERRAFORM_APPLY_SECONDS": 1200,
    "POST_APPLY_RECEIPT_SECONDS": 600, "APPLY_POST_RECEIPT_SECONDS": 1800,
    "MUTATING_PREAPPLY_MIN_REMAINING_SECONDS": 2100, "POST_APPLY_FINAL_MARGIN_SECONDS": 300,
    "PUBLIC_VERIFY_SECONDS": 600, "PUBLIC_VERIFY_MIN_REMAINING_SECONDS": 660,
    "FINAL_EXPIRY_MARGIN_SECONDS": 30, "NETWORK_CONCURRENCY": 4,
    "RECEIPT_ACTIVE_SEGMENT_MAX_DEPTH": 32, "RECEIPT_CHECKPOINT_AT_DEPTH": 24,
    "RECEIPT_SEGMENT_INDEX_MAX": 9223372036854775806,
    "RECEIPT_CUMULATIVE_COUNT_MAX": 9223372036854775807, "DNS_RECORD_MAX": 32,
    "PHASE3_GENERAL_MIN": 2, "PHASE3_GENERAL_MAX": 5, "PHASE3_BASELINE_GENERAL_COUNT": 2,
    "PHASE3_KNOWN_HOST_MAX": 5, "PHASE3_ALLOCATION_MAX": 5, "PHASE3_PROBE_MAX": 160,
    "NODEBALANCER_CONFIG_COUNT": 2, "NODEBALANCER_NODE_MAX": 10,
    "READINESS_POLL_INTERVAL_SECONDS": 5, "READINESS_POLL_ATTEMPTS": 24,
    "READINESS_POLL_TOTAL_SECONDS": 120, "DNS_POLL_INTERVAL_SECONDS": 5,
    "DNS_POLL_ATTEMPTS": 12, "DNS_POLL_TOTAL_SECONDS": 60, "DNS_UDP_SECONDS": 2,
    "DNS_TCP_SECONDS": 5, "DNS_UDP_PAYLOAD_BYTES": 1232, "DNS_MESSAGE_BYTES": 65535,
    "HTTPS_CONNECT_SECONDS": 5, "HTTPS_READ_SECONDS": 10, "HTTPS_TOTAL_SECONDS": 20,
    "HTTPS_BODY_BYTES": 1048576,
})

# This is an admission manifest, not a discovery pattern.  A source-byte change
# therefore invalidates every seal derived from the reviewed production graph.
TRACKED_TERRAFORM_SOURCES: Final[Mapping[str, str]] = MappingProxyType({
    "infrastructure/backend.tf":"96cebf7ced3e28a33818b4a463fe93cb14f71674c29cb18a6df8c9c63e38b30a",
    "infrastructure/locals.tf":"7109a1b9391ac39dd48f00cbb1c546c2686aaaf77f38724eb67f348f0505aed6",
    "infrastructure/main.tf":"89901246143204f46dd6e9f01fdcea82895b973f1462a86b41be80ad6ad4f4c3",
    "infrastructure/modules/client_pool/locals.tf":"75342209927b13408eb193964aafd8dd59297ae379d9b36451e5437b4fd64495",
    "infrastructure/modules/client_pool/main.tf":"0fcd25bcf7e1ff2111ea9aef27a484a23a5bb17881f1a840b863354f1a37eae2",
    "infrastructure/modules/client_pool/outputs.tf":"29e57611a0e43a4a64b010301efb58ffe53505fa2bace1dd0807958a21729693",
    "infrastructure/modules/client_pool/variables.tf":"e478589220e31df92c39a09164d11bf74fa75f923d2fc0550b4229a0b3bafa64",
    "infrastructure/modules/client_pool/versions.tf":"4895489fe4e5aebc6ee691881aeb939acfd813afb63e885bb38d90b11fc57baf",
    "infrastructure/modules/edge/locals.tf":"e4030c0956e795e86b40cb26a52acac91cfa6df6a3b8070df7efe2b59f60b9f5",
    "infrastructure/modules/edge/main.tf":"056856cf44424a6018e4e0486efbb7ac3d5d7588caa6e4224bfcdc2e025f1f77",
    "infrastructure/modules/edge/outputs.tf":"76969d673df17f527c6ca15f5752b8ab1d425b51ba2664b22d00f414885362cf",
    "infrastructure/modules/edge/variables.tf":"56b21fea2fb7cada3d0634c7e1784db13b281857e714a1527246100672e976b7",
    "infrastructure/modules/edge/versions.tf":"0818c05afd758f0b5e7d46209f850bdc894f13a9cb59332f250e9a8a87bb33a9",
    "infrastructure/modules/fabric/main.tf":"a93912fe382ef5107cd96623dc8ddd8c40ccd24d04f044a0c0b358f8582f13a2",
    "infrastructure/modules/fabric/outputs.tf":"f7e42bd33b14fba7559744b7548c1e81f141197800c4bbd4f0e73e182afc9374",
    "infrastructure/modules/fabric/variables.tf":"8b5215a0e47272e97b6e2d5f160832bc94f802e38b2c9c95d8ea5b1dac687fa1",
    "infrastructure/modules/fabric/versions.tf":"4895489fe4e5aebc6ee691881aeb939acfd813afb63e885bb38d90b11fc57baf",
    "infrastructure/modules/firewalls/locals.tf":"45172ee593313195f0cbe4c589b20312c8db840eaca995bb9510a5a2b6ade12a",
    "infrastructure/modules/firewalls/main.tf":"51ad4b937fc76e6d7693beaba75f4a0a59e1c709cf1967f16357d54649d888c4",
    "infrastructure/modules/firewalls/outputs.tf":"f7f068719ed06236d9ba70ad7ecbd0f7ce91326ca836ee1360122be0ac6cfa20",
    "infrastructure/modules/firewalls/variables.tf":"c8b486d219b4c2741fefae14443cd1f1af52c5f262d7bd61a3045209f1b2d762",
    "infrastructure/modules/firewalls/versions.tf":"4895489fe4e5aebc6ee691881aeb939acfd813afb63e885bb38d90b11fc57baf",
    "infrastructure/modules/server_pool/locals.tf":"75342209927b13408eb193964aafd8dd59297ae379d9b36451e5437b4fd64495",
    "infrastructure/modules/server_pool/main.tf":"6eee7567efd26d77399b73fe622142dbd7d60e132fdd4bfbf58add9128e1fb29",
    "infrastructure/modules/server_pool/outputs.tf":"af40a9168e25aafd43b27cdf57abf6832b40c0a6ee9d08c9f9b561d464df59a6",
    "infrastructure/modules/server_pool/variables.tf":"57bb07b203832e34400a7eea4d352e8c68cd2f652d2f91d5e066d1094e89df3e",
    "infrastructure/modules/server_pool/versions.tf":"4895489fe4e5aebc6ee691881aeb939acfd813afb63e885bb38d90b11fc57baf",
    "infrastructure/outputs.tf":"9a6c050a2ec01f897de1e3defcaf99b5d07260c6a1f4fe215249ec659cd39586",
    "infrastructure/providers.tf":"690396a463b50edd6ced7eabe2859d4324707f8041a63242d9dec36eeade8df2",
    "infrastructure/variables.tf":"3fdc0a3b519ad3a5f6ef6f7bda7f81147cbbce092ba1185a70e1c219b0378b29",
    "infrastructure/versions.tf":"835c764f0cb251e7e7236476f6580bc8ad0141296cef322ec77b23ff7e56e829",
})


@dataclass(frozen=True)
class RuntimeRoots:
    runtime_root: Path; home: Path; xdg_config_home: Path; xdg_cache_home: Path
    xdg_data_home: Path; tmpdir: Path; terraform_data_dir: Path; terraform_cli_config_file: Path


@dataclass(frozen=True)
class EnvironmentPaths:
    repo: Path; infrastructure: Path; env_dir: Path; backend_hcl: Path; tfvars_json: Path
    dns_manifest: Path | None; phase3_policy: Path | None; artifacts_dir: Path
    plan: Path | None = None; seal: Path | None = None; approval: Path | None = None
    policy_change_approval: Path | None = None; checkpoint_approval: Path | None = None
    receipt_recovery_approval: Path | None = None; origin_evidence: Path | None = None
    origin_signature: Path | None = None; orphan_origin_evidence: Path | None = None
    orphan_origin_signature: Path | None = None; recovery_origin_evidence: Path | None = None
    recovery_origin_signature: Path | None = None; controller_evidence: Path | None = None
    prior_controller_evidence: Path | None = None; receipt_chain_manifest: Path | None = None
    new_receipt_chain_manifest: Path | None = None


@dataclass(frozen=True)
class RuntimeCommit:
    implementation_base: str; expected: str; actual: str


@dataclass(frozen=True)
class RoleCredentials:
    linode_token: str | None; cloudflare_reader_token: str | None
    cloudflare_writer_token: str | None; aws_access_key_id: str | None
    aws_secret_access_key: str | None; aws_session_token: str | None


@dataclass(frozen=True)
class SafeArtifact:
    path: Path; basename: str; kind: str; size_bytes: int; sha256: str
    mode: Literal["0400", "0600"]; device: int; inode: int


@dataclass(frozen=True)
class ApiRequest:
    method: Literal["GET", "POST"]; origin: Literal["https://api.linode.com", "https://api.cloudflare.com"]
    path: str; query: tuple[tuple[str, str], ...]; headers: tuple[tuple[str, str], ...]
    body: bytes | None


@dataclass(frozen=True)
class ApiResponse:
    status: int; headers: tuple[tuple[str, str], ...]; body: bytes


class Transport(Protocol):
    def request(self, request: ApiRequest) -> ApiResponse: ...


@dataclass(frozen=True)
class CommandResult:
    returncode: int; stdout: bytes; stderr: bytes


class Runner(Protocol):
    def run(self, argv: tuple[str, ...], env: Mapping[str, str], stdin: bytes | None,
            timeout_seconds: int, stdout_limit: int, stderr_limit: int) -> CommandResult: ...


OUTPUT_NAMES: Final[tuple[str, ...]] = (
    "cluster", "nodes", "nodebalancer", "dns_records", "firewall_ids",
    "placement_group_ids", "ansible_inventory",
)


@dataclass(frozen=True)
class StateObservation:
    present: bool
    empty: bool
    workspace: Literal["default"]
    lineage: str | None
    serial: int | None
    terraform_version: str | None
    persisted_outputs_sha256: str | None
    state_sha256: str | None
    identity_sha256: str | None
    addresses: tuple[str, ...]
    outputs: tuple[tuple[str, object], ...]


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


def canonical_json(value: object) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise GateError("value is not canonical JSON") from exc


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024): h.update(chunk)
    return h.hexdigest()


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in pairs:
        if key in out: raise GateError(f"duplicate JSON key: {key}")
        out[key] = value
    return out


def read_json_object(path: Path, *, exact_keys: set[str] | None = None) -> dict[str, object]:
    try:
        if path.stat().st_size > GATE_LIMITS["PRIVATE_JSON_BYTES"]: raise GateError("JSON file exceeds limit")
        value = json.loads(path.read_bytes(), object_pairs_hook=_pairs, parse_constant=_reject_constant)
    except GateError: raise
    except Exception as exc: raise GateError("invalid JSON object") from exc
    if not isinstance(value, dict): raise GateError("JSON top level must be object")
    if exact_keys is not None and set(value) != exact_keys: raise GateError("JSON keys do not match schema")
    return value


_HCL_TOKEN = re.compile(
    r'''(?P<space>\s+)|(?P<line>\#[^\n]*(?:\n|$)|//[^\n]*(?:\n|$))|'''
    r'''(?P<block>/\*.*?\*/)|(?P<string>"(?:[^"\\]|\\.)*")|'''
    r'''(?P<ident>[A-Za-z_][A-Za-z0-9_-]*)|(?P<punct>[{}=,])|(?P<bad>.)''',
    re.DOTALL,
)


def _hcl_tokens(raw: str) -> list[tuple[str, str]]:
    """Tokenize the deliberately tiny backend-data HCL grammar.

    This is intentionally not a permissive Terraform parser: backend input is
    four literal attributes, one of which is a one-member object.  Rejecting
    every other active token is what makes extra backend behavior impossible.
    """
    out: list[tuple[str, str]] = []
    position = 0
    while position < len(raw):
        match = _HCL_TOKEN.match(raw, position)
        if match is None:
            raise GateError("backend HCL tokenization failed")
        position = match.end()
        kind = match.lastgroup
        assert kind is not None
        if kind in {"space", "line", "block"}:
            continue
        if kind == "bad":
            raise GateError("backend HCL contains unsupported active syntax")
        out.append((kind, match.group()))
    return out


def _literal_hcl_string(token: tuple[str, str]) -> str:
    if token[0] != "string":
        raise GateError("backend HCL values must be literal strings")
    try:
        value = json.loads(token[1])
    except (TypeError, ValueError) as exc:
        raise GateError("backend HCL string is invalid") from exc
    if not isinstance(value, str) or not value or "${" in value or "%{" in value:
        raise GateError("backend HCL interpolation/empty value rejected")
    if len(value.encode("utf-8")) > GATE_LIMITS["PATH_BYTES"]:
        raise GateError("backend HCL value exceeds bound")
    return value


def parse_backend_hcl(path: Path) -> dict[str, str]:
    """Parse the exact active backend data contract, rejecting every extra field."""
    try:
        with path.open("rb") as stream:
            raw_bytes = stream.read(GATE_LIMITS["PRIVATE_JSON_BYTES"] + 1)
        if len(raw_bytes) > GATE_LIMITS["PRIVATE_JSON_BYTES"]:
            raise GateError("backend HCL exceeds bound")
        raw = raw_bytes.decode("utf-8", "strict")
    except GateError:
        raise
    except (OSError, UnicodeError) as exc:
        raise GateError("backend HCL cannot be safely read") from exc
    tokens = _hcl_tokens(raw)
    index = 0
    values: dict[str, object] = {}

    def take(kind: str, literal: str | None = None) -> tuple[str, str]:
        nonlocal index
        if index >= len(tokens):
            raise GateError("backend HCL ended early")
        token = tokens[index]
        if token[0] != kind or (literal is not None and token[1] != literal):
            raise GateError("backend HCL schema invalid")
        index += 1
        return token

    while index < len(tokens):
        key = take("ident")[1]
        if key in values or key not in {"bucket", "key", "region", "endpoints"}:
            raise GateError("backend HCL duplicate/extra key")
        take("punct", "=")
        if key != "endpoints":
            values[key] = _literal_hcl_string(take("string"))
        else:
            take("punct", "{")
            member = take("ident")[1]
            if member != "s3":
                raise GateError("backend endpoints must contain only s3")
            take("punct", "=")
            endpoint = _literal_hcl_string(take("string"))
            if index < len(tokens) and tokens[index] == ("punct", ","):
                index += 1
            take("punct", "}")
            values[key] = {"s3": endpoint}
        if index < len(tokens) and tokens[index] == ("punct", ","):
            index += 1
    if set(values) != {"bucket", "key", "region", "endpoints"}:
        raise GateError("backend HCL key set invalid")
    endpoints = values["endpoints"]
    assert isinstance(endpoints, dict)
    endpoint = endpoints["s3"]
    assert isinstance(endpoint, str)
    parsed = urlsplit(endpoint)
    if (parsed.scheme != "https" or parsed.username is not None or parsed.password is not None
            or parsed.port is not None or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment or not parsed.hostname
            or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.linodeobjects\.com", parsed.hostname)):
        raise GateError("backend S3 endpoint is not an exact Linode HTTPS origin")
    return {
        "bucket": str(values["bucket"]),
        "key": str(values["key"]),
        "region": str(values["region"]),
        "s3_endpoint": endpoint.rstrip("/"),
    }


_ABSENT_STATE_LIST_STDERR: Final[bytes] = (
    b"No state file was found!\n\n"
    b"State management commands require a state file. Run this command\n"
    b"in a directory where Terraform has been run or use the -state flag\n"
    b"to point the command to a specific state location.\n"
)
_ANSI_SGR = re.compile(rb"\x1b\[[0-9;]*m")
_SECRET_OUTPUT_KEY = re.compile(
    r"(?i)^(?:token|password|secret|private[-_]?key|certificate|authorized[-_]?keys?)$"
)


def _missing_output_stderr(name: str) -> bytes:
    return (
        f'\u256d\n\u2502 Error: Output "{name}" not found\n\u2502\n'
        '\u2502 The output variable requested could not be found in the state file. If you\n'
        '\u2502 recently added this to your configuration, be sure to run `terraform\n'
        '\u2502 apply`, since the state won\'t be updated with new output variables until\n'
        '\u2502 that command is run.\n\u2575\n'
    ).encode("utf-8")


def _json_bytes(raw: bytes, label: str) -> object:
    try:
        return json.loads(raw, object_pairs_hook=_pairs, parse_constant=_reject_constant)
    except Exception as exc:
        raise GateError(f"{label} is not exact JSON") from exc


def _scan_output(value: object, path: tuple[str, ...] = ()) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str) or _SECRET_OUTPUT_KEY.fullmatch(key):
                raise GateError("secret-shaped Terraform output key rejected")
            _scan_output(child, path + (key,))
    elif isinstance(value, list):
        for child in value:
            _scan_output(child, path)


def _validate_runtime_outputs(outputs: dict[str, object]) -> None:
    if set(outputs) != set(OUTPUT_NAMES):
        raise GateError("persisted output key set changed")
    wrapper = outputs.get("nodebalancer")
    if not isinstance(wrapper, dict) or set(wrapper) != {"present", "value"} or type(wrapper["present"]) is not bool:
        raise GateError("nodebalancer output wrapper invalid")
    if (wrapper["present"] and not isinstance(wrapper["value"], dict)) or (
            not wrapper["present"] and wrapper["value"] is not None):
        raise GateError("nodebalancer output wrapper inconsistent")
    _scan_output(outputs)


def parse_state_observation(state_list: CommandResult, state_pull: CommandResult,
        aggregate_output: CommandResult, named_outputs: Mapping[str, CommandResult],
        *, workspace: str = "default") -> StateObservation:
    """Accept only the exact absent/present Terraform state command tuples."""
    if workspace != "default" or set(named_outputs) != set(OUTPUT_NAMES):
        raise GateError("workspace/output read set invalid")
    list_stderr = _ANSI_SGR.sub(b"", state_list.stderr)
    absent = (
        state_list.returncode == 1 and state_list.stdout == b""
        and list_stderr == _ABSENT_STATE_LIST_STDERR
        and state_pull == CommandResult(0, b"", b"")
        and aggregate_output == CommandResult(0, b"{}\n", b"")
        and all(result == CommandResult(1, b"", _missing_output_stderr(name))
                for name, result in named_outputs.items())
    )
    if absent:
        return StateObservation(False, True, "default", None, None, None, None,
                                None, None, (), ())
    if state_list.returncode != 0 or state_list.stderr or state_pull.returncode != 0 or state_pull.stderr:
        raise GateError("Terraform state command tuple is not reviewed")
    if aggregate_output.returncode != 0 or aggregate_output.stderr:
        raise GateError("aggregate output command tuple is not reviewed")
    state = _json_bytes(state_pull.stdout, "pulled state")
    aggregate = _json_bytes(aggregate_output.stdout, "aggregate output")
    if not isinstance(state, dict) or not isinstance(aggregate, dict):
        raise GateError("Terraform state/output top level invalid")
    if state.get("version") != 4 or state.get("terraform_version") != "1.15.5":
        raise GateError("Terraform state version unsupported")
    lineage = state.get("lineage")
    serial = state.get("serial")
    if not isinstance(lineage, str) or type(serial) is not int or serial < 0:
        raise GateError("Terraform state identity invalid")
    try:
        parsed_uuid = uuid.UUID(lineage)
    except (ValueError, AttributeError) as exc:
        raise GateError("Terraform state lineage is not RFC4122") from exc
    if str(parsed_uuid) != lineage.lower() or parsed_uuid.variant != uuid.RFC_4122:
        raise GateError("Terraform state lineage is not canonical RFC4122")
    resources = state.get("resources")
    persisted_raw = state.get("outputs")
    if not isinstance(resources, list) or not isinstance(persisted_raw, dict):
        raise GateError("Terraform state collections invalid")
    addresses = tuple(line for line in state_list.stdout.decode("utf-8", "strict").splitlines() if line)
    if len(addresses) != len(set(addresses)) or tuple(sorted(addresses)) != addresses:
        raise GateError("Terraform state-list addresses must be unique/sorted")
    if not resources:
        if addresses or persisted_raw or aggregate != {}:
            raise GateError("present-empty state tuple inconsistent")
        if any(result != CommandResult(1, b"", _missing_output_stderr(name))
               for name, result in named_outputs.items()):
            raise GateError("present-empty named-output tuple inconsistent")
        output_values: dict[str, object] = {}
    else:
        if not addresses:
            raise GateError("nonempty state lacks state-list addresses")
        if set(persisted_raw) != set(OUTPUT_NAMES) or set(aggregate) != set(OUTPUT_NAMES):
            raise GateError("nonempty state output set invalid")
        output_values = {}
        for name in OUTPUT_NAMES:
            persisted = persisted_raw[name]
            aggregate_row = aggregate[name]
            result = named_outputs[name]
            if (not isinstance(persisted, dict) or "value" not in persisted
                    or not isinstance(aggregate_row, dict) or "value" not in aggregate_row
                    or result.returncode != 0 or result.stderr):
                raise GateError("named output tuple invalid")
            named_value = _json_bytes(result.stdout, f"named output {name}")
            if canonical_json(persisted["value"]) != canonical_json(aggregate_row["value"]) or canonical_json(named_value) != canonical_json(persisted["value"]):
                raise GateError("state/aggregate/named output disagreement")
            output_values[name] = persisted["value"]
        _validate_runtime_outputs(output_values)
    state_hash = hashlib.sha256(canonical_json(state)).hexdigest()
    output_hash = hashlib.sha256(canonical_json(output_values)).hexdigest()
    identity = {
        "workspace": "default", "lineage": lineage, "serial": serial,
        "terraform_version": "1.15.5", "persisted_outputs_sha256": output_hash,
        "state_sha256": state_hash,
    }
    return StateObservation(True, not resources, "default", lineage, serial, "1.15.5",
                            output_hash, state_hash,
                            hashlib.sha256(canonical_json(identity)).hexdigest(),
                            addresses, tuple((name, output_values[name]) for name in sorted(output_values)))


def open_scoped_regular(path: Path, root: Path) -> BinaryIO:
    if len(os.fsencode(path)) > GATE_LIMITS["PATH_BYTES"]: raise GateError("path exceeds limit")
    if not path.is_absolute() or not root.is_absolute(): raise GateError("scoped paths must be absolute")
    try: relative=path.relative_to(root)
    except ValueError as exc: raise GateError("path escapes scope") from exc
    if not relative.parts or any(part in {"", ".", ".."} for part in relative.parts): raise GateError("invalid scoped path")
    flags=os.O_RDONLY|getattr(os,"O_DIRECTORY",0)|getattr(os,"O_NOFOLLOW",0)
    directory=os.open("/",flags)
    try:
        for part in root.parts[1:]:
            child=os.open(part,flags,dir_fd=directory); os.close(directory); directory=child
        root_stat=os.fstat(directory)
        if not stat.S_ISDIR(root_stat.st_mode) or root_stat.st_uid!=os.getuid(): raise GateError("unsafe scope root")
        for part in relative.parts[:-1]:
            child=os.open(part,flags,dir_fd=directory); os.close(directory); directory=child
        fd=os.open(relative.parts[-1],os.O_RDONLY|getattr(os,"O_NOFOLLOW",0),dir_fd=directory)
    except (OSError,GateError) as exc:
        if isinstance(exc,GateError): raise
        raise GateError("symlink or unsafe path component rejected") from exc
    finally:
        os.close(directory)
    st=os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_uid!=os.getuid():
        os.close(fd); raise GateError("unsafe file identity")
    return os.fdopen(fd,"rb")


def describe_safe_artifact(path:Path,root:Path,kind:str,allowed_modes:set[int])->SafeArtifact:
    if path.parent!=root or path.name in {"",".",".."}: raise GateError("artifact must be direct scope child")
    with open_scoped_regular(path,root) as stream:
        before=os.fstat(stream.fileno()); mode=stat.S_IMODE(before.st_mode)
        if mode not in allowed_modes: raise GateError("artifact mode invalid")
        h=hashlib.sha256(); size=0
        while chunk:=stream.read(1024*1024):
            size+=len(chunk); h.update(chunk)
            if size>GATE_LIMITS["PRIVATE_JSON_BYTES"]: raise GateError("artifact exceeds bound")
        after=os.fstat(stream.fileno())
        if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns): raise GateError("artifact changed while hashing")
    return SafeArtifact(path,path.name,kind,size,h.hexdigest(),f"{mode:04o}",before.st_dev,before.st_ino)


def reopen_safe_artifact(artifact:SafeArtifact,root:Path)->None:
    current=describe_safe_artifact(artifact.path,root,artifact.kind,{int(artifact.mode,8)})
    if current!=artifact: raise GateError("artifact identity/bytes changed")


_EXACT_DENY = {"TERRAFORM_CONFIG", "SSL_CERT_FILE", "SSL_CERT_DIR", "SSLKEYLOGFILE",
    "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "CURL_HOME", "NETRC", "WGETRC",
    "PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONINSPECT", "PYTHONBREAKPOINT",
    "BASH_ENV", "ENV", "CDPATH", "GLOBIGNORE", "SHELLOPTS", "PS4",
    "SSH_AUTH_SOCK", "SSH_AGENT_PID"}
_SUFFIX_DENY = ("_DEBUG", "_TRACE", "_LOG", "_LOG_PATH", "_CONFIG", "_CONFIG_FILE",
    "_PROFILE", "_ENDPOINT", "_ENDPOINT_URL", "_BASE_URL", "_API_URL", "_CA_BUNDLE", "_CUSTOM_HEADERS")
_TASK8_INPUTS={"TASK8_TOOL_DIR","TASK8_PYTHON_BIN","TASK8_PRIVATE_HOME","TASK8_EXPECTED_GIT_COMMIT",
    "TASK8_ENV_DIR","TASK8_BACKEND_HCL","TASK8_TFVARS_JSON","TASK8_EXPECTED_CLUSTER","TASK8_EXPECTED_DEPLOYMENT",
    "TASK8_PLAN_FILE","TASK8_EXPECTED_LINODE_USERNAME","TASK8_DNS_MANIFEST","TASK8_CLOUDFLARE_READ_TOKEN",
    "TASK8_PHASE3_POLICY","TASK8_ORIGIN_EVIDENCE","TASK8_ORIGIN_SIGNATURE","TASK8_CONTROLLER_EVIDENCE",
    "TASK8_PRIOR_CONTROLLER_EVIDENCE","TASK8_RECEIPT_CHAIN_MANIFEST","TASK8_NEW_RECEIPT_CHAIN_MANIFEST",
    "TASK8_POLICY_CHANGE_APPROVAL","TASK8_CHECKPOINT_APPROVAL","TASK8_RECEIPT_RECOVERY_APPROVAL",
    "TASK8_ORPHAN_ORIGIN_EVIDENCE","TASK8_ORPHAN_ORIGIN_SIGNATURE","TASK8_RECOVERY_ORIGIN_EVIDENCE",
    "TASK8_RECOVERY_ORIGIN_SIGNATURE","TASK8_APPROVAL_FILE","TASK8_SEAL_FILE","TASK8_NETNS_INTERNAL"}


def reject_process_injection(environ: Mapping[str, str]) -> None:
    for key in environ:
        if key in _TASK8_INPUTS: continue
        upper = key.upper()
        allowed = key in {"LINODE_TOKEN", "CLOUDFLARE_API_TOKEN", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"}
        forbidden = key.startswith(("TF_", "GIT_", "LD_", "DYLD_")) or key in _EXACT_DENY
        forbidden |= upper in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}
        forbidden |= (key.startswith("LINODE_") or key.startswith("CLOUDFLARE_") or key.startswith("AWS_")) and not allowed
        forbidden |= upper.endswith(_SUFFIX_DENY) and not allowed
        if forbidden: raise GateError(f"hostile environment name rejected: {key}")


def _base_env(roots: RuntimeRoots) -> dict[str, str]:
    for p in (roots.runtime_root, roots.home, roots.xdg_config_home, roots.xdg_cache_home,
              roots.xdg_data_home, roots.tmpdir, roots.terraform_data_dir):
        st = p.stat()
        if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o700 or st.st_uid != os.getuid():
            raise GateError("runtime directory must be owned mode 0700")
    return {"HOME":str(roots.home), "XDG_CONFIG_HOME":str(roots.xdg_config_home),
        "XDG_CACHE_HOME":str(roots.xdg_cache_home), "XDG_DATA_HOME":str(roots.xdg_data_home),
        "TMPDIR":str(roots.tmpdir), "PATH":"/usr/bin:/bin", "LC_ALL":"C", "LANG":"C", "TZ":"UTC"}


def role_credential_names(role: ProcessRole, *, reader: bool=False, writer: bool=False,
                          session: bool=False) -> set[str]:
    if reader and writer: raise GateError("reader and writer cannot share a role")
    if writer and role is not ProcessRole.TERRAFORM_MUTATION: raise GateError("writer is mutation-only")
    if reader and role not in {ProcessRole.API_DOCTOR,ProcessRole.TERRAFORM_READ_ONLY}: raise GateError("reader role invalid")
    if session and role not in {ProcessRole.TERRAFORM_MUTATION,ProcessRole.TERRAFORM_READ_ONLY,ProcessRole.TERRAFORM_OUTPUT_APPLY}: raise GateError("backend session role invalid")
    if role is ProcessRole.API_DOCTOR:
        return {"LINODE_TOKEN"} | ({"TASK8_CLOUDFLARE_READ_TOKEN"} if reader else set())
    if role in {ProcessRole.TERRAFORM_MUTATION, ProcessRole.TERRAFORM_READ_ONLY, ProcessRole.TERRAFORM_OUTPUT_APPLY}:
        names={"LINODE_TOKEN","AWS_ACCESS_KEY_ID","AWS_SECRET_ACCESS_KEY"}
        if session: names.add("AWS_SESSION_TOKEN")
        if writer or (reader and role is ProcessRole.TERRAFORM_READ_ONLY): names.add("CLOUDFLARE_API_TOKEN")
        return names
    return set()


def build_role_env(role: ProcessRole, roots: RuntimeRoots, credentials: RoleCredentials) -> dict[str, str]:
    env = _base_env(roots)
    if role in {ProcessRole.REPOSITORY_TEST, ProcessRole.PROVIDER_SHAPE_TEST}:
        env.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    if role in {ProcessRole.TERRAFORM_STATIC, ProcessRole.PROVIDER_CI, ProcessRole.PROVIDER_SHAPE_TEST,
                ProcessRole.TERRAFORM_MUTATION, ProcessRole.TERRAFORM_READ_ONLY, ProcessRole.TERRAFORM_OUTPUT_APPLY}:
        st=roots.terraform_cli_config_file.stat()
        if stat.S_IMODE(st.st_mode) != 0o600: raise GateError("CLI config mode must be 0600")
        env.update(TF_IN_AUTOMATION="1", TF_DATA_DIR=str(roots.terraform_data_dir),
                   TF_CLI_CONFIG_FILE=str(roots.terraform_cli_config_file))
    if role is ProcessRole.API_DOCTOR and credentials.linode_token:
        env["LINODE_TOKEN"] = credentials.linode_token
        if credentials.cloudflare_reader_token: env["TASK8_CLOUDFLARE_READ_TOKEN"] = credentials.cloudflare_reader_token
    if role in {ProcessRole.TERRAFORM_MUTATION, ProcessRole.TERRAFORM_READ_ONLY, ProcessRole.TERRAFORM_OUTPUT_APPLY}:
        vals={"LINODE_TOKEN":credentials.linode_token,"AWS_ACCESS_KEY_ID":credentials.aws_access_key_id,
              "AWS_SECRET_ACCESS_KEY":credentials.aws_secret_access_key}
        if any(not v for v in vals.values()): raise GateError("missing Terraform role credential")
        env.update({k:v for k,v in vals.items() if v is not None})
        if credentials.aws_session_token: env["AWS_SESSION_TOKEN"] = credentials.aws_session_token
        if role is ProcessRole.TERRAFORM_MUTATION and credentials.cloudflare_writer_token:
            env["CLOUDFLARE_API_TOKEN"] = credentials.cloudflare_writer_token
        if role is ProcessRole.TERRAFORM_READ_ONLY and credentials.cloudflare_reader_token:
            env["CLOUDFLARE_API_TOKEN"] = credentials.cloudflare_reader_token
    return env


def rename_noreplace(source: Path, destination: Path) -> None:
    if source.parent.resolve() != destination.parent.resolve(): raise GateError("promotion must stay in parent")
    if destination.exists() or destination.is_symlink(): raise GateError("destination already exists")
    libc=ctypes.CDLL(None, use_errno=True)
    fn=getattr(libc,"renameat2",None)
    if fn is None: raise GateError("renameat2 unavailable")
    if fn(-100, os.fsencode(source), -100, os.fsencode(destination), 1) != 0:
        raise GateError(f"rename-noreplace failed: {os.strerror(ctypes.get_errno())}")
    dfd=os.open(destination.parent, os.O_RDONLY|getattr(os,"O_DIRECTORY",0)); os.fsync(dfd); os.close(dfd)


def request_json(transport: Transport, request: ApiRequest, *, expected_status: set[int]) -> tuple[int, object]:
    response=transport.request(request)
    if response.status not in expected_status or response.status in {403,429}: raise GateError("API status rejected")
    if len(response.body)>GATE_LIMITS["API_BODY_BYTES"]: raise GateError("API body exceeds limit")
    if not response.body: return response.status, None
    try: value=json.loads(response.body, object_pairs_hook=_pairs, parse_constant=_reject_constant)
    except Exception as exc: raise GateError("malformed API JSON") from exc
    return response.status, value


def audit_effective_sources(repo: Path) -> dict[str, str]:
    infra=repo/"infrastructure"
    rels={rel:sha256_file(repo/rel) for rel in TRACKED_TERRAFORM_SOURCES}
    if rels!=dict(TRACKED_TERRAFORM_SOURCES): raise GateError("tracked Terraform source bytes changed")
    for p in infra.rglob("*"):
        n=p.name
        active=n.endswith((".tf",".tf.json")) or n in {"terraform.tfvars","terraform.tfvars.json"} or ".auto.tfvars" in n
        if active and p.is_file() and str(p.relative_to(repo)) not in rels and "tests/" not in str(p.relative_to(repo)):
            raise GateError(f"unexpected effective Terraform source: {p.relative_to(repo)}")
    return dict(TRACKED_TERRAFORM_SOURCES)

from __future__ import annotations

import json
import re
from pathlib import Path

from .common import GateError, audit_effective_sources

ALLOWED_PROVIDERS = {"linode/linode", "cloudflare/cloudflare"}
ALLOWED_RESOURCES = {
    "linode_vpc", "linode_vpc_subnet", "linode_firewall", "linode_placement_group",
    "linode_instance", "linode_volume", "linode_nodebalancer",
    "linode_nodebalancer_config", "linode_nodebalancer_node", "cloudflare_dns_record",
}
ALLOWED_DATA = {"linode_region", "cloudflare_ip_ranges"}
OUTPUT_NAMES = ("cluster", "nodes", "nodebalancer", "dns_records", "firewall_ids",
                "placement_group_ids", "ansible_inventory")
SECRET_KEY = re.compile(r"(?i)^(?:token|password|secret|private[-_]?key|certificate|authorized[-_]?keys?)$")


def _active(text: str) -> str:
    out=[]; i=0; quote=False; block=0
    while i < len(text):
        if block:
            j=text.find("*/",i)
            if j<0: break
            i=j+2; block=0; continue
        if text.startswith("/*",i): block=1; i+=2; continue
        if text[i]=='#' or text.startswith("//",i):
            j=text.find("\n",i); i=len(text) if j<0 else j; out.append("\n"); continue
        m=re.match(r"<<-?([A-Za-z_][A-Za-z0-9_]*)",text[i:])
        if m:
            delim=m.group(1); j=text.find("\n",i); end=re.search(rf"(?m)^\s*{re.escape(delim)}\s*$",text[j+1:] if j>=0 else "")
            if j<0 or not end: break
            i=j+1+end.end(); out.append(' "" '); continue
        if text[i]=='"':
            j=i+1; esc=False
            while j<len(text):
                c=text[j]
                if c=='"' and not esc: break
                esc=(c=='\\' and not esc); esc=False if c!='\\' else esc; j+=1
            value=text[i+1:j]
            out.append(' "'+value+'" ')
            i=min(j+1,len(text)); continue
        out.append(text[i]); i+=1
    return ''.join(out)


def audit_hcl_text(text: str) -> list[str]:
    active=_active(text); errors=[]
    for token in ("provisioner", "connection"):
        if re.search(rf"\b{token}\s+\"",active): errors.append(f"forbidden {token} block")
    if re.search(r'\b(?:local-exec|remote-exec)\s*\"?\s*\{',active): errors.append("forbidden exec block")
    for typ in re.findall(r'\bresource\s+"([^"]+)"\s+"',active):
        if typ not in ALLOWED_RESOURCES: errors.append(f"forbidden resource type {typ}")
    for typ in re.findall(r'\bdata\s+"([^"]+)"\s+"',active):
        if typ not in ALLOWED_DATA: errors.append(f"forbidden data type {typ}")
    for provider in re.findall(r'\bprovider\s+"([^"]+)"',active):
        if provider not in {"linode","cloudflare"}: errors.append(f"forbidden provider {provider}")
    for source in re.findall(r'\bsource\s*=\s*"([^"]+)"',active):
        if source.startswith("./modules/") and ".." not in Path(source).parts: continue
        if source.startswith(("./","../")):
            errors.append(f"module source escapes reviewed module root: {source}")
            continue
        if source not in ALLOWED_PROVIDERS: errors.append(f"forbidden source {source}")
    return errors


def validate_output_value(name: str, value: object) -> None:
    def walk(v: object) -> None:
        if isinstance(v, dict):
            for key,val in v.items():
                if SECRET_KEY.fullmatch(str(key)): raise GateError("secret-shaped output key")
                walk(val)
        elif isinstance(v,list):
            for x in v: walk(x)
    walk(value)
    if name=="nodebalancer":
        if not isinstance(value,dict) or set(value)!={"present","value"} or type(value["present"]) is not bool:
            raise GateError("nodebalancer wrapper malformed")
        if value["present"] != (value["value"] is not None) or (value["present"] and not isinstance(value["value"],dict)):
            raise GateError("nodebalancer wrapper inconsistent")


def audit_repository(repo: Path) -> list[str]:
    errors=[]
    try: sources=audit_effective_sources(repo)
    except GateError as exc: return [str(exc)]
    for rel in sources:
        errors.extend(f"{rel}: {e}" for e in audit_hcl_text((repo/rel).read_text()))
    output_active=_active((repo/"infrastructure/outputs.tf").read_text())
    names=tuple(re.findall(r'\boutput\s+"([^"]+)"',output_active))
    if names != OUTPUT_NAMES: errors.append("root output declaration order/set changed")
    try:
        example=json.loads((repo/"infrastructure/environments/example/terraform.tfvars.json.example").read_text())
        if example.get("dns_records") != {}: errors.append("shipped Terraform DNS map must be empty")
        publication=json.loads((repo/"infrastructure/environments/example/dns-publication.json.example").read_text())
        if publication != {"schema_version":1,"account_id":"0"*32,"records":{}}: errors.append("publication example changed")
    except Exception as exc: errors.append(f"example JSON invalid: {exc}")
    return errors

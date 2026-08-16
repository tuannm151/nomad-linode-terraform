from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from typing import Literal

from .common import ApiRequest, GateError, GATE_LIMITS, Transport, request_json


def _frozen(value):
    if isinstance(value,(dict,list,set)): raise GateError("mutable API fact rejected")
    if is_dataclass(value):
        for field in fields(value): _frozen(getattr(value,field.name))
    if isinstance(value,tuple):
        for item in value: _frozen(item)


@dataclass(frozen=True)
class LinodeQueryContext:
    expected_username: str; cluster: str; deployment: str; region: str
    selected_types: tuple[str,str,str]; linode_api_version: Literal["v4","v4beta"]
    backend_mode: Literal["vpc","private_ipv4"]; identity_tags: tuple[str,str]
    general_count: int; general_keys: tuple[str,...]
    desired_labels: tuple[tuple[str,str],...]; desired_ids: tuple[tuple[str,int],...]
    edge_ids: tuple[tuple[str,int],...]
    intent: Literal["bootstrap","outputs-only","dns-publish","edge-replace"]
    stage: Literal["pre-plan","post-plan","pre-apply","post-apply","verify","renewal","checkpoint","finalize"]

@dataclass(frozen=True)
class LiveCheckContext:
    state_addresses: tuple[str,...]; plan_addresses: tuple[str,...]
    state_identities: tuple[tuple[str,object],...]; plan_identities: tuple[tuple[str,object],...]
    edge_firewall_projection_sha256: str; refresh_volatile_projection_sha256: str|None
    require_all_up: bool

@dataclass(frozen=True)
class InstanceFact:
    id:int; label:str; region:str; type_id:str; status:str; tags:tuple[str,...]; ipv4:tuple[str,...]; ipv6:str
@dataclass(frozen=True)
class PlacementGroupMemberFact: linode_id:int; is_compliant:bool
@dataclass(frozen=True)
class PlacementGroupFact:
    id:int; label:str; region:str; group_type:str; policy:str; is_compliant:bool; members:tuple[PlacementGroupMemberFact,...]
@dataclass(frozen=True)
class VpcFact: id:int; label:str; region:str; description:str
@dataclass(frozen=True)
class SubnetFact: id:int; vpc_id:int; label:str; ipv4:str; linode_ids:tuple[int,...]
@dataclass(frozen=True)
class FirewallFact:
    id:int; label:str; status:str; tags:tuple[str,...]; inbound_policy:str; outbound_policy:str
@dataclass(frozen=True)
class FirewallRuleFact:
    firewall_id:int; direction:Literal["inbound","outbound"]; index:int; label:str; action:str
    protocol:str; ports:str|None; ipv4:tuple[str,...]; ipv6:tuple[str,...]
@dataclass(frozen=True)
class FirewallDeviceFact: firewall_id:int; entity_id:int; entity_type:str; label:str; url:str
@dataclass(frozen=True)
class VolumeFact:
    id:int; label:str; region:str; size:int; linode_id:int|None; filesystem_path:str
    encryption_status:str; tags:tuple[str,...]
@dataclass(frozen=True)
class NodeBalancerTransferFact: total:float; inbound:float; outbound:float
@dataclass(frozen=True)
class NodeBalancerFact:
    id:int; label:str; region:str; hostname:str; ipv4:str; ipv6:str|None; tags:tuple[str,...]
    client_conn_throttle:int; transfer:NodeBalancerTransferFact
@dataclass(frozen=True)
class NodeBalancerFirewallFact: nodebalancer_id:int; firewall_id:int; label:str; status:str; tags:tuple[str,...]
@dataclass(frozen=True)
class NodeBalancerVpcFact:
    id:int; nodebalancer_id:int; vpc_id:int; subnet_id:int; ipv4_range:str; ipv6_range:str|None
@dataclass(frozen=True)
class NodeBalancerConfigFact:
    id:int; nodebalancer_id:int; port:int; protocol:str; algorithm:str; stickiness:str
    proxy_protocol:str; check:str; check_path:str|None; check_body:str|None; check_passive:bool
    check_interval:int; check_timeout:int; check_attempts:int; node_status:tuple[tuple[int,str],...]
@dataclass(frozen=True)
class NodeBalancerNodeFact:
    id:int; nodebalancer_id:int; config_id:int; label:str; address:str; port:int
    status:Literal["Unknown","UP","DOWN"]; weight:int; mode:str; subnet_id:int|None
@dataclass(frozen=True)
class NodeBalancerAttachmentFact:
    nodebalancer_id:int; config_id:int; node_id:int; instance_id:int; address:str
    port:int; subnet_id:int|None; mode:str
@dataclass(frozen=True)
class RegionFact:
    id:str; label:str; country:str; status:str; site_type:str; capabilities:tuple[str,...]
    maximum_linodes_per_pg:int; maximum_pgs_per_customer:int|None
@dataclass(frozen=True)
class AvailabilityFact: region:str; service_or_type:str; available:bool
@dataclass(frozen=True)
class AccountSettingsFact: interfaces_for_new_linodes:str
@dataclass(frozen=True)
class LinodeFacts:
    username:str; unrestricted:bool; instances:tuple[InstanceFact,...]
    placement_groups:tuple[PlacementGroupFact,...]; vpcs:tuple[VpcFact,...]
    subnets:tuple[SubnetFact,...]; firewalls:tuple[FirewallFact,...]
    firewall_rules:tuple[FirewallRuleFact,...]; firewall_devices:tuple[FirewallDeviceFact,...]
    volumes:tuple[VolumeFact,...]; nodebalancers:tuple[NodeBalancerFact,...]
    nodebalancer_firewalls:tuple[NodeBalancerFirewallFact,...]
    nodebalancer_vpcs:tuple[NodeBalancerVpcFact,...]
    nodebalancer_configs:tuple[NodeBalancerConfigFact,...]
    nodebalancer_nodes:tuple[NodeBalancerNodeFact,...]
    nodebalancer_attachments:tuple[NodeBalancerAttachmentFact,...]
    region:RegionFact; account_availability:tuple[AvailabilityFact,...]
    type_availability:tuple[AvailabilityFact,...]; account_settings:AccountSettingsFact


def validate_identity(profile: dict, grants_status: int, grants_body: bytes, expected: str) -> str:
    if set(profile)!={"username"} or not isinstance(profile["username"],str) or profile["username"]!=expected:
        raise GateError("Linode identity mismatch")
    if grants_status!=204 or grants_body: raise GateError("unrestricted Linode user required")
    return expected


def collect_pages(fetch, page_size:int) -> list[dict]:
    if page_size != GATE_LIMITS["LINODE_PAGE_SIZE"]: raise GateError("wrong Linode page size")
    result=[]; ids=set(); expected_pages=None; expected_results=None
    for page in range(1,GATE_LIMITS["API_MAX_PAGES"]+1):
        doc=fetch(page)
        if not isinstance(doc,dict) or set(doc)!={"page","pages","results","data"}: raise GateError("invalid page envelope")
        if doc["page"]!=page or type(doc["pages"]) is not int or type(doc["results"]) is not int or not isinstance(doc["data"],list): raise GateError("invalid pagination metadata")
        expected_pages=doc["pages"] if expected_pages is None else expected_pages
        expected_results=doc["results"] if expected_results is None else expected_results
        if (doc["pages"],doc["results"])!=(expected_pages,expected_results): raise GateError("pagination changed")
        if not doc["data"] and page<expected_pages: raise GateError("early empty page")
        for obj in doc["data"]:
            if not isinstance(obj,dict) or type(obj.get("id")) not in {int,str} or obj["id"] in ids: raise GateError("duplicate/missing id")
            ids.add(obj["id"]); result.append(obj)
            if len(result)>GATE_LIMITS["API_TOTAL_ITEMS"]: raise GateError("item limit exceeded")
        if page==expected_pages: break
    else: raise GateError("page limit exceeded")
    if len(result)!=expected_results: raise GateError("result count mismatch")
    return result


def reconcile_identity_objects(objects, desired:dict[str,int], tags:tuple[str,str]) -> tuple[int,...]:
    found={}
    for obj in objects:
        label=obj.get("label"); objtags=tuple(sorted(obj.get("tags",())))
        if label in desired or all(t in objtags for t in tags):
            if label not in desired or obj.get("id")!=desired[label] or tuple(sorted(tags))!=objtags or label in found:
                raise GateError("live identity collision")
            found[label]=obj["id"]
    if set(found)!=set(desired): raise GateError("live identity incomplete")
    return tuple(found[k] for k in sorted(found))


_REQUIRED_CAPS={"Linodes","NodeBalancers","Block Storage","Block Storage Encryption","Cloud Firewall","VPCs"}
def validate_region(value:dict, expected_region:str) -> RegionFact:
    caps=value.get("capabilities")
    if value.get("id")!=expected_region or value.get("status")!="ok" or value.get("site_type")!="core" or not isinstance(caps,list) or len(caps)!=len(set(caps)):
        raise GateError("region identity/status invalid")
    if not _REQUIRED_CAPS.issubset(caps): raise GateError("required region capability missing")
    pg=[x for x in caps if x in {"Placement Group","Placement Groups"}]
    if len(pg)!=1: raise GateError("placement-group capability ambiguous")
    limits=value.get("placement_group_limits")
    if not isinstance(limits,dict) or type(limits.get("maximum_linodes_per_pg")) is not int or limits["maximum_linodes_per_pg"]<=0:
        raise GateError("invalid placement-group limits")
    maximum=limits.get("maximum_pgs_per_customer")
    if maximum is not None and (type(maximum) is not int or maximum<=0): raise GateError("invalid placement-group quota")
    return RegionFact(expected_region,str(value.get("label","")),str(value.get("country","")),"ok","core",tuple(caps),limits["maximum_linodes_per_pg"],maximum)


def validate_availability(services:list[dict], selected_types:list[str], types:list[dict], region:str) -> None:
    required={"Linodes","NodeBalancers","Block Storage","VPCs"}
    seen={x.get("service") for x in services if x.get("region")==region and x.get("available") is True}
    if not required.issubset(seen): raise GateError("service unavailable")
    rows=[x for x in types if x.get("region")==region]
    for typ in selected_types:
        match=[x for x in rows if x.get("type")==typ]
        if len(match)!=1 or match[0].get("available") is not True: raise GateError("selected type unavailable")


def validate_interface_generation(value:str) -> None:
    if value not in {"legacy_config_only","legacy_config_default_but_linode_allowed","linode_default_but_legacy_config_allowed"}:
        raise GateError("legacy_config interface generation not permitted")


def check_pg_quota(maximum:int|None, live_count:int, actions:list[list[str]]) -> str:
    create_sides=sum("create" in action for action in actions)
    if maximum is None: return "unlimited"
    if type(maximum) is not int or maximum<=0 or live_count+create_sides>maximum: raise GateError("placement-group quota exceeded")
    return "within-numeric-limit"


def normalize_node_status(value:object) -> str:
    if value=="Unknown": return "unknown"
    if value in {"UP","DOWN"}: return str(value)
    raise GateError("unknown NodeBalancer status")


def collect_linode(transport:Transport, query:LinodeQueryContext) -> LinodeFacts:
    headers=(("Accept","application/json"),("User-Agent","task8-infrastructure-guard/1"))
    def get(path:str, query_args:tuple[tuple[str,str],...]=(), expected:set[int]={200}):
        _, value=request_json(transport,ApiRequest("GET","https://api.linode.com",path,query_args,headers,None),expected_status=expected)
        return value
    profile=get("/v4/profile")
    response=transport.request(ApiRequest("GET","https://api.linode.com","/v4/profile/grants",(),headers,None))
    username=validate_identity(profile,response.status,response.body,query.expected_username)
    def page(path:str)->list[dict]:
        return collect_pages(lambda n:get(path,(("page",str(n)),("page_size",str(GATE_LIMITS["LINODE_PAGE_SIZE"])))),GATE_LIMITS["LINODE_PAGE_SIZE"])
    instances_raw=page("/v4/linode/instances")
    groups_raw=page("/v4/placement/groups")
    vpcs_raw=page("/v4/vpcs")
    firewalls_raw=page("/v4/networking/firewalls")
    volumes_raw=page("/v4/volumes")
    nbs_raw=page("/v4/nodebalancers")
    region_raw=get(f"/v4/regions/{query.region}")
    account_raw=get(f"/v4/account/availability/{query.region}")
    types_raw=get(f"/v4/regions/{query.region}/availability")
    settings_raw=get("/v4/account/settings")
    if not isinstance(account_raw,dict) or set(account_raw)!={"region","available","unavailable"} or account_raw["region"]!=query.region:
        raise GateError("account availability schema invalid")
    if not isinstance(account_raw["available"],list) or not isinstance(account_raw["unavailable"],list) or set(account_raw["available"])&set(account_raw["unavailable"]):
        raise GateError("account availability overlap")
    services=[{"region":query.region,"service":name,"available":True} for name in account_raw["available"]]
    if not isinstance(types_raw,list): raise GateError("type availability schema invalid")
    validate_availability(services,list(query.selected_types),types_raw,query.region)
    if not isinstance(settings_raw,dict) or set(settings_raw)!={"interfaces_for_new_linodes"}: raise GateError("account settings schema invalid")
    validate_interface_generation(settings_raw["interfaces_for_new_linodes"])
    region=validate_region(region_raw,query.region)
    def seq(value:object,name:str)->tuple:
        if not isinstance(value,list) or any(not isinstance(x,str) for x in value): raise GateError(f"{name} must be string list")
        return tuple(value)
    instances=tuple(InstanceFact(int(x["id"]),str(x["label"]),str(x["region"]),str(x["type"]),str(x["status"]),seq(x.get("tags",[]),"tags"),seq(x.get("ipv4",[]),"ipv4"),str(x.get("ipv6",""))) for x in instances_raw)
    groups=tuple(PlacementGroupFact(int(x["id"]),str(x["label"]),str(x["region"]),str(x.get("placement_group_type",x.get("group_type",""))),str(x["placement_group_policy"]),bool(x["is_compliant"]),tuple(PlacementGroupMemberFact(int(m["linode_id"]),bool(m["is_compliant"])) for m in x.get("members",[]))) for x in groups_raw)
    vpcs=tuple(VpcFact(int(x["id"]),str(x["label"]),str(x["region"]),str(x.get("description",""))) for x in vpcs_raw)
    subnets=[]
    for vpc in vpcs:
        for x in page(f"/v4/vpcs/{vpc.id}/subnets"):
            subnets.append(SubnetFact(int(x["id"]),vpc.id,str(x["label"]),str(x["ipv4"]),tuple(int(i) for i in x.get("linodes",[]))))
    firewalls=tuple(FirewallFact(int(x["id"]),str(x["label"]),str(x["status"]),seq(x.get("tags",[]),"tags"),str(x["rules"]["inbound_policy"]),str(x["rules"]["outbound_policy"])) for x in firewalls_raw)
    firewall_rules=[]; firewall_devices=[]
    for firewall in firewalls:
        rules=get(f"/v4/networking/firewalls/{firewall.id}/rules")
        if not isinstance(rules,dict) or set(rules)!={"inbound","outbound","inbound_policy","outbound_policy"}: raise GateError("firewall rules schema invalid")
        for direction in ("inbound","outbound"):
            if not isinstance(rules[direction],list): raise GateError("firewall rules list invalid")
            for index,x in enumerate(rules[direction]):
                addresses=x.get("addresses",{})
                firewall_rules.append(FirewallRuleFact(firewall.id,direction,index,str(x.get("label","")),str(x["action"]),str(x["protocol"]),x.get("ports"),seq(addresses.get("ipv4",[]),"ipv4"),seq(addresses.get("ipv6",[]),"ipv6")))
        for x in page(f"/v4/networking/firewalls/{firewall.id}/devices"):
            entity=x.get("entity",{})
            firewall_devices.append(FirewallDeviceFact(firewall.id,int(entity["id"]),str(entity["type"]),str(entity["label"]),str(entity["url"])))
    volumes=tuple(VolumeFact(int(x["id"]),str(x["label"]),str(x["region"]),int(x["size"]),x.get("linode_id"),str(x["filesystem_path"]),str(x["encryption"]),seq(x.get("tags",[]),"tags")) for x in volumes_raw)
    nbs=tuple(NodeBalancerFact(int(x["id"]),str(x["label"]),str(x["region"]),str(x["hostname"]),str(x["ipv4"]),x.get("ipv6"),seq(x.get("tags",[]),"tags"),int(x.get("client_conn_throttle",0)),NodeBalancerTransferFact(float(x.get("transfer",{}).get("total",0)),float(x.get("transfer",{}).get("in",0)),float(x.get("transfer",{}).get("out",0)))) for x in nbs_raw)
    nb_firewalls=[]; nb_vpcs=[]; configs=[]; nodes=[]
    for nb in nbs:
        fwdoc=get(f"/v4/nodebalancers/{nb.id}/firewalls")
        if not isinstance(fwdoc,dict) or set(fwdoc)!={"page","pages","results","data"} or (fwdoc["page"],fwdoc["pages"],fwdoc["results"],len(fwdoc["data"]))!=(1,1,1,1): raise GateError("NodeBalancer firewall envelope invalid")
        for x in fwdoc["data"]: nb_firewalls.append(NodeBalancerFirewallFact(nb.id,int(x["id"]),str(x["label"]),str(x["status"]),seq(x.get("tags",[]),"tags")))
        for x in page(f"/v4/nodebalancers/{nb.id}/vpcs"):
            nb_vpcs.append(NodeBalancerVpcFact(int(x["id"]),nb.id,int(x["vpc_id"]),int(x["subnet_id"]),str(x["ipv4_range"]),x.get("ipv6_range")))
        for x in page(f"/v4/nodebalancers/{nb.id}/configs"):
            config=NodeBalancerConfigFact(int(x["id"]),nb.id,int(x["port"]),str(x["protocol"]),str(x["algorithm"]),str(x["stickiness"]),str(x["proxy_protocol"]),str(x["check"]),x.get("check_path"),x.get("check_body"),bool(x["check_passive"]),int(x["check_interval"]),int(x["check_timeout"]),int(x["check_attempts"]),tuple(sorted((int(k),normalize_node_status(v)) for k,v in x.get("node_status",{}).items())))
            configs.append(config)
            for node in page(f"/v4/nodebalancers/{nb.id}/configs/{config.id}/nodes"):
                nodes.append(NodeBalancerNodeFact(int(node["id"]),nb.id,config.id,str(node["label"]),str(node["address"]),int(node["port"]),node["status"],int(node["weight"]),str(node["mode"]),node.get("subnet_id")))
    availability=tuple(AvailabilityFact(query.region,str(x),True) for x in account_raw["available"])
    type_availability=tuple(AvailabilityFact(query.region,str(x["type"]),bool(x["available"])) for x in types_raw)
    attachments=tuple(NodeBalancerAttachmentFact(n.nodebalancer_id,n.config_id,n.id,ident,n.address,n.port,n.subnet_id,n.mode) for n in nodes for label,ident in query.desired_ids if n.label==label)
    facts=LinodeFacts(username,True,instances,groups,vpcs,tuple(subnets),firewalls,tuple(firewall_rules),tuple(firewall_devices),volumes,nbs,tuple(nb_firewalls),tuple(nb_vpcs),tuple(configs),tuple(nodes),attachments,region,availability,type_availability,AccountSettingsFact(settings_raw["interfaces_for_new_linodes"]))
    _frozen(facts)
    return facts


def validate_linode(facts:LinodeFacts, query:LinodeQueryContext, live:LiveCheckContext) -> dict[str,object]:
    if facts.username!=query.expected_username or not facts.unrestricted: raise GateError("Linode identity mismatch")
    for obj in fields(facts): _frozen(getattr(facts,obj.name))
    if facts.region.id!=query.region or facts.account_settings.interfaces_for_new_linodes not in {"legacy_config_only","legacy_config_default_but_linode_allowed","linode_default_but_legacy_config_allowed"}: raise GateError("Linode region/settings mismatch")
    if query.desired_ids:
        reconcile_identity_objects(tuple({"id":x.id,"label":x.label,"tags":x.tags} for x in facts.instances),dict(query.desired_ids),query.identity_tags)
    if live.state_addresses and tuple(sorted(live.state_addresses))!=tuple(sorted(live.plan_addresses)) and query.intent=="outputs-only": raise GateError("state/plan address mismatch")
    if live.require_all_up:
        if any(normalize_node_status(n.status)!="UP" for n in facts.nodebalancer_nodes): raise GateError("all exact backends must be UP")
    return {"username":facts.username,"backend_statuses":tuple(normalize_node_status(n.status) for n in facts.nodebalancer_nodes)}

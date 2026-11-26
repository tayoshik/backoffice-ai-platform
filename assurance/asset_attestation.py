"""T110 signed change-control vs independent ARM read-only inventory.

NO Azure login or network access. Signatures only authenticate exact bytes
against externally controlled trust anchors; collector provenance remains
outside this local verifier.
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import uuid

SCHEMA = "backoffice-foundation-attestation/v1"
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")

class AttestationError(ValueError):
    """Fail closed when no signed, independently verified inventory exists."""

def reject(message):
    raise AttestationError("BLOCKED_T110: " + message)

def read_signed_json(path):
    try:
        raw=Path(path).read_bytes()
        if not raw or len(raw)>1048576: reject("empty or oversized evidence")
        def unique_pairs(pairs):
            out={}
            for k,v in pairs:
                if k in out: reject("duplicate JSON property")
                out[k]=v
            return out
        return json.loads(raw.decode("utf-8"),object_pairs_hook=unique_pairs,
            parse_constant=lambda _: reject("non-finite JSON number"))
    except AttestationError: raise
    except (ValueError,UnicodeError,OSError,TypeError):
        reject("missing or malformed signed evidence")

def openssl(args):
    try:
        return subprocess.run(["openssl",*args],check=True,stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,timeout=10).stdout
    except (FileNotFoundError,subprocess.CalledProcessError,subprocess.TimeoutExpired):
        reject("signature or public key verification failed")

def key_fingerprint(pub):
    return hashlib.sha256(openssl(
        ["pkey","-pubin","-in",str(pub),"-pubout","-outform","DER"])).hexdigest()

def check_signature(document,signature,pubkey,external_pin):
    if not SHA256.fullmatch(str(external_pin)): reject("missing pinned key fingerprint")
    actual=key_fingerprint(pubkey)
    if not hmac.compare_digest(actual,external_pin):
        reject("public key not trusted by separate enterprise policy")
    openssl(["pkeyutl","-verify","-rawin","-pubin","-inkey",str(pubkey),
        "-sigfile",str(signature),"-in",str(document)])
    return actual

def when_utc(value):
    try:
        if not isinstance(value,str) or not value.endswith("Z"): reject("non-UTC timestamp")
        d=datetime.fromisoformat(value.replace("Z","+00:00"))
        if d.utcoffset()!=timedelta(0): reject("non-UTC timestamp")
        return d
    except (TypeError,ValueError): reject("invalid timestamp")

def uuid_valid(value):
    try:
        if not isinstance(value,str) or str(uuid.UUID(value)).lower()!=value.lower():
            reject("invalid UUID")
    except (ValueError,TypeError,AttributeError):
        reject("invalid UUID")

def keys(obj,required,part):
    if not isinstance(obj,dict) or set(obj)!=set(required):
        reject("missing/unexpected field in "+part)

def scoped(value,fragment,parent):
    if not isinstance(value,str) or not value.lower().startswith(parent.lower()+"/") or fragment.lower() not in value.lower():
        reject("asset ID does not match tenant/subscription/resource group scope")

def validate_inventory(item,sub_id):
    keys(item,["resource_group_id","vnet_id","subnets","route_table","firewall",
        "storage","vault","log_analytics_id"],"inventory")
    rg=item["resource_group_id"]
    if not isinstance(rg,str) or not re.fullmatch(
        r"/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[^/]+",rg,re.I):
        reject("invalid resource group")
    if not rg.lower().startswith("/subscriptions/"+sub_id.lower()+"/"):
        reject("foreign subscription")
    vnet=item["vnet_id"]
    scoped(vnet,"/providers/Microsoft.Network/virtualNetworks/",rg)
    subs=item["subnets"]
    keys(subs,["app_integration","container_apps","private_endpoints","app_gateway"],"subnets")
    seen=[]
    for role,subnet in subs.items():
        keys(subnet,["id","nsg_id","route_table_id","delegation"],"subnet")
        scoped(subnet["id"],"/subnets/",vnet)
        seen.append(subnet["id"].lower())
        if role in ("app_integration","container_apps"):
            if subnet["delegation"] != {
                "app_integration":"Microsoft.Web/serverFarms",
                "container_apps":"Microsoft.App/environments"}[role]:
                reject("incorrect subnet delegation")
            scoped(subnet["nsg_id"],"/providers/Microsoft.Network/networkSecurityGroups/",rg)
            scoped(subnet["route_table_id"],"/providers/Microsoft.Network/routeTables/",rg)
    if len(set(seen))!=4: reject("subnet IDs not unique")
    rt=item["route_table"]
    keys(rt,["id","default_route"],"route table")
    scoped(rt["id"],"/providers/Microsoft.Network/routeTables/",rg)
    for role in ("app_integration","container_apps"):
        if subs[role]["route_table_id"].lower()!=rt["id"].lower():
            reject("outbound subnets not assigned approved UDR")
    route=rt["default_route"]
    keys(route,["address_prefix","next_hop_type","next_hop_ip"],"default route")
    if route["address_prefix"]!="0.0.0.0/0" or route["next_hop_type"]!="VirtualAppliance":
        reject("missing firewall forced-egress default route")
    fw=item["firewall"]
    keys(fw,["id","private_ip"],"firewall")
    scoped(fw["id"],"/providers/Microsoft.Network/azureFirewalls/",rg)
    if route["next_hop_ip"]!=fw["private_ip"]:
        reject("UDR next hop not the approved firewall IP")
    try:
        ip=ipaddress.ip_address(fw["private_ip"])
        if ip.version!=4 or not ip.is_private: reject("public/invalid firewall IP")
    except (ValueError,TypeError): reject("invalid firewall IP")
    storage=item["storage"]
    keys(storage,["id","public_network_access","shared_key_enabled"],"storage")
    scoped(storage["id"],"/providers/Microsoft.Storage/storageAccounts/",rg)
    if storage["public_network_access"]!="Disabled" or storage["shared_key_enabled"] is not False:
        reject("private storage/shared-key requirement violated")
    vault=item["vault"]
    keys(vault,["id","public_network_access"],"Key Vault")
    scoped(vault["id"],"/providers/Microsoft.KeyVault/vaults/",rg)
    if vault["public_network_access"]!="Disabled":
        reject("Key Vault public network exposure")
    scoped(item["log_analytics_id"],
        "/providers/Microsoft.OperationalInsights/workspaces/",rg)

def validate_bundle(*,approval_path,approval_sig_path,approver_pubkey_path,
    observation_path,observation_sig_path,observer_pubkey_path,
    trusted_approver_fingerprint,trusted_observer_fingerprint,current_commit,
    foundation_lock_sha256,workload_lock_sha256,now=None):
    """Two different signed sources and exact pre-plan source/inventory match.

    This cannot assert actual Azure read-only observations by itself.
    """
    a_fp=check_signature(approval_path,approval_sig_path,approver_pubkey_path,
        trusted_approver_fingerprint)
    o_fp=check_signature(observation_path,observation_sig_path,observer_pubkey_path,
        trusted_observer_fingerprint)
    if hmac.compare_digest(a_fp,o_fp): reject("approver and observer keys not independent")
    a=read_signed_json(approval_path)
    o=read_signed_json(observation_path)
    keys(a,["schema","kind","change_id","git_commit","tenant_id",
        "subscription_id","foundation_lock_sha256","workload_lock_sha256",
        "expires_at","approved_observer_principal_id","inventory"],"approval")
    keys(o,["schema","kind","change_id","git_commit","tenant_id",
        "subscription_id","observed_at","observer_principal_id","source",
        "inventory"],"observation")
    if a["schema"]!=SCHEMA or o["schema"]!=SCHEMA or a["kind"]!="approved-foundation-inventory" or o["kind"]!="arm-observer-inventory":
        reject("unexpected evidence type")
    if o["source"]!="ARM_READ_ONLY_INDEPENDENT":
        reject("observer provenance type invalid")
    if not isinstance(a["change_id"],str) or not re.fullmatch(r"CHG-[A-Za-z0-9-]{12,64}",a["change_id"]):
        reject("invalid change-control reference")
    for k in ("change_id","git_commit","tenant_id","subscription_id"):
        if a[k]!=o[k]: reject("tenant/change/source mismatch")
    for k in ("tenant_id","subscription_id"):
        uuid_valid(a[k])
    uuid_valid(a["approved_observer_principal_id"])
    uuid_valid(o["observer_principal_id"])
    if a["approved_observer_principal_id"].lower()!=o["observer_principal_id"].lower():
        reject("observer Entra principal not pinned by signed approval")
    if not GIT_SHA.fullmatch(str(current_commit)) or a["git_commit"]!=current_commit:
        reject("signed source commit not current checkout")
    for k,actual in (("foundation_lock_sha256",foundation_lock_sha256),
                      ("workload_lock_sha256",workload_lock_sha256)):
        if not SHA256.fullmatch(str(actual)) or a[k]!=actual:
            reject("provider lock hash differs from approval")
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None: reject("naive local timestamp")
    now=now.astimezone(timezone.utc)
    if not now<when_utc(a["expires_at"])<=now+timedelta(days=30):
        reject("approval expired or expiry too distant")
    if not now-timedelta(hours=24)<=when_utc(o["observed_at"])<=now+timedelta(minutes=5):
        reject("read-only ARM observation stale/future")
    validate_inventory(a["inventory"],a["subscription_id"])
    validate_inventory(o["inventory"],o["subscription_id"])
    if a["inventory"]!=o["inventory"]:
        reject("observed ARM assets differ from approved inventory")
    return {
        "status":"ATTESTED_MATCH_SYNTHETIC_TEST_ONLY",
        "change_id":a["change_id"],
        "approval_payload_sha256":hashlib.sha256(Path(approval_path).read_bytes()).hexdigest(),
        "observation_payload_sha256":hashlib.sha256(Path(observation_path).read_bytes()).hexdigest(),
        "live_azure_test":"NOT_EXECUTED_BY_VALIDATOR"
    }

"""T136: Blob Index Tag mutation threat model (offline; never attestation).

Do not infer tag integrity from unchanged blob ETag: Set Blob Tags does NOT
update the ETag. Shared Key off does NOT disable user-delegation SAS. Data
Contributor is a *blob-content* writer even without direct tags/write.

Synthetic snapshots and alleged scanner identities have no authentic origin.
No Azure calls, no key material, no tag updates and no document release.
"""
from __future__ import annotations

from dataclasses import dataclass
import fnmatch
import re

GUID = re.compile(r"[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}\Z")
ACCOUNT = re.compile(r"/subscriptions/([a-fA-F0-9-]{36})/resourceGroups/([a-zA-Z0-9_.()-]{1,90})/providers/Microsoft\.Storage/storageAccounts/([a-z0-9]{3,24})\Z", re.I)
TAG_WRITE = "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/tags/write"
BLOB_WRITE = "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/write"
USER_DELEGATION = "Microsoft.Storage/storageAccounts/blobServices/generateUserDelegationKey/action"
LIST_KEYS = "Microsoft.Storage/storageAccounts/listKeys/action"
OWNER = "b7e6dc6d-f1e8-4753-8033-0f276bb0955b"
CONTRIBUTOR = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"
READER = "2a2b9908-6ea1-4ae2-8e65-a410df84e7d1"


def _result(state, reason):
    return {"state": state, "reason": reason, "static_scope_correlated": state == "STATIC_TAG_RIGHTS_CONSISTENT_UNATTESTED",
            "publisher_attested": False, "defender_verified_clean": False,
            "document_release_authorized": False, "document_state": "PENDING_SCAN",
            "azure_environment_verified": False, "tags_immutable": False,
            "etag_proves_tag_integrity": False, "evidence_scope": "OFFLINE_SYNTHETIC_POLICY_SNAPSHOT"}


@dataclass(frozen=True)
class TagRightsPolicy:
    account_id: str
    quarantine_id: str
    management_group_ids: tuple[str, ...]
    uploader_id: str
    worker_id: str
    scanner_id: str
    auditor_id: str

    def __post_init__(self):
        match = ACCOUNT.fullmatch(self.account_id) if isinstance(self.account_id, str) else None
        if not match or not isinstance(self.quarantine_id, str) or self.quarantine_id.lower() != (self.account_id + "/blobServices/default/containers/quarantine").lower():
            raise ValueError("account/quarantine ARM IDs must be pinned")
        ids = (self.uploader_id, self.worker_id, self.scanner_id, self.auditor_id)
        if any(not isinstance(x, str) or not GUID.fullmatch(x) for x in ids) or len(set(x.lower() for x in ids)) != 4:
            raise ValueError("four distinct pinned principal IDs required")
        if (not isinstance(self.management_group_ids, tuple) or not 1 <= len(self.management_group_ids) <= 8
                or any(not isinstance(x, str) or not re.fullmatch(r"/providers/Microsoft\.Management/managementGroups/[A-Za-z0-9_.()-]{1,90}", x, re.I) for x in self.management_group_ids)
                or len(set(x.lower() for x in self.management_group_ids)) != len(self.management_group_ids)):
            raise ValueError("pin complete synthetic management group ancestry")

    @property
    def scopes(self):
        sub = "/".join(self.account_id.split("/")[:3])
        rg = "/".join(self.account_id.split("/")[:5])
        service = self.account_id + "/blobServices/default"
        return (*self.management_group_ids, sub, rg, self.account_id, service, self.quarantine_id)


def _acts(actions, operation):
    # Conservative: any matching wildcard counts as privilege even when the
    # caller claims an ABAC/notDataActions exclusion; conditions must be reviewed.
    return any(fnmatch.fnmatchcase(operation.lower(), a.lower()) for a in actions)


def audit_tag_rights(policy, snapshot):
    if not isinstance(policy, TagRightsPolicy):
        return _result("HOLD_POLICY", "pinned policy missing")
    if not isinstance(snapshot, dict) or set(snapshot) != {
            "mode", "export_complete", "scope_coverage", "principals", "role_definitions",
            "role_assignments", "storage_settings", "unresolved_access", "observation"}:
        return _result("HOLD_SNAPSHOT", "snapshot fields incomplete or unknown")
    if snapshot["mode"] != "OFFLINE_SYNTHETIC" or snapshot["export_complete"] is not True:
        return _result("HOLD_PROVENANCE", "synthetic snapshot provenance not asserted")
    scopes = snapshot["scope_coverage"]
    if not isinstance(scopes, list) or len(scopes) != len(policy.scopes):
        return _result("HOLD_SCOPE", "ancestor scope coverage incomplete")
    expected_scopes = {x.lower() for x in policy.scopes}
    if any(not isinstance(x, dict) or set(x) != {"scope", "complete"} or x["complete"] is not True or not isinstance(x["scope"], str) for x in scopes):
        return _result("HOLD_SCOPE", "scope listing invalid")
    if {x["scope"].lower() for x in scopes} != expected_scopes or len({x["scope"].lower() for x in scopes}) != len(scopes):
        return _result("HOLD_SCOPE", "ancestor scope missing, duplicated or replaced")
    identities = {"uploader": policy.uploader_id, "worker": policy.worker_id,
                  "scanner": policy.scanner_id, "auditor": policy.auditor_id}
    people = snapshot["principals"]
    if not isinstance(people, dict) or set(people) != set(identities):
        return _result("HOLD_PRINCIPALS", "principal mapping incomplete")
    for name, expected_id in identities.items():
        p = people[name]
        if not isinstance(p, dict) or set(p) != {"objectId", "principalType"} or not isinstance(p["objectId"], str) or p["objectId"].lower() != expected_id.lower() or p["principalType"] != "ServicePrincipal":
            return _result("HOLD_PRINCIPALS", "principal mismatch")
    # A missing row is not proof no grant exists; evidence must explicitly
    # cover all inherited scopes, tenant group grants, PIM and delegation.
    unresolved = snapshot["unresolved_access"]
    if not isinstance(unresolved, dict) or set(unresolved) != {
            "groups", "pim", "deny", "delegation", "external_sas", "conditional_assignments"}:
        return _result("HOLD_UNRESOLVED", "access channel inventory missing")
    if any(not isinstance(x, list) or x for x in unresolved.values()):
        return _result("HOLD_UNRESOLVED", "group/PIM/conditional/SAS access unknown")
    settings = snapshot["storage_settings"]
    expected_settings = {"allowSharedKeyAccess": False, "allowBlobPublicAccess": False,
                         "serviceSasBlocked": True, "accountSasBlocked": True,
                         "userDelegationSasReviewed": True, "tagSetChangesBlobEtag": False}
    if not isinstance(settings, dict) or set(settings) != set(expected_settings):
        return _result("HOLD_CREDENTIAL_SETTINGS", "storage control evidence missing")
    if any(type(settings[k]) is not bool or settings[k] is not v for k, v in expected_settings.items()):
        return _result("HOLD_CREDENTIAL_SETTINGS", "shared key, SAS, public or ETag claim unsafe")
    obs = snapshot["observation"]
    if (not isinstance(obs, dict) or set(obs) != {"tagResult", "etagBefore", "etagAfter", "sourceHashBefore", "sourceHashAfter"}
            or any(not isinstance(v, str) for v in obs.values())):
        return _result("HOLD_OBSERVATION", "invalid or missing synthetic observation")
    if obs["tagResult"] != "No threats found":
        return _result("HOLD_TAG_RESULT", "unexpected, malicious or missing scan tag")
    if (not re.fullmatch(r'"?(?:0x)?[a-fA-F0-9]{8,64}"?', obs["etagBefore"])
            or not re.fullmatch(r'"?(?:0x)?[a-fA-F0-9]{8,64}"?', obs["etagAfter"])
            or obs["etagBefore"].strip('"').lower() != obs["etagAfter"].strip('"').lower()
            or not re.fullmatch(r"[a-f0-9]{64}", obs["sourceHashBefore"])
            or obs["sourceHashBefore"] != obs["sourceHashAfter"]):
        return _result("HOLD_SOURCE", "content identity changed or invalid")
    definitions = snapshot["role_definitions"]
    grants = snapshot["role_assignments"]
    if not isinstance(definitions, list) or not 1 <= len(definitions) <= 48 or not isinstance(grants, list) or not 1 <= len(grants) <= 128:
        return _result("HOLD_ROLES", "role data unbounded or missing")
    by_id = {}
    for role in definitions:
        if not isinstance(role, dict) or set(role) != {"id", "roleType", "actions", "dataActions", "notActions", "notDataActions"}:
            return _result("HOLD_ROLES", "role definition schema invalid")
        rid = role["id"]
        if not isinstance(rid, str) or not GUID.fullmatch(rid) or rid.lower() in by_id or role["roleType"] not in ("BuiltInRole", "CustomRole"):
            return _result("HOLD_ROLES", "role identity invalid/duplicate")
        for field in ("actions", "dataActions", "notActions", "notDataActions"):
            v = role[field]
            if not isinstance(v, list) or len(v) > 128 or any(not isinstance(x, str) or not 1 <= len(x) <= 256 for x in v):
                return _result("HOLD_ROLES", "unknown role action")
        by_id[rid.lower()] = role
    observed = set()
    wanted = {
        (policy.scanner_id.lower(), policy.quarantine_id.lower(), OWNER),
        (policy.worker_id.lower(), policy.quarantine_id.lower(), READER),
        (policy.auditor_id.lower(), policy.quarantine_id.lower(), READER),
        (policy.uploader_id.lower(), policy.quarantine_id.lower(), READER),
    }
    for item in grants:
        if not isinstance(item, dict) or set(item) != {"principalId", "scope", "roleDefinitionId", "condition", "delegatedManagedIdentityResourceId"}:
            return _result("HOLD_ASSIGNMENT", "role assignment schema invalid")
        actor, scope, rid = (item[k] for k in ("principalId", "scope", "roleDefinitionId"))
        if any(not isinstance(x, str) for x in (actor, scope, rid)) or not GUID.fullmatch(actor) or not GUID.fullmatch(rid):
            return _result("HOLD_ASSIGNMENT", "invalid grant identity")
        actor, scope, rid = actor.lower(), scope.lower(), rid.lower()
        if scope not in expected_scopes:
            return _result("HOLD_SCOPE", "grant outside audited ancestor chain")
        if item["condition"] is not None or item["delegatedManagedIdentityResourceId"] is not None:
            return _result("HOLD_CONDITION", "conditional/delegated grant cannot be certified")
        if (actor, scope, rid) in observed:
            return _result("HOLD_DUPLICATE", "duplicate assignment")
        observed.add((actor, scope, rid))
        role = by_id.get(rid)
        if role is None:
            return _result("HOLD_UNRESOLVED_ROLE", "role definition missing")
        if role["roleType"] == "CustomRole":
            return _result("HOLD_CUSTOM_ROLE", "custom role effective rights not attested")
        if rid not in (OWNER, READER, CONTRIBUTOR):
            return _result("HOLD_UNKNOWN_ROLE", "unknown built-in role")
        if rid == OWNER and not _acts(role["dataActions"], TAG_WRITE):
            return _result("HOLD_ROLE_DEFINITION", "owner role must have documented tag-write capability")
        if rid == READER and (_acts(role["dataActions"], TAG_WRITE) or _acts(role["dataActions"], BLOB_WRITE)):
            return _result("HOLD_ROLE_DEFINITION", "reader role unexpectedly claims content/tag-write capability")
        # Frozen minimum risk categories, independent of potentially forged
        # role-definition claims; don't mark dangerous roles safe by omission.
        if rid == OWNER and actor != policy.scanner_id.lower():
            return _result("HOLD_UNTRUSTED_TAG_WRITER", "unapproved owner may set tags")
        if rid == CONTRIBUTOR:
            return _result("HOLD_QUARANTINE_CONTENT_WRITER", "content writer can replace blob/version or set tags on content creation")
        if _acts(role["actions"], LIST_KEYS) or _acts(role["actions"], USER_DELEGATION):
            return _result("HOLD_CREDENTIAL_ESCALATION", "keys or user delegation SAS generation")
        if _acts(role["dataActions"], TAG_WRITE) and actor != policy.scanner_id.lower():
            return _result("HOLD_UNTRUSTED_TAG_WRITER", "unexpected direct tag writer")
        if _acts(role["dataActions"], BLOB_WRITE) and actor != policy.scanner_id.lower():
            return _result("HOLD_QUARANTINE_CONTENT_WRITER", "unapproved content writer")
        if role["notActions"] or role["notDataActions"]:
            return _result("HOLD_ROLE_CONDITION", "complex exclusions require human review")
        if (actor, scope, rid) not in wanted:
            if scope != policy.quarantine_id.lower():
                return _result("HOLD_INHERITED_GRANT", "ancestor grant may override local policy")
            return _result("HOLD_UNAPPROVED_GRANT", "unapproved principal, role or scope")
    if observed != wanted:
        return _result("HOLD_MISSING_GRANT", "required post-upload roles not enumerated")
    # A matching ETag never attests tag integrity; the scanner itself can write
    # tags, and the synthetic snapshot has no independently signed provenance.
    return _result("STATIC_TAG_RIGHTS_CONSISTENT_UNATTESTED", "synthetic post-upload role model matches; tags are mutable even with matching ETag")


def audit_quarantine_hcl(rbac_text):
    """Find the known T135 quarantined uploader design exposure in source HCL.

    Scope-limited source check, not an HCL compiler, provider plan or RBAC
    effective-access verdict. Missing or restructured source fails closed.
    """
    if not isinstance(rbac_text, str) or len(rbac_text) > 100000:
        return _result("HOLD_TERRAFORM_INPUT", "missing or excessive Terraform source")
    block = re.search(r'resource\s+"azurerm_role_assignment"\s+"api_blob_contributor"\s*\{([^{}]*)\}', rbac_text)
    if not block:
        return _result("HOLD_TERRAFORM_UNRECOGNIZED", "known assignment not found")
    b = block.group(1)
    if re.search(r'role_definition_name\s*=\s*"Storage Blob Data Contributor"', b) and re.search(r'scope\s*=\s*azurerm_storage_container\.quarantine\.id', b):
        return _result("HOLD_DESIGN_CONTENT_WRITER", "current HCL grants API content write on quarantine; no post-upload sealing proven")
    return _result("HOLD_TERRAFORM_UNRECOGNIZED", "unrecognized API role/scope assignment")

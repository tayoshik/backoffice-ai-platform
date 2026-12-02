"""T135: fail-closed, offline Event Grid -> Service Bus IAM route review.

Synthetic role assignment and role-definition snapshots are NOT Azure-authenticated
attestation. Even a clean snapshot is only STATIC_ROUTE_CONSISTENT_UNATTESTED.
No network, credentials, scans, document transitions, or automatic remediation.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

_GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")
_SEG = r"[A-Za-z0-9_.()-]{1,90}"
_TOPIC = re.compile(rf"/subscriptions/([0-9a-fA-F-]{{36}})/resourceGroups/({_SEG})/providers/Microsoft\.EventGrid/topics/({_SEG})\Z", re.I)
_MG = re.compile(r"/providers/Microsoft\.Management/managementGroups/[A-Za-z0-9_.()-]{1,90}\Z", re.I)
_QUEUE = re.compile(rf"/subscriptions/([0-9a-fA-F-]{{36}})/resourceGroups/({_SEG})/providers/Microsoft\.ServiceBus/namespaces/({_SEG})/queues/({_SEG})\Z", re.I)

# Frozen Microsoft built-in-role catalog. Other role IDs, even with an approved
# display name, cannot satisfy this *static* contract.
BUILTINS = {
    "publisher": {
        "id": "d5a91429-5739-47e2-a06b-3470a27159e7",
        "name": "EventGrid Data Sender",
        "actions": ("Microsoft.Authorization/*/read", "Microsoft.EventGrid/topics/read", "Microsoft.EventGrid/domains/read", "Microsoft.EventGrid/partnerNamespaces/read", "Microsoft.Resources/subscriptions/resourceGroups/read", "Microsoft.EventGrid/namespaces/read"),
        "dataActions": ("Microsoft.EventGrid/events/send/action",),
    },
    "delivery": {
        "id": "69a216fc-b8fb-44d8-bc22-1f3c2cd27a39",
        "name": "Azure Service Bus Data Sender",
        "actions": ("Microsoft.ServiceBus/*/queues/read", "Microsoft.ServiceBus/*/topics/read", "Microsoft.ServiceBus/*/topics/subscriptions/read"),
        "dataActions": ("Microsoft.ServiceBus/*/send/action",),
    },
    "receiver": {
        "id": "4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0",
        "name": "Azure Service Bus Data Receiver",
        "actions": ("Microsoft.ServiceBus/*/queues/read", "Microsoft.ServiceBus/*/topics/read", "Microsoft.ServiceBus/*/topics/subscriptions/read"),
        "dataActions": ("Microsoft.ServiceBus/*/receive/action",),
    },
}


def _is_guid(v):
    return isinstance(v, str) and bool(_GUID.fullmatch(v))


def _hold(state, reason):
    return {
        "state": state, "reason": reason, "iam_snapshot_correlated": state == "STATIC_ROUTE_CONSISTENT_UNATTESTED",
        "publisher_attested": False, "defender_verified_clean": False,
        "document_release_authorized": False, "document_state": "PENDING_SCAN",
        "azure_environment_verified": False, "evidence_scope": "OFFLINE_SYNTHETIC_POLICY_SNAPSHOT",
    }


@dataclass(frozen=True)
class RoutePolicy:
    subscription_id: str
    topic_id: str
    scan_results_queue_id: str
    defender_publisher_object_id: str
    topic_delivery_identity_object_id: str
    worker_receiver_identity_object_id: str
    management_group_scopes: tuple[str, ...]

    def __post_init__(self):
        if not _is_guid(self.subscription_id) or not all(_is_guid(x) for x in (
            self.defender_publisher_object_id,
            self.topic_delivery_identity_object_id,
            self.worker_receiver_identity_object_id,
        )):
            raise ValueError("invalid pinned principal or subscription GUID")
        if len({x.lower() for x in (self.defender_publisher_object_id,
                                    self.topic_delivery_identity_object_id,
                                    self.worker_receiver_identity_object_id)}) != 3:
            raise ValueError("publisher, delivery, and receiver identities must be distinct")
        if (not isinstance(self.management_group_scopes, tuple)
                or not 1 <= len(self.management_group_scopes) <= 8
                or any(not isinstance(x, str) or not _MG.fullmatch(x) for x in self.management_group_scopes)
                or len(set(x.lower() for x in self.management_group_scopes)) != len(self.management_group_scopes)):
            raise ValueError("pin the synthetic root-to-leaf management group hierarchy")
        topic, queue = _TOPIC.fullmatch(self.topic_id) if isinstance(self.topic_id, str) else None, _QUEUE.fullmatch(self.scan_results_queue_id) if isinstance(self.scan_results_queue_id, str) else None
        if not topic or not queue or topic[1].lower() != self.subscription_id.lower() or queue[1].lower() != self.subscription_id.lower() or queue[4].lower() != "scan-results":
            raise ValueError("invalid topic/queue resource path or subscription")

    @property
    def ancestor_scopes(self):
        """Pinned management group chain plus resource/subscription ancestors."""
        sub = f"/subscriptions/{self.subscription_id}"
        def parents(resource):
            bits = resource.split("/")
            chain = [sub, "/".join(bits[:5])]
            # Queue has a Service Bus namespace parent; custom topic does not.
            if "namespaces" in [x.lower() for x in bits]:
                chain.append("/".join(bits[:-2]))
            chain.append(resource)
            return chain
        scopes = {x.lower(): x for x in self.management_group_scopes}
        for target in (self.topic_id, self.scan_results_queue_id):
            for scope in parents(target):
                scopes[scope.lower()] = scope
        return tuple(scopes.values())


def _validate_catalog(snapshot):
    if not isinstance(snapshot, list) or len(snapshot) != len(BUILTINS):
        return False
    expected_by_id = {v["id"]: v for v in BUILTINS.values()}
    found = set()
    for role in snapshot:
        if not isinstance(role, dict) or set(role) != {"id", "roleName", "roleType", "permissions"}:
            return False
        rid = role["id"]
        if not isinstance(rid, str) or rid.lower() not in expected_by_id or rid.lower() in found:
            return False
        found.add(rid.lower())
        spec = expected_by_id[rid.lower()]
        if role["roleType"] != "BuiltInRole" or role["roleName"] != spec["name"]:
            return False
        perm = role["permissions"]
        if not isinstance(perm, dict) or set(perm) != {"actions", "notActions", "dataActions", "notDataActions"}:
            return False
        if perm["notActions"] != [] or perm["notDataActions"] != []:
            return False
        for key in ("actions", "dataActions"):
            got = perm[key]
            if not isinstance(got, list) or len(got) != len(spec[key]) or any(not isinstance(x, str) for x in got):
                return False
            if set(x.lower() for x in got) != set(x.lower() for x in spec[key]):
                return False
    return found == set(expected_by_id)


def audit_delivery_route(policy: RoutePolicy, snapshot) -> dict:
    """Validate a user-supplied *complete synthetic* snapshot, never live RBAC.

    Fail closed on unknown role, any grant at an ancestor scope, incomplete scope
    coverage, groups, PIM/deny evidence, conditional role, or unbound identities.
    Fail closed on any additional relevant grant, including a different principal.
    """
    if not isinstance(policy, RoutePolicy):
        return _hold("HOLD_ROUTE_POLICY", "missing pinned policy")
    if not isinstance(snapshot, dict) or set(snapshot) != {
        "mode", "scope_coverage", "principals", "role_definitions", "role_assignments",
        "route_settings", "group_memberships", "deny_assignments", "eligible_assignments",
        "delegated_assignments", "export_complete",
    }:
        return _hold("HOLD_SNAPSHOT_SCHEMA", "unknown or incomplete snapshot envelope")
    if snapshot["mode"] != "OFFLINE_SYNTHETIC" or snapshot["export_complete"] is not True:
        return _hold("HOLD_SNAPSHOT_PROVENANCE", "missing synthetic scope-coverage assertion")
    if any(not isinstance(snapshot[x], list) or snapshot[x] for x in (
        "group_memberships", "deny_assignments", "eligible_assignments", "delegated_assignments"
    )):
        return _hold("HOLD_UNRESOLVED_IDENTITY", "group, deny, PIM or delegation requires independent review")
    scopes = snapshot["scope_coverage"]
    if not isinstance(scopes, list) or len(scopes) != len(policy.ancestor_scopes):
        return _hold("HOLD_SCOPE_COVERAGE", "missing or unexpected ancestor scope")
    covered = set()
    for row in scopes:
        if not isinstance(row, dict) or set(row) != {"scope", "complete"} or row["complete"] is not True or not isinstance(row["scope"], str):
            return _hold("HOLD_SCOPE_COVERAGE", "incomplete scope listing")
        if row["scope"].lower() in covered:
            return _hold("HOLD_SCOPE_COVERAGE", "duplicate ancestor scope listing")
        covered.add(row["scope"].lower())
    if covered != {x.lower() for x in policy.ancestor_scopes}:
        return _hold("HOLD_SCOPE_COVERAGE", "ancestor scope missing or replaced")
    principals = snapshot["principals"]
    roles = {
        "publisher": (policy.defender_publisher_object_id, "ServicePrincipal", "DEFENDER_SERVICE_PRINCIPAL"),
        "delivery": (policy.topic_delivery_identity_object_id, "ServicePrincipal", "EVENTGRID_TOPIC_SYSTEM_ASSIGNED"),
        "receiver": (policy.worker_receiver_identity_object_id, "ServicePrincipal", "WORKER_USER_ASSIGNED"),
    }
    if not isinstance(principals, dict) or set(principals) != set(roles):
        return _hold("HOLD_IDENTITY_BINDING", "invalid principal mapping")
    for identity, expected in roles.items():
        row = principals[identity]
        if (not isinstance(row, dict) or set(row) != {"objectId", "principalType", "bindingKind"}
            or not isinstance(row["objectId"], str)
            or (row["objectId"].lower(), row["principalType"], row["bindingKind"]) !=
               (expected[0].lower(), expected[1], expected[2])):
            return _hold("HOLD_IDENTITY_BINDING", "principal mismatch or wrong resource-kind binding")
    settings = snapshot["route_settings"]
    settings_expected = {
        "topicId": policy.topic_id,
        "queueId": policy.scan_results_queue_id,
        "topicSystemAssignedIdentity": True,
        "eventSubscriptionDeliveryIdentity": "SystemAssigned",
        "topicLocalAuthEnabled": False,
        "serviceBusLocalAuthEnabled": False,
        "defenderEnabled": True,
        "topicPublicNetworkAccessEnabled": True,
        "publicTopicExceptionApproved": True,
        "destinationType": "ServiceBusQueue",
    }
    if not isinstance(settings, dict) or set(settings) != set(settings_expected):
        return _hold("HOLD_ROUTE_CONFIGURATION", "missing/unknown Event Grid route settings")
    if any(type(v) is not type(settings_expected[k]) or
           (v.lower() if isinstance(v, str) and k in ("topicId", "queueId") else v)
           != (settings_expected[k].lower() if k in ("topicId", "queueId") else settings_expected[k])
           for k, v in settings.items()):
        return _hold("HOLD_ROUTE_CONFIGURATION", "unapproved route, public-topic exception or local auth")
    if not _validate_catalog(snapshot["role_definitions"]):
        return _hold("HOLD_ROLE_DEFINITIONS", "unknown/custom/tampered/broad role definition")
    grants = snapshot["role_assignments"]
    if not isinstance(grants, list) or not 3 <= len(grants) <= 128:
        return _hold("HOLD_ROLE_ASSIGNMENTS", "missing or unbounded grant list")
    expected_grants = {
        (policy.topic_id.lower(), policy.defender_publisher_object_id.lower(), BUILTINS["publisher"]["id"]),
        (policy.scan_results_queue_id.lower(), policy.topic_delivery_identity_object_id.lower(), BUILTINS["delivery"]["id"]),
        (policy.scan_results_queue_id.lower(), policy.worker_receiver_identity_object_id.lower(), BUILTINS["receiver"]["id"]),
    }
    seen = set()
    for grant in grants:
        if not isinstance(grant, dict) or set(grant) != {"principalId", "scope", "roleDefinitionId", "condition", "conditionVersion", "delegatedManagedIdentityResourceId"}:
            return _hold("HOLD_ROLE_ASSIGNMENTS", "invalid assignment schema")
        if any(not isinstance(grant[key], str) for key in ("scope", "principalId", "roleDefinitionId")):
            return _hold("HOLD_ROLE_ASSIGNMENTS", "invalid assignment type")
        scope, actor, role = grant["scope"].lower(), grant["principalId"].lower(), grant["roleDefinitionId"].lower()
        if scope not in covered:
            return _hold("HOLD_SCOPE_COVERAGE", "role assignment scope outside pinned chain")
        if grant["condition"] is not None or grant["conditionVersion"] is not None or grant["delegatedManagedIdentityResourceId"] is not None:
            return _hold("HOLD_ROLE_CONDITION", "conditional/delegated assignment not certified")
        entry = (scope, actor, role)
        if entry in seen:
            return _hold("HOLD_DUPLICATE_ASSIGNMENT", "duplicate role assignment")
        seen.add(entry)
        if entry not in expected_grants:
            if scope != policy.topic_id.lower() and scope != policy.scan_results_queue_id.lower():
                return _hold("HOLD_INHERITED_GRANT", "unexpected ancestor privilege")
            return _hold("HOLD_EXCESS_PERMISSION", "unknown principal, role or scope")
    if seen != expected_grants:
        return _hold("HOLD_MISSING_GRANT", "expected publisher, sender, or receiver assignment is missing")
    return _hold("STATIC_ROUTE_CONSISTENT_UNATTESTED", "synthetic assignments and built-in roles match the pinned policy; not Azure evidence")

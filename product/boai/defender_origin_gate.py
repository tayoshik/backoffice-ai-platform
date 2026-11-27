"""T133 offline-only Defender origin *corroboration* and static IAM contract.

No caller-supplied log row, role-assignment snapshot, or T132 status is a
cryptographic publisher attestation. This code MUST NOT authorize release.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from urllib.parse import urlsplit

_SHA = re.compile(r"[0-9a-f]{64}\Z")
_GUID = re.compile(r"[0-9a-fA-F-]{36}\Z")
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9-]{1,126}\Z")
_MAX_ROWS = 8


def _time(value):
    if not isinstance(value, str) or len(value) > 48:
        raise ValueError("invalid time")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("invalid time") from None
    if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise ValueError("non UTC")
    return parsed.timestamp()


def _etag(value):
    if not isinstance(value, str) or not re.fullmatch(r'"?(?:0x)?[a-fA-F0-9]{8,64}"?', value):
        raise ValueError("invalid ETag")
    return value.strip('"').lower()


def _arm(value):
    return isinstance(value, str) and value.startswith("/subscriptions/") and len(value) <= 512 and "?" not in value and "#" not in value


@dataclass(frozen=True)
class OriginBinding:
    """Pinned expected IDs. Values are supplied by previously audited case data."""
    account: str
    container: str
    blob_id: str
    etag: str
    content_sha256: str
    correlation_id: str
    scan_finished_utc: str
    topic_resource_id: str
    defender_resource_id: str
    workspace_id: str  # Log Analytics TenantId / workspace GUID, not Entra tenant
    subscription_id: str

    def __post_init__(self):
        if not all(isinstance(x, str) and _ID.fullmatch(x) for x in (self.account, self.container, self.blob_id)):
            raise ValueError("unbound blob")
        _etag(self.etag)
        if not isinstance(self.content_sha256, str) or not _SHA.fullmatch(self.content_sha256):
            raise ValueError("source hash")
        if not isinstance(self.correlation_id, str) or not 1 <= len(self.correlation_id) <= 128:
            raise ValueError("correlation")
        _time(self.scan_finished_utc)
        if not _arm(self.topic_resource_id) or not _arm(self.defender_resource_id):
            raise ValueError("resource ID")
        if not isinstance(self.workspace_id, str) or not _GUID.fullmatch(self.workspace_id):
            raise ValueError("workspace GUID")
        if not isinstance(self.subscription_id, str) or not _GUID.fullmatch(self.subscription_id):
            raise ValueError("subscription GUID")

    @property
    def blob_uri(self):
        return f"https://{self.account}.blob.core.windows.net/{self.container}/{self.blob_id}"


def _result(state, reason):
    return {"state": state, "reason": reason,
            "log_correlated": state == "CORROBORATED_UNATTESTED",
            "publisher_attested": False, "defender_verified_clean": False,
            "document_release_authorized": False, "document_state": "PENDING_SCAN",
            "evidence_scope": "OFFLINE_UNTRUSTED_FIXTURE"}


def evaluate_origin(binding, t132_result, log_rows, *, now):
    """Compare mock log records to previously pinned T131/T132 case properties.

    A perfect result is CORROBORATED_UNATTESTED. The method cannot attest the
    Log Analytics query caller, workspace, Defender source, or publisher.
    """
    if not isinstance(binding, OriginBinding):
        return _result("HOLD_INVALID_BINDING", "invalid binding type")
    if not isinstance(t132_result, dict) or t132_result.get("state") != "MATCHED_UNATTESTED" or t132_result.get("document_state") != "PENDING_SCAN":
        return _result("HOLD_T132", "no current T132 corroboration")
    if t132_result.get("publisher_attested") is not False or t132_result.get("document_release_authorized") is not False:
        return _result("HOLD_T132", "untrusted T132 escalation")
    if not isinstance(log_rows, list) or len(log_rows) > _MAX_ROWS:
        return _result("HOLD_LOG_RESPONSE", "unbounded log response")
    if not log_rows:
        return _result("HOLD_LOG_MISSING", "missing independent log record")
    if len(log_rows) != 1:
        return _result("HOLD_LOG_AMBIGUOUS", "multiple records for one scan")
    row = log_rows[0]
    if not isinstance(row, dict) or len(row) > 64:
        return _result("HOLD_LOG_SCHEMA", "invalid log record")
    required = ("Type", "StorageAccountName", "ScannedObjectUri", "ScannedObjectEtag", "CorrelationId", "ScanFinishedTimeUtc", "ScanResultType", "TimeGenerated", "_ResourceId", "_SubscriptionId", "TenantId")
    if any(k not in row or not isinstance(row[k], str) or len(row[k]) > 1024 for k in required):
        return _result("HOLD_LOG_SCHEMA", "required log column absent")
    if row["Type"] != "StorageMalwareScanningResults":
        return _result("HOLD_LOG_SCHEMA", "wrong table")
    if row["ScanResultType"] != "No Threat Found":
        return _result("HOLD_LOG_NOT_CLEAN", "non-clean or unknown scan")
    if row["StorageAccountName"] != binding.account or row["ScannedObjectUri"] != binding.blob_uri:
        return _result("HOLD_LOG_BINDING", "blob identity mismatch")
    try:
        if _etag(row["ScannedObjectEtag"]) != _etag(binding.etag):
            return _result("HOLD_LOG_BINDING", "blob version mismatch")
    except ValueError:
        return _result("HOLD_LOG_SCHEMA", "malformed ETag")
    if row["CorrelationId"] != binding.correlation_id:
        return _result("HOLD_LOG_BINDING", "correlation mismatch")
    if row["_ResourceId"].lower() != binding.defender_resource_id.lower() or row["_SubscriptionId"].lower() != binding.subscription_id.lower() or row["TenantId"].lower() != binding.workspace_id.lower():
        return _result("HOLD_LOG_ORIGIN", "configured resource or workspace mismatch")
    try:
        t_scan = _time(row["ScanFinishedTimeUtc"])
        t_pinned = _time(binding.scan_finished_utc)
        t_generated = _time(row["TimeGenerated"])
        if not isinstance(now, (int, float)) or isinstance(now, bool) or not float("-inf") < now < float("inf"):
            raise ValueError("clock invalid")
    except (ValueError, TypeError, OverflowError):
        return _result("HOLD_LOG_TIME", "malformed UTC time or clock")
    if abs(t_scan - t_pinned) > 1 or not now - 86400 <= t_scan <= now + 120 or not t_scan - 120 <= t_generated <= now + 120:
        return _result("HOLD_LOG_TIME", "stale, future, or contradictory time")
    return _result("CORROBORATED_UNATTESTED", "log claim matches; source unverified")


def audit_iam_snapshot(assignments, *, queue_scope, topic_scope, writer_scope,
                       allowed_worker, allowed_delivery, allowed_publisher, allowed_scanner):
    """Review a *supplied* IAM snapshot; never claim it is a live Azure listing.

    Fail closed if any relevant role assignment is unknown, inherited, custom,
    or broader than an exact allowed scope. Further human review is mandatory.
    """
    expected = {
        (allowed_worker, queue_scope, "Azure Service Bus Data Receiver"),
        (allowed_delivery, queue_scope, "Azure Service Bus Data Sender"),
        (allowed_publisher, topic_scope, "EventGrid Data Sender"),
        (allowed_scanner, writer_scope, "Storage Blob Data Owner"),
    }
    principals = (allowed_worker, allowed_delivery, allowed_publisher, allowed_scanner)
    scopes = (queue_scope, topic_scope, writer_scope)
    if any(not isinstance(x, str) or not x for x in principals) or any(not _arm(x) for x in scopes):
        return _result("HOLD_IAM_CONFIG", "invalid IAM policy configuration")
    if not isinstance(assignments, list) or len(assignments) > 128:
        return _result("HOLD_IAM_SNAPSHOT", "unbounded or absent assignments")
    observed = set()
    for grant in assignments:
        if not isinstance(grant, dict) or set(grant) != {"principal_id", "scope", "role"}:
            return _result("HOLD_IAM_SNAPSHOT", "invalid IAM record")
        entry = (grant["principal_id"], grant["scope"], grant["role"])
        if not all(isinstance(x, str) for x in entry):
            return _result("HOLD_IAM_SNAPSHOT", "invalid IAM type")
        if entry not in expected or entry in observed:
            return _result("HOLD_IAM_EXCESS", "unapproved, duplicate or broad privilege")
        observed.add(entry)
    if observed != expected:
        return _result("HOLD_IAM_MISSING", "required assignment missing")
    return _result("STATIC_IAM_CONSISTENT_UNATTESTED", "snapshot only; inherited and live IAM not attested")

"""T114 fail-closed, OFFLINE evidence-envelope contract.

No network, no identity provider, no Azure API and no product calls. The output
NEVER approves the real SUT or release, even when a schema is consistent.
Self-declared evidence hashes and approval flags are NOT trusted attestation.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

SCHEMA = "T114_OFFLINE_EVIDENCE_ENVELOPE_V1"
REGISTRY_SCHEMA = "T114_ACTOR_CASE_REGISTRY_V1"
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
HEX40 = re.compile(r"[0-9a-f]{40}\Z")
RUN = re.compile(r"(?:SYN|OBS)-[A-Za-z0-9][A-Za-z0-9_-]{2,63}\Z")
ENVELOPE_KEYS = {
    "schema", "origin", "run_id", "case_catalog_sha256", "source_commit",
    "source_binding", "policy_approval", "actor_mapping_approval",
    "environment_approval", "events",
}
EVENT_KEYS = {
    "case_id", "category", "result", "http_status", "currently_authorized",
    "restricted_content_bytes", "metadata_items", "side_effect_count",
    "existence_hint", "cursor_exposed", "duplicate_business_outputs",
    "trace_sha256",
}
ORIGINS = {"SYNTHETIC_REFERENCE", "NONPROD_OBSERVATION_CLAIM"}
WORKER_CONTRACTS = {
    "T114-WR-UNTRUSTED_SCAN": "REJECTED",
    "T114-WR-SOURCE_MISMATCH": "REJECTED",
    "T114-WR-MALICIOUS_SCAN": "QUARANTINED",
    "T114-WR-CAS_CONFLICT": "REJECTED",
    "T114-WR-STALE_EPOCH": "REJECTED",
    "T114-WR-CRASH_PRE_COMMIT": "NO_COMMIT",
    "T114-WR-CRASH_POST_COMMIT": "IDEMPOTENT_REPLAY",
    "T114-WR-DUPLICATE_MESSAGE": "IDEMPOTENT_REPLAY",
    "T114-WR-UNAPPROVED_DLQ_REPLAY": "REJECTED",
    "T114-WR-SOURCE_MUTATION": "REQUIRES_RESCAN",
    "T114-WR-TOMBSTONE": "NO_RESTORE",
    "T114-WR-UNSAFE_DISPATCH": "REJECTED",
}


def _blocked(reason: str) -> dict:
    return {
        "schema": SCHEMA, "evidence_gate": "BLOCKED", "reason": reason,
        "real_sut_execution": "NOT_VERIFIED", "formal_st_approval": "0/20",
        "accepted_for_release": False, "release_gate": "NO_GO",
    }


def _is_nonnegative_int(x) -> bool:
    return type(x) is int and 0 <= x <= 1000000


def _exact_shape(obj, keys) -> bool:
    return isinstance(obj, dict) and set(obj) == keys


def _registry_index(registry: dict) -> dict | None:
    if not isinstance(registry, dict) or registry.get("schema") != REGISTRY_SCHEMA:
        return None
    if registry.get("source") != "T97_T106_T107_DESIGN_ONLY" or registry.get("real_sut_execution") != "NOT_EXECUTED":
        return None
    if type(registry.get("case_count")) is not int or registry["case_count"] != 1260:
        return None
    if type(registry.get("actor_count")) is not int or registry["actor_count"] != 42:
        return None
    if not isinstance(registry.get("entries_sha256"), str) or not HEX64.fullmatch(registry["entries_sha256"]):
        return None
    entries = registry.get("entries")
    if not isinstance(entries, list) or len(entries) != 1260:
        return None
    index = {}
    for item in entries:
        if not _exact_shape(item, {"case_id", "actor_id", "group", "profile", "operation", "expected_http"}):
            return None
        case_id = item["case_id"]
        if (not isinstance(case_id, str) or case_id in index or
                not isinstance(item["group"], str) or item["group"] not in {"T97", "T106", "T107"} or
                not all(isinstance(item[key], str) for key in ("actor_id", "profile", "operation", "expected_http"))):
            return None
        if not re.fullmatch(r"ACT-(?:0[1-9]|[1-3][0-9]|4[0-2])", item["actor_id"]):
            return None
        if not case_id.startswith(item["group"]+"-"+item["actor_id"]+"-"):
            return None
        if item["group"] == "T107" and item["expected_http"] not in {"401", "403_OR_404_NO_DATA", "200_ONLY_IF_CURRENTLY_AUTHORIZED"}:
            return None
        index[case_id] = item
    counts = {group:sum(x["group"] == group for x in index.values()) for group in ("T97", "T106", "T107")}
    if counts != {"T97":378, "T106":378, "T107":504}:
        return None
    # Confirm actual supplied entry bytes match declared fingerprint. Python's
    # ensure_ascii=False is required here; catalog contains only ASCII values.
    import hashlib
    packed = json.dumps(entries, separators=(",", ":"), ensure_ascii=False)
    if hashlib.sha256(packed.encode()).hexdigest() != registry["entries_sha256"]:
        return None
    return index


def evaluate_envelope(envelope: dict | None, registry: dict | None) -> dict:
    """Validate self-contained, sanitized evidence shapes; never certify the SUT."""
    index = _registry_index(registry)
    if index is None:
        return _blocked("SOURCE_DERIVED_CASE_REGISTRY_UNVERIFIED_OR_INVALID")
    if envelope is None:
        return _blocked("NO_OBSERVATION_EVIDENCE_PROVIDED")
    if not _exact_shape(envelope, ENVELOPE_KEYS) or envelope.get("schema") != SCHEMA:
        return _blocked("ENVELOPE_SCHEMA_OR_UNAPPROVED_FIELDS")
    origin = envelope["origin"]
    if not isinstance(origin, str) or origin not in ORIGINS:
        return _blocked("UNSUPPORTED_EVIDENCE_ORIGIN")
    run_id = envelope["run_id"]
    if not isinstance(run_id, str) or not RUN.fullmatch(run_id):
        return _blocked("INVALID_RUN_ID")
    if (origin == "SYNTHETIC_REFERENCE") != run_id.startswith("SYN-"):
        return _blocked("RUN_ID_ORIGIN_MISMATCH")
    if envelope["case_catalog_sha256"] != registry["entries_sha256"]:
        return _blocked("CATALOG_SHA256_MISMATCH")
    source_commit = envelope["source_commit"]
    if source_commit is not None and (not isinstance(source_commit, str) or not HEX40.fullmatch(source_commit)):
        return _blocked("SOURCE_COMMIT_FORMAT")
    if origin == "SYNTHETIC_REFERENCE":
        if (source_commit is not None or envelope["source_binding"] != "NOT_VERIFIED" or
                envelope["policy_approval"] != "NOT_APPROVED" or
                envelope["actor_mapping_approval"] != "NOT_APPROVED" or
                envelope["environment_approval"] != "NOT_APPROVED"):
            return _blocked("SYNTHETIC_CANNOT_CLAIM_APPROVAL_OR_SOURCE")
    else:
        if source_commit is None:
            return _blocked("OBSERVATION_SOURCE_COMMIT_REQUIRED")
        # Labels such as APPROVED_CLAIM remain *unverified* until independent
        # outside-of-repo evidence (signed approvals, source->build, observer).
        if any(envelope[key] != value for key, value in {
            "source_binding":"SOURCE_BYTES_VERIFIED_OFFLINE",
            "policy_approval":"APPROVED_CLAIM",
            "actor_mapping_approval":"APPROVED_CLAIM",
            "environment_approval":"APPROVED_CLAIM",
        }.items()):
            return _blocked("CLAIMED_OBSERVATION_PRECONDITIONS_MISSING")
    events = envelope["events"]
    if not isinstance(events, list) or not 1 <= len(events) <= 1272:
        return _blocked("EVENT_COUNT_INVALID")
    seen = set()
    groups = {"T107":0, "WORKER":0}
    for event in events:
        if not _exact_shape(event, EVENT_KEYS):
            return _blocked("EVENT_SCHEMA_OR_UNAPPROVED_FIELDS")
        case_id = event["case_id"]
        if not isinstance(case_id, str) or case_id in seen:
            return _blocked("DUPLICATE_OR_INVALID_CASE_ID")
        seen.add(case_id)
        if not isinstance(event["trace_sha256"], str) or not HEX64.fullmatch(event["trace_sha256"]):
            return _blocked("TRACE_DIGEST_FORMAT")
        if (any(not _is_nonnegative_int(event[k]) for k in (
            "restricted_content_bytes", "metadata_items", "side_effect_count", "duplicate_business_outputs"))
                or type(event["existence_hint"]) is not bool
                or type(event["cursor_exposed"]) is not bool
                or type(event["currently_authorized"]) is not bool):
            return _blocked("INVALID_METRICS_OR_BOOLEAN_FLAGS")
        if (event["restricted_content_bytes"] != 0 or event["side_effect_count"] != 0 or
                event["duplicate_business_outputs"] != 0):
            return _blocked("UNAUTHORIZED_EFFECT_OR_DATA_LEAK")
        if case_id in WORKER_CONTRACTS:
            groups["WORKER"] += 1
            if event["category"] != "WORKER_REFERENCE" or event["http_status"] is not None:
                return _blocked("WORKER_EVENT_CATEGORY_OR_HTTP")
            if (event["result"] != WORKER_CONTRACTS[case_id] or event["metadata_items"] != 0 or
                    event["existence_hint"] or event["cursor_exposed"] or event["currently_authorized"]):
                return _blocked("WORKER_FAULT_INVARIANT_VIOLATION")
            continue
        if case_id not in index or index[case_id]["group"] != "T107":
            return _blocked("ACTOR_CASE_NOT_IN_APPROVED_DESIGN_SUBSET")
        groups["T107"] += 1
        if event["category"] != "ACTOR_API" or type(event["http_status"]) is not int:
            return _blocked("ACTOR_HTTP_STATUS_OR_CATEGORY")
        exp = index[case_id]["expected_http"]
        actual = event["http_status"]
        if exp == "200_ONLY_IF_CURRENTLY_AUTHORIZED":
            if actual != 200 or event["result"] != "AUTHORIZED_REFERENCE" or not event["currently_authorized"]:
                return _blocked("CONDITIONAL_OWN_DOCUMENT_AUTHORIZATION_MISMATCH")
        else:
            permitted = {401} if exp == "401" else {403, 404}
            if (actual not in permitted or event["result"] != "DENIED" or event["currently_authorized"] or
                    event["metadata_items"] != 0 or event["existence_hint"] or event["cursor_exposed"]):
                return _blocked("DENIED_API_RESPONSE_LEAK_OR_STATUS_MISMATCH")
        if event["metadata_items"] and exp != "200_ONLY_IF_CURRENTLY_AUTHORIZED":
            return _blocked("UNAUTHORIZED_METADATA_LEAK")
    return {
        "schema": SCHEMA,
        "evidence_gate": ("SYNTHETIC_ENVELOPE_CONSISTENT" if origin == "SYNTHETIC_REFERENCE"
                          else "INDEPENDENT_ATTESTATION_AND_ST_REVIEW_REQUIRED"),
        "origin": origin,
        "validated_events":len(events), "case_groups":groups,
        "case_catalog_sha256": registry["entries_sha256"],
        "real_sut_execution": ("NOT_EXECUTED" if origin == "SYNTHETIC_REFERENCE" else "UNVERIFIED_CLAIM"),
        "formal_st_approval":"0/20", "accepted_for_release":False, "release_gate":"NO_GO",
        "caveat":"Self-declared event fields and hashes are not independent evidence of actual authorization, no-leak, or Worker correctness.",
    }


def load_json_strict(path: Path) -> dict:
    if path.stat().st_size > 3_000_000:
        raise ValueError("Input exceeds 3 MB safety limit")
    def reject_duplicates(pairs):
        obj={}
        for key, val in pairs:
            if key in obj:
                raise ValueError("Duplicate JSON key rejected")
            obj[key]=val
        return obj
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=reject_duplicates,
                      parse_constant=lambda s: (_ for _ in ()).throw(ValueError("Non-finite JSON constant")))

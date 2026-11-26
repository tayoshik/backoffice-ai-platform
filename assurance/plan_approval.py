"""T111 independent two-reviewer signed Terraform saved-plan hash check.

OFFLINE only: this module hashes plan bytes and validates two signed
review records, but does NOT parse Terraform binary plans, inspect provider
credentials, read Azure, authorize apply or verify external reviewer roles.
"""
from __future__ import annotations
from datetime import datetime,timedelta,timezone
import hashlib
import hmac
from pathlib import Path
import re

from assurance.asset_attestation import (
    AttestationError,check_signature,read_signed_json,when_utc,uuid_valid,
)

SCHEMA="backoffice-terraform-plan-review/v1"
SHA256=re.compile(r"[0-9a-f]{64}\Z")
GIT=re.compile(r"[0-9a-f]{40}\Z")
BACKEND=re.compile(r"/subscriptions/([0-9a-fA-F-]{36})/resourceGroups/[^/]+/providers/Microsoft\.Storage/storageAccounts/[^/]+\Z",re.I)
FIELDS={
    "schema","kind","change_id","git_commit","tenant_id","subscription_id",
    "root","operation","backend_resource_id","backend_state_key",
    "provider_lock_sha256","plan_sha256","reviewed_at","expires_at",
    "reviewer_principal_id",
}
COMMON=FIELDS-{"reviewer_principal_id","reviewed_at"}
class PlanApprovalError(ValueError):
    """Reject missing, expired, wrong-target or forged saved-plan approvals."""

def reject(reason):
    raise PlanApprovalError("BLOCKED_T111: "+reason)

def file_sha256(path):
    try:
        p=Path(path)
        if not p.is_file() or p.stat().st_size==0:
            reject("missing or empty saved Terraform plan")
        h=hashlib.sha256()
        with p.open("rb") as f:
            for block in iter(lambda:f.read(1<<20),b""):
                h.update(block)
        return h.hexdigest()
    except OSError:
        reject("saved Terraform plan cannot be read")

def verify_plan_approval(*,plan_path,review_paths,signature_paths,
    public_key_paths,trusted_key_fingerprints,trusted_reviewer_principal_ids,
    expected_change_id,expected_git_commit,expected_provider_lock_sha256,
    expected_root,expected_operation,expected_tenant_id,
    expected_subscription_id,expected_backend_resource_id,
    expected_backend_state_key,now=None):
    """Match two independently verified signed reviews to the same plan bytes.

    Trusted expected targets must be supplied by a separate enterprise
    policy/runner, not by the submitted untrusted JSON documents.
    """
    if any(len(item)!=2 for item in (review_paths,signature_paths,
            public_key_paths,trusted_key_fingerprints,
            trusted_reviewer_principal_ids)):
        reject("exactly two independent reviewer records are required")
    if expected_root not in ("foundation","workload"):
        reject("unexpected Terraform state root")
    if expected_operation not in ("apply","destroy"):
        reject("unrecognized approved plan operation")
    if not isinstance(expected_change_id,str) or not re.fullmatch(
            r"CHG-[A-Za-z0-9-]{12,64}",expected_change_id):
        reject("invalid external change control")
    if not GIT.fullmatch(str(expected_git_commit)) or not SHA256.fullmatch(
            str(expected_provider_lock_sha256)):
        reject("invalid externally authorized source/lock hash")
    for value in (expected_tenant_id,expected_subscription_id,
                  *trusted_reviewer_principal_ids):
        try: uuid_valid(value)
        except AttestationError: reject("invalid external identity pin")
    if trusted_reviewer_principal_ids[0].lower()==trusted_reviewer_principal_ids[1].lower():
        reject("reviewers must be different enterprise principals")
    if not isinstance(expected_backend_resource_id,str):
        reject("backend storage ARM ID not externally pinned")
    m=BACKEND.fullmatch(expected_backend_resource_id)
    if not m or m.group(1).lower()!=expected_subscription_id.lower():
        reject("backend subscription not approved")
    if not isinstance(expected_backend_state_key,str) or not expected_backend_state_key.strip() or (
            ".." in expected_backend_state_key or "\x00" in expected_backend_state_key):
        reject("backend state key not independently pinned")
    actual_hash=file_sha256(plan_path)
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None: reject("wallclock timestamp must be timezone-aware")
    now=now.astimezone(timezone.utc)
    approved=[]
    signers=[]
    for i in range(2):
        try:
            signer=check_signature(review_paths[i],signature_paths[i],
                public_key_paths[i],trusted_key_fingerprints[i])
            doc=read_signed_json(review_paths[i])
            if not isinstance(doc,dict) or set(doc)!=FIELDS:
                reject("missing/unexpected plan review field")
            for field,expected in (
                ("schema",SCHEMA),
                ("kind","signed-plan-review"),
                ("change_id",expected_change_id),
                ("git_commit",expected_git_commit),
                ("provider_lock_sha256",expected_provider_lock_sha256),
                ("root",expected_root),
                ("operation",expected_operation),
                ("tenant_id",expected_tenant_id),
                ("subscription_id",expected_subscription_id),
                ("backend_resource_id",expected_backend_resource_id),
                ("backend_state_key",expected_backend_state_key),
                ("plan_sha256",actual_hash),
                ("reviewer_principal_id",trusted_reviewer_principal_ids[i]),
            ):
                if doc[field]!=expected:
                    reject("review does not match separately approved "+field)
            signed_at=when_utc(doc["reviewed_at"])
            expires=when_utc(doc["expires_at"])
            if not now-timedelta(hours=24)<=signed_at<=now+timedelta(minutes=5):
                reject("reviewer approval timestamp expired or future-dated")
            if not now<expires<=now+timedelta(days=7):
                reject("review expired or expiry horizon excessive")
            if signed_at>expires: reject("reviewer signed after expiry")
            approved.append(doc)
            signers.append(signer)
        except AttestationError:
            reject("signature, document or timestamp did not validate")
    if hmac.compare_digest(signers[0],signers[1]):
        reject("both reviews were signed with same key")
    if any(approved[0][k]!=approved[1][k] for k in COMMON):
        reject("independent reviewers approved different plans or targets")
    return {
        "status":"SIGNED_PLAN_HASH_MATCH_SYNTHETIC_TEST_ONLY",
        "change_id":expected_change_id,
        "root":expected_root,
        "operation":expected_operation,
        "plan_sha256":actual_hash,
        "review_count":2,
        "azure_plan_executed_by_checker":False,
        "apply_authorized_by_checker":False,
    }

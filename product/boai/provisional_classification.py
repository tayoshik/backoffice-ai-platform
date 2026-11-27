"""T141 offline-only, provisional ABAC draft for 42 synthetic BOAI actors.

This is NOT REQ-073's approved canonical taxonomy, an Entra authorization
engine, an actual T118 integration, or a document-release permission check.
Every decision denies real access and every effect executor is never invoked.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import re

DEPARTMENTS = (
    'Human Resources', 'Labor Relations', 'Accounting', 'Finance',
    'Corporate Planning and Management Accounting', 'Investor Relations',
    'General Affairs', 'Procurement', 'Executive Secretariat', 'Legal',
    'Compliance and Risk Management', 'Internal Audit',
    'Information Systems', 'Business Process Improvement',
)
ROLES = ('VIEWER', 'REGISTRAR', 'DEPARTMENT_MANAGER')
DRAFT_LEVELS = ('T141_DRAFT_INTERNAL', 'T141_DRAFT_CONFIDENTIAL',
                'T141_DRAFT_RESTRICTED')
OPERATIONS = (
    'VIEW_METADATA', 'READ_CONTENT', 'SEARCH', 'SUMMARIZE',
    'VIEW_TAGS', 'EDIT_TAGS', 'DELETE', 'MANAGE_ACL', 'UPLOAD', 'DOWNLOAD',
)
PENDING_APPROVAL = 'PENDING_BUSINESS_OWNER'
PROVISIONAL_SOURCE = 'T141_PROVISIONAL_UNAPPROVED'
SYNTHETIC_IDENTITY = 'SYNTHETIC_LOCAL_ONLY'
PENDING_DOCUMENT = 'PENDING_SCAN'
READ_PERMISSIONS = frozenset({'VIEW_METADATA', 'VIEW_TAGS'})
NEEDS_REAL_SCAN = frozenset({'READ_CONTENT','SEARCH','SUMMARIZE','DOWNLOAD'})
_ID = re.compile(r'DOC-[a-z0-9]{6,30}\Z')
_ACTOR = re.compile(r'ACT-([0-9]{2})\Z')


def actor_slot(actor_id: str):
    """Return the exact T118 local synthetic actor roster entry or None."""
    if not isinstance(actor_id, str):
        return None
    m = _ACTOR.fullmatch(actor_id)
    if not m:
        return None
    idx = int(m.group(1))
    if not 1 <= idx <= 42:
        return None
    return (1+(idx-1)//3, ROLES[(idx-1)%3])


@dataclass(frozen=True)
class Actor:
    actor_id: str
    department: int
    role: str
    active: bool = True
    identity_source: str = SYNTHETIC_IDENTITY
    epoch: int = 1


@dataclass(frozen=True)
class Document:
    doc_id: str
    department: int
    owner: str
    classification: str
    source_state: str = PENDING_DOCUMENT
    version: int = 1
    acl_epoch: int = 1
    grants: tuple[tuple[str,str], ...] = ()


@dataclass(frozen=True)
class DecisionContext:
    policy_revision: int = 1
    document_version: int = 1
    acl_epoch: int = 1
    actor_epoch: int = 1
    classification_source: str = PROVISIONAL_SOURCE
    business_approval: str = PENDING_APPROVAL
    scan_attested: bool = False


def _result(state, reason, *, policy_match=False):
    return {
        'state': state, 'reason': reason,
        'provisional_policy_match': policy_match,
        'authorization_granted': False,
        'business_policy_approved': False,
        'classification_canonical': False,
        'publisher_attested': False,
        'defender_verified_clean': False,
        'document_release_authorized': False,
        'search_index_authorized': False,
        'summarization_authorized': False,
        'document_state': PENDING_DOCUMENT,
        'release': 'NO_GO',
        'policy_scope': 'OFFLINE_SYNTHETIC_UNAPPROVED',
    }


def _valid_actor(actor):
    if not isinstance(actor, Actor):
        return False
    expected = actor_slot(actor.actor_id)
    return (expected == (actor.department, actor.role)
            and type(actor.active) is bool
            and actor.identity_source == SYNTHETIC_IDENTITY
            and type(actor.epoch) is int and actor.epoch > 0)


def _valid_doc(doc):
    if not isinstance(doc, Document):
        return False
    owner = actor_slot(doc.owner)
    if (not isinstance(doc.doc_id,str) or not _ID.fullmatch(doc.doc_id)
        or type(doc.department) is not int or not 1 <= doc.department <= 14
        or owner is None or owner[0] != doc.department
        or doc.classification not in DRAFT_LEVELS
        or doc.source_state != PENDING_DOCUMENT
        or type(doc.version) is not int or doc.version <= 0
        or type(doc.acl_epoch) is not int or doc.acl_epoch <= 0
        or not isinstance(doc.grants, tuple) or len(doc.grants) > 42):
        return False
    seen = set()
    for item in doc.grants:
        if not isinstance(item,tuple) or len(item)!=2:
            return False
        actor_id, operation = item
        who = actor_slot(actor_id)
        if who is None or who[0] != doc.department or operation not in READ_PERMISSIONS:
            return False
        if item in seen:
            return False
        seen.add(item)
    return True


def _valid_context(ctx, actor, doc):
    return (isinstance(ctx, DecisionContext)
            and type(ctx.policy_revision) is int and ctx.policy_revision == 1
            and type(ctx.document_version) is int and ctx.document_version == doc.version
            and type(ctx.acl_epoch) is int and ctx.acl_epoch == doc.acl_epoch
            and type(ctx.actor_epoch) is int and ctx.actor_epoch == actor.epoch
            and ctx.classification_source == PROVISIONAL_SOURCE
            and ctx.business_approval == PENDING_APPROVAL
            and ctx.scan_attested is False)


def decide(actor, doc, operation, *, context):
    """Policy exercise only. A positive draft match NEVER authorizes access."""
    if not _valid_actor(actor):
        return _result('HOLD_INVALID_ACTOR', 'identity/role cannot be verified')
    if not _valid_doc(doc):
        return _result('HOLD_INVALID_DOCUMENT', 'unknown schema, owner, or ACL')
    if not isinstance(operation,str) or operation not in OPERATIONS:
        return _result('HOLD_UNKNOWN_OPERATION', 'operation not on frozen allowlist')
    if not isinstance(context, DecisionContext):
        return _result('HOLD_CONTEXT', 'decision context missing')
    if not _valid_context(context,actor,doc):
        return _result('HOLD_STALE_OR_FORGED_CONTEXT', 'unapproved context or outdated epochs')
    if not actor.active:
        return _result('HOLD_INACTIVE_ACTOR', 'disabled synthetic identity')
    if actor.department != doc.department:
        return _result('HOLD_CROSS_DEPARTMENT', 'no cross-department authority')
    if doc.classification == 'T141_DRAFT_RESTRICTED':
        return _result('HOLD_RESTRICTED_APPROVAL', 'restricted document is fully held')
    if doc.classification == 'T141_DRAFT_CONFIDENTIAL':
        return _result('HOLD_CONFIDENTIAL_APPROVAL', 'business owner approval absent')
    if operation == 'EDIT_TAGS':
        return _result('HOLD_TAG_WRITE_RISK', 'T136 provenance and tag-writer risk open')
    if operation in NEEDS_REAL_SCAN:
        return _result('HOLD_SCAN_NOT_AUTHENTICATED', 'PENDING_SCAN is not Defender clearance')
    if operation == 'UPLOAD':
        if actor.role == 'VIEWER':
            return _result('HOLD_ROLE', 'viewer cannot register documents')
        return _result('POLICY_MATCH_DRAFT_ONLY', 'registration candidate; no actual upload',policy_match=True)
    if operation in ('DELETE','MANAGE_ACL'):
        if actor.role != 'DEPARTMENT_MANAGER':
            return _result('HOLD_ROLE', 'manager role required')
        return _result('POLICY_MATCH_DRAFT_ONLY', 'manager candidate; no action allowed',policy_match=True)
    if operation in READ_PERMISSIONS:
        if (actor.actor_id == doc.owner or actor.role == 'DEPARTMENT_MANAGER'
            or (actor.actor_id, operation) in doc.grants):
            return _result('POLICY_MATCH_DRAFT_ONLY', 'metadata-only policy candidate; not granted',policy_match=True)
        return _result('HOLD_ACL', 'same department does not imply document access')
    return _result('HOLD_UNSPECIFIED', 'no rule matched')


def remove_grant(doc, actor_id, operation):
    """Pure, offline epoch bump; does not mutate any production ACL or DB."""
    if not _valid_doc(doc) or actor_slot(actor_id) is None or operation not in READ_PERMISSIONS:
        raise ValueError('invalid offline revocation')
    if (actor_id, operation) not in doc.grants:
        raise ValueError('absent permission; no silent success')
    return replace(doc, grants=tuple(g for g in doc.grants if g!=(actor_id,operation)),
                   acl_epoch=doc.acl_epoch+1)


def attempt_effect(actor, doc, operation, executor, *, context, claimed_approval=None):
    """Never call the executor, including when a forged APPROVED flag appears."""
    result=decide(actor,doc,operation,context=context)
    if not callable(executor):
        return _result('HOLD_EXECUTOR','executor not callable')
    if claimed_approval is not None:
        return _result('HOLD_FORGED_APPROVAL','caller claims cannot approve a business rule')
    return result


def audit_t118_schema(columns):
    """Synthetic test metadata: T118 schema has no approved classification."""
    if not isinstance(columns,(tuple,list)) or not all(isinstance(x,str) for x in columns):
        return _result('HOLD_SCHEMA_INPUT','schema inventory invalid')
    if 'classification' not in columns or 'classification_approval' not in columns:
        return _result('HOLD_T118_CLASSIFICATION_NOT_INTEGRATED',
                       'existing T118 storage has no approved classification/approval fields')
    return _result('HOLD_BUSINESS_APPROVAL','schema naming alone is not a policy approval')

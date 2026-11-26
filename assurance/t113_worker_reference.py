"""T113 *synthetic reference* worker model, NOT real Web/API/Worker application code.

Models proposed fail-closed obligations for scan verification, CAS, fencing,
transactional outbox, at-least-once delivery, tombstones and controlled DLQ replay.
These tests must NEVER be described as real product test passes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256


class InvariantViolation(Exception):
    """A proposed authorization/integrity precondition rejected an operation."""


class InjectedCrash(Exception):
    """A deterministic artificial crash used only by offline tests."""


@dataclass
class SyntheticDocument:
    document_id: str
    owner_department: str
    version: str
    blob_etag: str
    blob_sha256: str
    scan_state: str = "PENDING"
    revision: int = 0
    lease_epoch: int = 0
    deleted: bool = False
    committed_message_ids: set[str] = field(default_factory=set)
    outbox: dict[str, str] = field(default_factory=dict)
    delivered: set[str] = field(default_factory=set)
    message_failures: dict[str, int] = field(default_factory=dict)
    dead_letter_ids: set[str] = field(default_factory=set)
    seen_scans: dict[str, tuple] = field(default_factory=dict)

    @property
    def generation(self) -> str:
        # A document revision must not accidentally make an earlier scan valid.
        return sha256(f"{self.version}|{self.blob_etag}|{self.blob_sha256}".encode()).hexdigest()

    @property
    def searchable(self) -> bool:
        return (not self.deleted and self.scan_state == "CLEAN"
                and self.generation in self.delivered)


class SyntheticWorker:
    """Single-process model of expected invariants; no Azure connection."""

    # This marker is a fictional, test-only ID. Real publisher verification
    # must be derived from authenticated Event Grid/Entra evidence.
    MOCK_APPROVED_PUBLISHER = "SYNTHETIC_APPROVED_PUBLISHER"

    def __init__(self, max_deliveries: int = 3):
        if max_deliveries < 1:
            raise ValueError("max_deliveries must be positive")
        self.docs: dict[str, SyntheticDocument] = {}
        self.max_deliveries = max_deliveries

    def create(self, doc_id: str, owner_department: str, version: str, etag: str, digest: str):
        if doc_id in self.docs or not all((doc_id, owner_department, version, etag, digest)):
            raise InvariantViolation("DUPLICATE_OR_INCOMPLETE_DOCUMENT")
        self.docs[doc_id] = SyntheticDocument(doc_id, owner_department, version, etag, digest)
        return self.docs[doc_id]

    def get(self, doc_id: str):
        if doc_id not in self.docs:
            raise InvariantViolation("DOCUMENT_NOT_FOUND")
        return self.docs[doc_id]

    def acquire_epoch(self, doc_id: str):
        d = self.get(doc_id)
        if d.deleted:
            raise InvariantViolation("DELETED")
        d.lease_epoch += 1
        return d.lease_epoch

    def record_scan(self, doc_id: str, *, event_id: str, publisher: str,
                    version: str, etag: str, digest: str, verdict: str):
        d = self.get(doc_id)
        if d.deleted:
            raise InvariantViolation("DELETED")
        if publisher != self.MOCK_APPROVED_PUBLISHER:
            raise InvariantViolation("UNTRUSTED_PUBLISHER")
        if (version, etag, digest) != (d.version, d.blob_etag, d.blob_sha256):
            raise InvariantViolation("SOURCE_GENERATION_MISMATCH")
        if verdict not in ("CLEAN", "MALICIOUS") or not event_id:
            raise InvariantViolation("UNRECOGNIZED_SCAN_RESULT")
        event = (publisher, version, etag, digest, verdict)
        if event_id in d.seen_scans:
            if d.seen_scans[event_id] != event:
                d.scan_state = "BLOCKED_CONFLICT"
                raise InvariantViolation("SCAN_EVENT_ID_REUSED_WITH_DIFFERENT_CONTENT")
            return "DUPLICATE_SCAN_IGNORED"
        d.seen_scans[event_id] = event
        if d.scan_state not in ("PENDING", verdict):
            d.scan_state = "BLOCKED_CONFLICT"
            return "CONFLICT_QUARANTINED"
        d.scan_state = verdict
        return "SCAN_ACCEPTED" if verdict == "CLEAN" else "MALWARE_QUARANTINED"

    def process(self, doc_id: str, *, message_id: str, epoch: int, expected_revision: int,
                fail_at: str | None = None):
        d = self.get(doc_id)
        if d.deleted:
            raise InvariantViolation("DELETED")
        if epoch != d.lease_epoch or epoch <= 0:
            raise InvariantViolation("STALE_WORKER_FENCED")
        if message_id in d.dead_letter_ids:
            raise InvariantViolation("IN_DLQ")
        if d.scan_state != "CLEAN":
            raise InvariantViolation("SCAN_NOT_VERIFIED_CLEAN")
        if not message_id:
            raise InvariantViolation("EMPTY_MESSAGE_ID")
        if message_id in d.committed_message_ids:
            return "DUPLICATE_MESSAGE_NO_SIDE_EFFECT"
        if expected_revision != d.revision:
            raise InvariantViolation("CAS_REVISION_MISMATCH")
        if fail_at not in (None, "before_atomic_commit", "after_commit_before_ack"):
            raise ValueError("invalid synthetic crash point")
        if fail_at == "before_atomic_commit":
            raise InjectedCrash("BEFORE_ATOMIC_COMMIT")
        # Proposed single atomic doc-and-outbox unit: no external side effect.
        d.committed_message_ids.add(message_id)
        d.outbox.setdefault(d.generation, f"PUBLISH:{doc_id}:{d.generation}")
        d.revision += 1
        if fail_at == "after_commit_before_ack":
            raise InjectedCrash("COMMIT_DURABLE_BUT_MESSAGE_NOT_SETTLED")
        return "COMMIT_WITH_OUTBOX"

    def dispatch(self, doc_id: str):
        d = self.get(doc_id)
        if d.deleted or d.scan_state != "CLEAN":
            raise InvariantViolation("NO_DISPATCH_FROM_UNSAFE_DOCUMENT")
        generation = d.generation
        if generation not in d.outbox:
            raise InvariantViolation("NO_COMMITTED_OUTBOX")
        if generation in d.delivered:
            return "IDEMPOTENT_DISPATCH"
        d.delivered.add(generation)
        return "DELIVERED_TO_SYNTHETIC_IDEMPOTENT_SINK"

    def update_document(self, doc_id: str, *, version: str, etag: str, digest: str):
        d = self.get(doc_id)
        if d.deleted:
            raise InvariantViolation("DELETED")
        if (version, etag, digest) == (d.version, d.blob_etag, d.blob_sha256):
            raise InvariantViolation("UNCHANGED_SOURCE")
        d.version, d.blob_etag, d.blob_sha256 = version, etag, digest
        d.scan_state = "PENDING"
        d.seen_scans.clear()
        d.committed_message_ids.clear()
        d.dead_letter_ids.clear()
        d.message_failures.clear()
        d.lease_epoch += 1
        d.revision += 1
        return "NEW_SCAN_REQUIRED"

    def delete(self, doc_id: str):
        d = self.get(doc_id)
        d.deleted = True
        d.lease_epoch += 1
        d.revision += 1
        # In production, search deindexing and cache invalidation need external proof.
        return "TOMBSTONE_SET_REFERENCE_ONLY"

    def fail_delivery(self, doc_id: str, message_id: str):
        d = self.get(doc_id)
        if d.deleted:
            raise InvariantViolation("DELETED")
        if message_id in d.dead_letter_ids:
            return "ALREADY_IN_DLQ"
        count = d.message_failures.get(message_id, 0) + 1
        d.message_failures[message_id] = count
        if count >= self.max_deliveries:
            d.dead_letter_ids.add(message_id)
            return "DEAD_LETTERED"
        return "RETRYABLE_FAILURE"

    def replay_dead_letter(self, doc_id: str, message_id: str, *, approved: bool, epoch: int):
        d = self.get(doc_id)
        if d.deleted or d.scan_state != "CLEAN":
            raise InvariantViolation("UNSAFE_DLQ_REPLAY")
        if not approved:
            raise InvariantViolation("REPLAY_NOT_APPROVED")
        if epoch != d.lease_epoch or epoch <= 0:
            raise InvariantViolation("STALE_WORKER_FENCED")
        if message_id not in d.dead_letter_ids:
            raise InvariantViolation("NOT_IN_DLQ")
        d.dead_letter_ids.remove(message_id)
        d.message_failures[message_id] = 0
        return "REQUEUED_FOR_REVIEWED_REPROCESSING"


def assessment() -> dict:
    return {
        "schema": "T113_WORKER_REFERENCE_V1",
        "synthetic_reference": True,
        "covered_invariants": [
            "scan_trust_and_blob_version_etag_sha", "CAS_revision", "epoch_fencing",
            "transactional_outbox_reference", "at_least_once_redelivery_idempotence",
            "crash_before_commit", "crash_after_commit_before_settlement",
            "no_publish_before_clean", "changed_source_requarantine",
            "malicious_scan_blocks", "conflicting_scan_blocks", "tombstone_no_revival",
            "DLQ_replay_requires_approval"
        ],
        "actual_worker_source": "NOT_PROVIDED",
        "real_sut_execution": "NOT_EXECUTED",
        "external_distributed_atomicity": "NOT_PROVEN",
        "real_servicebus_cosmos_defender": "NOT_TESTED",
        "release_gate": "NO_GO"
    }

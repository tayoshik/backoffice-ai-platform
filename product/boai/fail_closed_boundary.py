"""T139 offline-only deny-by-default business-action boundary.

Evaluates the real T137 synthetic case binder and T138 durable replay ledger
against injected *read-only fake* probes. It NEVER authorizes business effects.
A successful mocked readback is not Defender authenticity or release clearance.
No network, Azure calls, search writes, publication, or model inference here.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from .source_version_gate import CasePin, reconcile_case
from .replay_guard import DurableReplayGuard, InjectedCrash

# These are synthetic readbacks, not endorsements of any real service.
PROBE_STAGES = (
    'source', 'blob_head', 'blob_content', 'cosmos_document', 'cosmos_outbox',
    'scan_event', 'blob_tags', 'monitor_log', 'identity',
)
BUSINESS_ACTIONS = frozenset({
    'release_document', 'copy_to_processed', 'index_for_search',
    'create_summary', 'notify_ready', 'mark_scan_clean',
    'complete_broker_message', 'auto_redrive_dlq', 'offer_download',
})
MAX_PROBE_MESSAGE = 128


def _hold(state: str, reason: str = '', *, evidence_state='NOT_CHECKED',
          ledger_state='NOT_CHECKED', checks=0, requested_action='NONE') -> dict:
    """One response schema; every branch denies protected side effects."""
    return {
        'state': state,
        'reason': reason[:MAX_PROBE_MESSAGE],
        'evidence_state': evidence_state,
        'ledger_state': ledger_state,
        'mock_probe_checks': checks,
        'requested_action': requested_action,
        'publisher_attested': False,
        'defender_verified_clean': False,
        'document_release_authorized': False,
        'document_state': 'PENDING_SCAN',
        'search_index_authorized': False,
        'summarization_authorized': False,
        'business_action_authorized': False,
        'broker_settlement_authorized': False,
        'automatic_dlq_redrive': False,
        'azure_environment_verified': False,
        'evidence_scope': 'SYNTHETIC_SINGLE_HOST_FAIL_CLOSED',
    }


def synthetic_readback(pin: CasePin, _snapshot):
    """ONLY a test-double; a caller can forge all returned fields."""
    return {
        'state': 'CORRELATED_UNATTESTED',
        'document_id': pin.document_id,
        'blob_version_id': pin.blob_version_id,
        'sha256': pin.source_sha256,
        'etag': pin.blob_etag,
    }


@dataclass(frozen=True)
class ProbeContract:
    """Pinned fake checks for before/after tests; not a trust anchor."""
    readers: dict

    def __post_init__(self):
        if (not isinstance(self.readers, dict)
                or set(self.readers) != set(PROBE_STAGES)
                or any(not callable(f) for f in self.readers.values())):
            raise ValueError('all nine offline readback functions must be injected')


def _check_readbacks(contract: ProbeContract, pin: CasePin, snapshot):
    checks = 0
    expected = synthetic_readback(pin, snapshot)
    for name in PROBE_STAGES:
        try:
            value = contract.readers[name](pin, snapshot)
        except Exception:
            # Never surface credentials, URLs, exception objects or stack traces.
            return ('HOLD_PROBE_EXCEPTION', name, checks)
        checks += 1
        if not isinstance(value, dict) or set(value) != set(expected):
            return ('HOLD_PROBE_SCHEMA', name, checks)
        for key in expected:
            if type(value[key]) is not type(expected[key]) or value[key] != expected[key]:
                return ('HOLD_PROBE_DISAGREEMENT', name, checks)
    return ('CORRELATED_UNATTESTED', '', checks)


class OfflineFailClosedBoundary:
    """Mocked cross-layer readback + real local ledger; never a production gate.

    The only state mutation is T138's local SQLite candidate-journal write;
    this class cannot invoke passed business-action executors even if a caller
    supplies a forged ``authorized`` or ``clean`` claim.
    """

    def __init__(self, replay_guard: DurableReplayGuard, probes: ProbeContract):
        if not isinstance(replay_guard, DurableReplayGuard):
            raise ValueError('T138 ledger required')
        if not isinstance(probes, ProbeContract):
            raise ValueError('pinned offline probe contract required')
        self.ledger = replay_guard
        self.probes = probes

    def inspect(self, pin, snapshot, *, now, current_quarantine_hcl, fault=None):
        if not isinstance(pin, CasePin):
            return _hold('HOLD_PIN_MISSING')
        if not isinstance(snapshot, dict):
            return _hold('HOLD_EVIDENCE_MISSING')
        if type(now) not in (int, float) or not math.isfinite(now):
            return _hold('HOLD_CLOCK_INVALID')
        if not isinstance(current_quarantine_hcl, str):
            return _hold('HOLD_DESIGN_MISSING')
        if fault not in (None, 'after_prepare'):
            return _hold('HOLD_UNSUPPORTED_FAULT')

        stage, location, checks = _check_readbacks(self.probes, pin, snapshot)
        if stage != 'CORRELATED_UNATTESTED':
            return _hold(stage, location, checks=checks)

        try:
            evidence = reconcile_case(pin, snapshot, now=now,
                                      current_quarantine_hcl=current_quarantine_hcl)
        except Exception:
            return _hold('HOLD_EVIDENCE_EXCEPTION', checks=checks)
        if not isinstance(evidence, dict) or evidence.get('state') != 'EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD':
            reason = evidence.get('state', 'UNEXPECTED') if isinstance(evidence, dict) else 'UNEXPECTED'
            return _hold('HOLD_EVIDENCE_REJECTED', reason, checks=checks)
        if (evidence.get('publisher_attested') is not False
                or evidence.get('document_release_authorized') is not False
                or evidence.get('defender_verified_clean') is not False
                or evidence.get('document_state') != 'PENDING_SCAN'
                or evidence.get('design_review') != 'HOLD_DESIGN_CONTENT_WRITER'):
            return _hold('HOLD_EVIDENCE_ESCALATION', checks=checks)

        try:
            activated = self.ledger.activate(pin)
        except Exception:
            return _hold('HOLD_LEDGER_UNAVAILABLE',
                         evidence_state=evidence['state'], checks=checks)
        activation_state = activated.get('state') if isinstance(activated, dict) else None
        if activation_state not in ('ACTIVE_VERSION_UNATTESTED', 'ACTIVE_ALREADY_PINNED'):
            return _hold('HOLD_ACTIVE_VERSION',
                         evidence_state=evidence['state'],
                         ledger_state=activation_state or 'UNKNOWN', checks=checks)
        try:
            recorded = self.ledger.observe(pin, snapshot, now=now,
                                            current_quarantine_hcl=current_quarantine_hcl,
                                            fault=fault)
        except InjectedCrash:
            return _hold('HOLD_CRASH_UNCERTAIN', evidence_state=evidence['state'],
                         ledger_state='PREPARED_UNATTESTED', checks=checks)
        except Exception:
            return _hold('HOLD_LEDGER_UNAVAILABLE', evidence_state=evidence['state'],
                         checks=checks)
        ledger_state = recorded.get('state') if isinstance(recorded, dict) else 'UNKNOWN'
        if ledger_state != 'CANDIDATE_RECORDED_UNATTESTED':
            return _hold('HOLD_REPLAY_OR_CONFLICT', evidence_state=evidence['state'],
                         ledger_state=ledger_state, checks=checks)
        if (recorded.get('document_release_authorized') is not False
                or recorded.get('publisher_attested') is not False
                or recorded.get('document_state') != 'PENDING_SCAN'):
            return _hold('HOLD_LEDGER_ESCALATION', evidence_state=evidence['state'],
                         ledger_state=ledger_state, checks=checks)

        # Recheck all synthetic readbacks to detect a change during evaluation.
        # The local T138 journal may already contain a candidate: this is safe
        # because *no* business action or broker settlement is attempted.
        last, at, checked = _check_readbacks(self.probes, pin, snapshot)
        checks += checked
        if last != 'CORRELATED_UNATTESTED':
            return _hold('HOLD_POST_READBACK', at, evidence_state=evidence['state'],
                         ledger_state=ledger_state, checks=checks)
        return _hold('HOLD_AUTHENTICITY_UNAVAILABLE',
                     'consistent synthetic claims do not attest Defender',
                     evidence_state=evidence['state'], ledger_state=ledger_state,
                     checks=checks)

    def attempt_business_action(self, action, executor, pin, snapshot, *, now,
                                current_quarantine_hcl, fault=None, alleged_authority=None):
        """Prove by construction: no executor ever runs in this offline stage.

        The executor is deliberately never referenced after validation. A
        caller-controlled alleged_authority cannot confer release privileges.
        """
        if not isinstance(action, str) or action not in BUSINESS_ACTIONS:
            return _hold('HOLD_UNKNOWN_BUSINESS_ACTION')
        if not callable(executor):
            return _hold('HOLD_EXECUTOR_INVALID', requested_action=action)
        # The allegedly trusted claim is intentionally ignored. No signed
        # publisher or independently governed release authority exists here.
        result = self.inspect(pin, snapshot, now=now,
                              current_quarantine_hcl=current_quarantine_hcl,
                              fault=fault)
        result['requested_action'] = action
        return result

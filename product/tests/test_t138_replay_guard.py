"""T138 deterministic no-network, version-bound scan-result replay tests."""
import copy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from boai.replay_guard import DurableReplayGuard, ReplayBlocked, InjectedCrash
from test_t137_source_version_gate import baseline, NOW
from test_t136_blob_tag_rights_audit import HCL


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'replay.sqlite3'
        self.guard = DurableReplayGuard(self.path)
        self.pin, self.snap = baseline()

    def check(self, state, result):
        self.assertEqual(result['state'], state, result)
        for flag in ('publisher_attested','defender_verified_clean','document_release_authorized',
                     'automatic_settlement','automatic_dlq_redrive','azure_environment_verified'):
            self.assertIs(result[flag], False)
        self.assertEqual(result['document_state'], 'PENDING_SCAN')
        return result

    def activate(self):
        self.check('ACTIVE_VERSION_UNATTESTED',self.guard.activate(self.pin))

    def observe(self, **kw):
        return self.guard.observe(kw.get('pin',self.pin),kw.get('snapshot',self.snap),
                                  now=kw.get('now',NOW),
                                  current_quarantine_hcl=kw.get('hcl',HCL),
                                  fault=kw.get('fault'))

    def test_001_register_version(self):
        self.activate()
    def test_002_active_status_without_candidates(self):
        self.activate();self.check('ACTIVE_NO_EVIDENCE',self.guard.status(self.pin.document_id))
    def test_003_record_candidate_never_attests(self):
        self.activate();self.check('CANDIDATE_RECORDED_UNATTESTED',self.observe())
    def test_004_recorded_status(self):
        self.activate();self.observe();self.check('ACTIVE_WITH_RECORDED_CANDIDATES_UNATTESTED',self.guard.status(self.pin.document_id))
    def test_005_same_candidate_duplicate_no_reprocess(self):
        self.activate();self.observe();self.check('DUPLICATE_ALREADY_RECORDED_NO_REPROCESS',self.observe())
    def test_006_duplicate_survives_restart(self):
        self.activate();self.observe();self.guard=DurableReplayGuard(self.path)
        self.check('DUPLICATE_ALREADY_RECORDED_NO_REPROCESS',self.observe())
    def test_007_case_not_registered(self):
        self.check('HOLD_NO_ACTIVE_VERSION',self.observe())
    def test_008_unregistered_status(self):
        self.check('NOT_REGISTERED',self.guard.status(self.pin.document_id))
    def test_009_active_pin_is_idempotent(self):
        self.activate();self.check('ACTIVE_ALREADY_PINNED',self.guard.activate(self.pin))
    def test_010_same_version_different_case_pin(self):
        self.activate();other=replace(self.pin,source_sha256='f'*64)
        self.check('HOLD_PIN_CONFLICT',self.guard.activate(other))
    def test_011_newer_version_advances_unattested(self):
        self.activate();p2=replace(self.pin,blob_version_id='2026-11-27T00:56:00Z')
        self.check('ACTIVE_VERSION_ADVANCED_UNATTESTED',self.guard.activate(p2))
    def test_012_older_version_cannot_rollback(self):
        self.activate();p2=replace(self.pin,blob_version_id='2026-11-27T00:56:00Z')
        self.guard.activate(p2);self.check('HOLD_OLDER_OR_OUT_OF_ORDER_VERSION',self.guard.activate(self.pin))
    def test_013_old_event_after_upgrade_rejected(self):
        self.activate();self.guard.activate(replace(self.pin,blob_version_id='2026-11-27T00:56:00Z'))
        self.check('HOLD_STALE_OR_FUTURE_VERSION',self.observe())
    def test_014_old_event_even_if_previously_recorded_rejected(self):
        self.activate();self.observe();self.guard.activate(replace(self.pin,blob_version_id='2026-11-27T00:56:00Z'))
        self.check('HOLD_STALE_OR_FUTURE_VERSION',self.observe())
    def test_015_future_event_when_old_active_rejected(self):
        self.activate();new=replace(self.pin,blob_version_id='2026-11-27T00:56:00Z')
        self.check('HOLD_STALE_OR_FUTURE_VERSION',self.observe(pin=new))
    def test_016_corrupt_pin_hash_rejected(self):
        self.activate();changed=replace(self.pin,outbox_cosmos_etag='"change"')
        self.check('HOLD_ACTIVE_PIN_MISMATCH',self.observe(pin=changed))
    def test_017_stale_evidence_rejected(self):
        self.activate();self.check('HOLD_T137_EVIDENCE',self.observe(now=NOW+172800))
    def test_018_mutated_blob_etag_rejected(self):
        self.activate();s=copy.deepcopy(self.snap);s['head_after']['etag']='"0x1234567890123456"'
        self.check('HOLD_T137_EVIDENCE',self.observe(snapshot=s))
    def test_019_tag_mutation_same_etag_rejected(self):
        self.activate();s=copy.deepcopy(self.snap);s['tags_after']['tags']['Malware scanning scan result']='Malicious'
        self.check('HOLD_T137_EVIDENCE',self.observe(snapshot=s))
    def test_020_malware_event_rejected(self):
        self.activate();s=copy.deepcopy(self.snap);d=json.loads(s['event_json']);d['data']['scanResultType']='Malicious'
        s['event_json']=json.dumps(d).encode()
        s['inbox']['event_sha256']=hashlib.sha256(s['event_json']).hexdigest()
        self.check('HOLD_T137_EVIDENCE',self.observe(snapshot=s))
    def test_021_untrusted_hcl_rejected(self):
        self.activate();self.check('HOLD_T137_EVIDENCE',self.observe(hcl=''))
    def test_022_crash_after_prepare_is_durable(self):
        self.activate()
        with self.assertRaises(InjectedCrash): self.observe(fault='after_prepare')
        self.guard=DurableReplayGuard(self.path)
        self.check('HOLD_UNCERTAIN_PREPARE_NO_RETRY',self.observe())
    def test_023_crash_does_not_auto_record(self):
        self.activate()
        with self.assertRaises(InjectedCrash): self.observe(fault='after_prepare')
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT state FROM candidates').fetchone()[0],'PREPARED_UNATTESTED')
    def test_024_crash_blocks_future_version_activation(self):
        self.activate()
        with self.assertRaises(InjectedCrash): self.observe(fault='after_prepare')
        p2=replace(self.pin,blob_version_id='2026-11-27T00:56:00Z')
        self.check('HOLD_UNRESOLVED_PREPARE',self.guard.activate(p2))
    def test_025_crash_status_is_explicit_hold(self):
        self.activate()
        with self.assertRaises(InjectedCrash): self.observe(fault='after_prepare')
        self.check('HOLD_UNCERTAIN_PREPARE_NO_RETRY',self.guard.status(self.pin.document_id))
    def test_026_resume_never_completes_prepare(self):
        self.activate()
        with self.assertRaises(InjectedCrash): self.observe(fault='after_prepare')
        self.check('HOLD_UNCERTAIN_PREPARE_NO_RETRY',self.observe())
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT state FROM candidates').fetchone()[0],'PREPARED_UNATTESTED')
    def test_027_tamper_candidate_state_detected(self):
        self.activate();self.observe()
        with sqlite3.connect(self.path) as conn:
            conn.execute("UPDATE candidates SET state='CLEARED'")
        with self.assertRaises(ReplayBlocked):self.guard.status(self.pin.document_id)
    def test_028_unsupported_fault_rejected(self):
        self.activate();self.check('HOLD_UNSUPPORTED_FAULT',self.observe(fault='after_commit'))
    def test_029_nan_clock_rejected(self):
        self.activate();self.check('HOLD_CLOCK',self.observe(now=float('nan')))
    def test_030_boolean_clock_rejected(self):
        self.activate();self.check('HOLD_CLOCK',self.observe(now=True))
    def test_031_immutable_pin_invalid(self):
        self.check('HOLD_PIN_INVALID',self.guard.activate('not a pin'))
    def test_032_invalid_observation_pin(self):
        self.activate();self.check('HOLD_PIN_INVALID',self.observe(pin='wrong'))
    def test_033_relative_path_refused(self):
        with self.assertRaises(ReplayBlocked):DurableReplayGuard('relative.sqlite3')
    def test_034_path_not_sqlite_refused(self):
        with self.assertRaises(ReplayBlocked):DurableReplayGuard(Path(self.temp.name)/'other.db')
    def test_035_symlink_journal_refused(self):
        target=Path(self.temp.name)/'target';target.touch(mode=0o600)
        alias=Path(self.temp.name)/'link.sqlite3';alias.symlink_to(target)
        with self.assertRaises(ReplayBlocked):DurableReplayGuard(alias)
    def test_036_hardlink_journal_refused(self):
        target=Path(self.temp.name)/'target';target.touch(mode=0o600)
        alias=Path(self.temp.name)/'link.sqlite3';alias.hardlink_to(target)
        with self.assertRaises(ReplayBlocked):DurableReplayGuard(alias)
    def test_037_permissive_file_mode_refused(self):
        self.path.chmod(0o644)
        with self.assertRaises(ReplayBlocked):DurableReplayGuard(self.path)
    def test_038_active_row_corruption_detected(self):
        self.activate()
        with sqlite3.connect(self.path) as conn:conn.execute("UPDATE active SET pin_hash='short'")
        with self.assertRaises(ReplayBlocked):self.observe()
    def test_039_empty_doc_id_status_rejected(self):
        self.check('HOLD_DOCUMENT_ID',self.guard.status(''))
    def test_040_same_document_newer_pin_does_not_write_azure(self):
        self.activate();self.guard.activate(replace(self.pin,blob_version_id='2026-11-27T00:56:00Z'))
        self.check('ACTIVE_NO_EVIDENCE',self.guard.status(self.pin.document_id))

    def _second_document(self, *, event_id=None, message_id=None):
        pin=self.pin
        pin2=replace(pin,document_id='doc002',dispatch_case_id='dispatch002',
                     event_id=event_id or pin.event_id,message_id=message_id or pin.message_id)
        s=copy.deepcopy(self.snap)
        s['document']['id']='doc002';s['outbox']['documentId']='doc002'
        s['inbox']['case_id']='dispatch002';s['inbox']['message_id']=pin2.message_id
        event=json.loads(s['event_json']);event['id']=pin2.event_id
        s['event_json']=json.dumps(event,sort_keys=True).encode()
        s['inbox']['event_id']=pin2.event_id
        s['inbox']['event_sha256']=hashlib.sha256(s['event_json']).hexdigest()
        return pin2,s

    def test_041_cross_document_reused_event_id_rejected(self):
        self.activate();self.observe()
        other, evidence=self._second_document(message_id='message002')
        self.guard.activate(other)
        self.check('HOLD_REPLAY_ID_OR_PAYLOAD_CONFLICT',self.observe(pin=other,snapshot=evidence))
    def test_042_cross_document_reused_message_id_rejected(self):
        self.activate();self.observe()
        other,evidence=self._second_document(event_id='ffffffff-ffff-4fff-8fff-ffffffffffff')
        self.guard.activate(other)
        self.check('HOLD_REPLAY_ID_OR_PAYLOAD_CONFLICT',self.observe(pin=other,snapshot=evidence))
    def test_043_cross_document_new_ids_allowed_as_candidate_only(self):
        self.activate();self.observe()
        other,evidence=self._second_document(event_id='ffffffff-ffff-4fff-8fff-ffffffffffff',message_id='message002')
        self.guard.activate(other)
        self.check('CANDIDATE_RECORDED_UNATTESTED',self.observe(pin=other,snapshot=evidence))
    def test_044_db_persists_two_distinct_documents(self):
        self.activate();self.observe()
        other,evidence=self._second_document(event_id='ffffffff-ffff-4fff-8fff-ffffffffffff',message_id='message002')
        self.guard.activate(other);self.observe(pin=other,snapshot=evidence)
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM candidates').fetchone()[0],2)
    def test_045_duplicate_does_not_add_journal_rows(self):
        self.activate();self.observe();self.observe()
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM candidates').fetchone()[0],1)
    def test_046_old_version_journal_preserved_after_advance(self):
        self.activate();self.observe()
        self.guard.activate(replace(self.pin,blob_version_id='2026-11-27T00:56:00Z'))
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM candidates').fetchone()[0],1)
    def test_047_copy_previous_payload_is_not_publisher_attestation(self):
        self.activate();r=self.check('CANDIDATE_RECORDED_UNATTESTED',self.observe())
        self.assertEqual(r['evidence_scope'],'OFFLINE_UNTRUSTED_SINGLE_HOST')
    def test_048_no_automatic_servicebus_complete(self):
        self.activate();self.check('CANDIDATE_RECORDED_UNATTESTED',self.observe())
    def test_050_event_id_casefold_collision_rejected(self):
        self.activate();self.observe()
        other,evidence=self._second_document(event_id=self.pin.event_id.upper(),message_id='message002')
        self.guard.activate(other)
        self.check('HOLD_REPLAY_ID_OR_PAYLOAD_CONFLICT',self.observe(pin=other,snapshot=evidence))

    def test_049_only_one_recorded_candidate_per_version(self):
        self.activate();self.observe()
        with sqlite3.connect(self.path) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute('INSERT INTO candidates VALUES (?,?,?,?,?,?,?,1)',
                    ('other-event','other-message',self.pin.document_id,self.pin.blob_version_id,
                     'f'*64,'e'*64,'PREPARED_UNATTESTED'))


if __name__ == '__main__':
    unittest.main()

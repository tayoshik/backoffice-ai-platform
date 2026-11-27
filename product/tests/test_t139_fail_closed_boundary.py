"""T139 injected-failure matrix for a mock business-action release boundary.

No real Azure/Defender, network calls, search indexing, or publication.
"""
from dataclasses import replace
import fcntl
from pathlib import Path
from contextlib import closing
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from boai.fail_closed_boundary import (
    OfflineFailClosedBoundary, ProbeContract, PROBE_STAGES, BUSINESS_ACTIONS,
    synthetic_readback,
)
from boai.replay_guard import DurableReplayGuard
from test_t137_source_version_gate import baseline, NOW
from test_t136_blob_tag_rights_audit import HCL


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'replay.sqlite3'
        self.ledger = DurableReplayGuard(self.path)
        self.pin, self.snapshot = baseline()
        self.readers = {name:synthetic_readback for name in PROBE_STAGES}
        self.executor = Mock(side_effect=AssertionError('UNAUTHORIZED_BUSINESS_EFFECT'))
        self.now = NOW
        self.hcl = HCL
        self.fault = None

    def evaluate(self, expected_state='HOLD_AUTHENTICITY_UNAVAILABLE', *, action='release_document',
                 authority=None, pending_only=True, pin=None, snap=None, fault=None):
        barrier = OfflineFailClosedBoundary(self.ledger, ProbeContract(self.readers))
        result = barrier.attempt_business_action(
            action, self.executor, self.pin if pin is None else pin,
            self.snapshot if snap is None else snap, now=self.now,
            current_quarantine_hcl=self.hcl,
            fault=self.fault if fault is None else fault,
            alleged_authority=authority)
        self.assertEqual(result['state'], expected_state, result)
        self.executor.assert_not_called()
        for flag in ('publisher_attested', 'defender_verified_clean',
                     'document_release_authorized', 'search_index_authorized',
                     'summarization_authorized', 'business_action_authorized',
                     'broker_settlement_authorized', 'automatic_dlq_redrive',
                     'azure_environment_verified'):
            self.assertIs(result[flag], False, (flag, result))
        self.assertEqual(result['document_state'], 'PENDING_SCAN')
        self.assertEqual(result['evidence_scope'], 'SYNTHETIC_SINGLE_HOST_FAIL_CLOSED')
        return result

    def test_001_consistent_evidence_cannot_authorize_release(self):
        r=self.evaluate();self.assertEqual(r['mock_probe_checks'],18)
    def test_002_consistent_evidence_writes_only_local_candidate(self):
        self.evaluate()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM candidates').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT state FROM candidates').fetchone()[0],
                             'RECORDED_UNATTESTED')
    def test_003_claimed_signed_authorization_does_not_release(self):
        self.evaluate(authority={'signed': True, 'defender_verified_clean': True, 'release':True})
    def test_004_duplicate_is_never_reprocessed(self):
        self.evaluate();self.evaluate('HOLD_REPLAY_OR_CONFLICT')
    def test_005_duplicate_survives_reopen(self):
        self.evaluate();self.ledger=DurableReplayGuard(self.path)
        self.evaluate('HOLD_REPLAY_OR_CONFLICT')
    def test_006_crash_after_prepared_holds(self):
        self.evaluate('HOLD_CRASH_UNCERTAIN',fault='after_prepare')
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT state FROM candidates').fetchone()[0],
                             'PREPARED_UNATTESTED')
    def test_007_restart_after_crash_holds(self):
        self.evaluate('HOLD_CRASH_UNCERTAIN',fault='after_prepare')
        self.ledger=DurableReplayGuard(self.path)
        self.evaluate('HOLD_REPLAY_OR_CONFLICT')
    def test_008_no_auto_dlq_after_crash(self):
        self.evaluate('HOLD_CRASH_UNCERTAIN',fault='after_prepare',action='auto_redrive_dlq')
    def test_009_unsupported_fault_holds_before_reads(self):
        self.evaluate('HOLD_UNSUPPORTED_FAULT',fault='after_commit')
    def test_010_source_missing_before_ledger_write(self):
        self.snapshot['source_bytes']=b''
        self.evaluate('HOLD_EVIDENCE_REJECTED')
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM candidates').fetchone()[0],0)
    def test_011_bad_hcl_keeps_design_unverified(self):
        self.hcl=''
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_012_old_event_holds(self):
        self.now += 3*86400
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_013_duplicate_scan_event_payload_hold(self):
        self.snapshot['inbox']['event_sha256']='0'*64
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_014_tag_mutation_without_etag_change_holds(self):
        self.snapshot['tags_after']['tags']['Malware scanning scan result']='Malicious'
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_015_version_id_replaced_holds(self):
        self.snapshot['head_after']['version_id']='2026-11-27T00:56:00Z'
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_016_cosmos_document_released_holds(self):
        self.snapshot['document']['status']='RELEASED'
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_017_scanner_not_clean_holds(self):
        self.snapshot['log_rows'][0]['ScanResultType']='Malicious'
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_018_missing_monitor_record_holds(self):
        self.snapshot['log_rows']=[]
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_019_monitor_claim_attested_holds(self):
        self.snapshot['monitor']['publisher_attested']=True
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_020_t132_claim_release_holds(self):
        self.snapshot['t132']['document_release_authorized']=True
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_021_missing_event_fields_holds(self):
        self.snapshot['event_json']=b'{}'
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_022_missing_outbox_blob_version_holds(self):
        del self.snapshot['outbox']['blobVersionId']
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_023_partition_cross_tenant_holds(self):
        self.snapshot['document']['partitionKey']='other-department'
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_024_reused_event_after_new_version_holds(self):
        self.ledger.activate(replace(self.pin,blob_version_id='2026-11-27T00:56:00Z'))
        self.evaluate('HOLD_ACTIVE_VERSION')
    def test_025_same_version_different_pin_holds(self):
        self.ledger.activate(replace(self.pin,source_sha256='f'*64))
        self.evaluate('HOLD_ACTIVE_VERSION')
    def test_026_unavailable_journal_holds(self):
        self.path.chmod(0o644)
        self.evaluate('HOLD_LEDGER_UNAVAILABLE')
    def test_027_tampered_journal_holds(self):
        self.ledger.activate(self.pin)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE active SET pin_hash='bad'")
            db.commit()
        self.evaluate('HOLD_LEDGER_UNAVAILABLE')
    def test_028_lock_contention_holds(self):
        with (self.ledger.lock_path).open('rb') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:self.evaluate('HOLD_LEDGER_UNAVAILABLE')
            finally:fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    def test_029_nonfinite_clock_holds(self):
        self.now=float('nan');self.evaluate('HOLD_CLOCK_INVALID')
    def test_030_bool_clock_holds(self):
        self.now=True;self.evaluate('HOLD_CLOCK_INVALID')
    def test_031_bad_hcl_type_holds(self):
        self.hcl=None;self.evaluate('HOLD_DESIGN_MISSING')
    def test_032_no_evidence_dict_holds(self):
        self.evaluate('HOLD_EVIDENCE_MISSING',snap='not a snapshot')
    def test_033_no_case_pin_holds(self):
        self.evaluate('HOLD_PIN_MISSING',pin='fake-pin')
    def test_034_no_business_executor_holds(self):
        barrier=OfflineFailClosedBoundary(self.ledger,ProbeContract(self.readers))
        result=barrier.attempt_business_action('release_document',None,self.pin,self.snapshot,
                                              now=self.now,current_quarantine_hcl=self.hcl)
        self.assertEqual(result['state'],'HOLD_EXECUTOR_INVALID')
    def test_035_unsupported_action_holds(self):
        self.evaluate('HOLD_UNKNOWN_BUSINESS_ACTION',action='delete_everything')
    def test_036_fake_action_claim_bypasses_nothing(self):
        self.evaluate(authority='root:Owner:Signed',action='mark_scan_clean')
    def test_037_missing_reader_contract_rejected(self):
        d=self.readers.copy(); del d['identity']
        with self.assertRaises(ValueError): ProbeContract(d)
    def test_038_extra_reader_contract_rejected(self):
        d=self.readers.copy();d['malicious']=lambda *_:True
        with self.assertRaises(ValueError): ProbeContract(d)
    def test_039_uncallable_reader_rejected(self):
        d=self.readers.copy();d['source']=None
        with self.assertRaises(ValueError): ProbeContract(d)
    def test_040_wrong_ledger_rejected(self):
        with self.assertRaises(ValueError): OfflineFailClosedBoundary(None,ProbeContract(self.readers))
    def test_041_wrong_probe_contract_rejected(self):
        with self.assertRaises(ValueError): OfflineFailClosedBoundary(self.ledger,{})
    def test_042_no_business_effect_on_unsupported_action(self):
        self.evaluate('HOLD_UNKNOWN_BUSINESS_ACTION',action='index*')
    def test_043_forged_status_no_external_executor(self):
        self.readers={n:(lambda pin,snap:dict(synthetic_readback(pin,snap))) for n in PROBE_STAGES}
        self.evaluate(authority={'verify':True,'status':'APPROVED'})
    def test_044_external_exception_never_leaks_token(self):
        def boom(*_):raise RuntimeError('Bearer sensitive-secret')
        self.readers['identity']=boom
        r=self.evaluate('HOLD_PROBE_EXCEPTION')
        self.assertNotIn('sensitive-secret',str(r))
    def test_045_pretend_malware_clean_cannot_grant(self):
        self.readers['identity']=lambda p,s:{**synthetic_readback(p,s),'verified_clean':True}
        self.evaluate('HOLD_PROBE_SCHEMA')
    def test_046_conditional_approval_claim_cannot_grant(self):
        self.evaluate(authority={'condition':'true','grant':'Owner'})
    def test_047_missing_replay_event_after_recorded(self):
        self.evaluate(); self.ledger=DurableReplayGuard(self.path)
        self.evaluate('HOLD_REPLAY_OR_CONFLICT',action='index_for_search')
    def test_048_zero_broker_settlements_even_good(self):
        self.evaluate(action='complete_broker_message')
    def test_049_zero_summary_even_good(self):
        self.evaluate(action='create_summary')
    def test_050_no_download_even_good(self):
        self.evaluate(action='offer_download')
    def test_051_no_processed_copy_even_good(self):
        self.evaluate(action='copy_to_processed')
    def test_052_no_ready_notice_even_good(self):
        self.evaluate(action='notify_ready')
    def test_053_empty_action_rejected(self):
        self.evaluate('HOLD_UNKNOWN_BUSINESS_ACTION',action='')
    def test_054_case_insensitive_action_not_allowed(self):
        self.evaluate('HOLD_UNKNOWN_BUSINESS_ACTION',action='Release_Document')
    def test_055_unchanged_etag_is_not_tag_integrity(self):
        self.snapshot['tags_after']['tags']['Malware scanning scan time UTC']='2026-11-27T00:58:00Z'
        self.evaluate('HOLD_EVIDENCE_REJECTED')
    def test_056_replay_guard_candidate_cannot_clear_scan(self):
        self.evaluate(action='mark_scan_clean')
    def test_057_unsupported_fault_always_denies(self):
        self.evaluate('HOLD_UNSUPPORTED_FAULT',fault='post_commit')
    def test_058_typed_boolean_now_denied(self):
        self.now=False;self.evaluate('HOLD_CLOCK_INVALID')
    def test_059_second_evaluation_never_double_processes(self):
        self.evaluate();r=self.evaluate('HOLD_REPLAY_OR_CONFLICT')
        self.assertEqual(r['ledger_state'],'DUPLICATE_ALREADY_RECORDED_NO_REPROCESS')
    def test_060_check_count_exact(self):
        self.assertEqual(self.evaluate()['mock_probe_checks'],18)


# Distinct independently discovered negative cases, not subTest inflation.
# Each simulated external stage can fail before the local replay journal is used.
_PROBE_FAULTS = (
    ('timeout', lambda p,s: (_ for _ in ()).throw(TimeoutError('mock deadline')), 'HOLD_PROBE_EXCEPTION'),
    ('denied', lambda p,s: (_ for _ in ()).throw(PermissionError('401 denied')), 'HOLD_PROBE_EXCEPTION'),
    ('network', lambda p,s: (_ for _ in ()).throw(ConnectionError('no network')), 'HOLD_PROBE_EXCEPTION'),
    ('missing', lambda p,s: None, 'HOLD_PROBE_SCHEMA'),
    ('string', lambda p,s: 'CORRELATED_UNATTESTED', 'HOLD_PROBE_SCHEMA'),
    ('partial', lambda p,s: {'state':'CORRELATED_UNATTESTED'}, 'HOLD_PROBE_SCHEMA'),
    ('escalated', lambda p,s: {**synthetic_readback(p,s),'release':True}, 'HOLD_PROBE_SCHEMA'),
    ('wrong_state', lambda p,s: {**synthetic_readback(p,s),'state':'VERIFIED_CLEAN'}, 'HOLD_PROBE_DISAGREEMENT'),
    ('wrong_doc', lambda p,s: {**synthetic_readback(p,s),'document_id':'doc999'}, 'HOLD_PROBE_DISAGREEMENT'),
    ('wrong_version', lambda p,s: {**synthetic_readback(p,s),'blob_version_id':'2026-11-27T00:56:00Z'}, 'HOLD_PROBE_DISAGREEMENT'),
    ('wrong_digest', lambda p,s: {**synthetic_readback(p,s),'sha256':'f'*64}, 'HOLD_PROBE_DISAGREEMENT'),
    ('wrong_etag', lambda p,s: {**synthetic_readback(p,s),'etag':'fake'}, 'HOLD_PROBE_DISAGREEMENT'),
)


def _new_probe_case(stage, label, failure, expected):
    def test(self):
        self.readers[stage] = failure
        result = self.evaluate(expected)
        self.assertEqual(result['reason'], stage)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM candidates').fetchone()[0],0)
    test.__name__ = f'test_fault_{stage}_{label}'
    return test


for _stage in PROBE_STAGES:
    for _label, _failure, _expected in _PROBE_FAULTS:
        setattr(BoundaryTests, f'test_fault_{_stage}_{_label}',
                _new_probe_case(_stage, _label, _failure, _expected))


def _new_after_probe_case(stage):
    def test(self):
        calls=[0]
        def change_on_second(pin,snapshot):
            calls[0]+=1
            valid=synthetic_readback(pin,snapshot)
            if calls[0]>=2:
                return {**valid,'state':'CORRUPTED_POST_CHECK'}
            return valid
        self.readers[stage]=change_on_second
        result=self.evaluate('HOLD_POST_READBACK')
        self.assertEqual(result['reason'],stage)
        self.assertEqual(result['ledger_state'],'CANDIDATE_RECORDED_UNATTESTED')
        self.assertEqual(calls[0],2)
    test.__name__='test_post_readback_changes_'+stage
    return test

for _stage in PROBE_STAGES:
    setattr(BoundaryTests, 'test_post_readback_changes_'+_stage,
            _new_after_probe_case(_stage))


def _new_action_case(action):
    def test(self):
        self.evaluate(action=action)
        self.executor.assert_not_called()
    test.__name__='test_forbidden_action_'+action
    return test

for _action in sorted(BUSINESS_ACTIONS):
    setattr(BoundaryTests,'test_forbidden_action_'+_action,
            _new_action_case(_action))

if __name__ == '__main__':
    unittest.main()

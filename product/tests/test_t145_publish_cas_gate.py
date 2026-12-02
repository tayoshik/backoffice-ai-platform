"""T145 deny-only publication/search/summary CAS and adversarial offline tests.

All fixture evidence is synthetic; all protected executors MUST remain uncalled.
The optional T118 full-repo tests are marked as explicit skips in portable ZIP.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock
import hashlib
import os
import sqlite3
import tempfile
import unittest

from boai.publish_cas_gate import OfflinePublishCASGate, InjectedCrash, ACTIONS
from test_t137_source_version_gate import baseline, NOW

H = hashlib.sha256(b'externally pinned synthetic T140 receipt').hexdigest()
SAMPLE = {
    'state': 'HOLD_T118_GATE_NOT_WIRED',
    'publisher_attested': False,
    'authorization_granted': False,
    'document_release_authorized': False,
    'release': 'NO_GO',
    't118_web_api_worker_intercepted': False,
}


class PublishCasTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.path=Path(t.name)/'gate.sqlite3'
        self.gate=OfflinePublishCASGate(self.path)
        self.pin,_=baseline()
        self.executor=Mock(side_effect=AssertionError('UNSAFE EXECUTOR CALLED'))
        self.assertEqual(self.gate.register(self.pin,receipt_head=H,policy_epoch=1,acl_epoch=1)['state'],
                         'HOLD_REGISTERED_UNATTESTED')

    def call(self, *, action='PUBLISH', request_id='req1', expected_revision=1,
             pin=None, receipt_head=H, policy_epoch=1, acl_epoch=1, observation=SAMPLE,
             fault=None, gate=None):
        r=(gate or self.gate).attempt(action,self.pin if pin is None else pin,request_id,
            expected_revision=expected_revision,receipt_head=receipt_head,
            policy_epoch=policy_epoch,acl_epoch=acl_epoch,observation=observation,
            executor=self.executor,fault=fault)
        self.assertIs(r['document_release_authorized'],False)
        self.assertIs(r['search_index_authorized'],False)
        self.assertIs(r['summarization_authorized'],False)
        self.assertIs(r['authorization_granted'],False)
        self.assertIs(r['publisher_attested'],False)
        self.assertIs(r['defender_verified_clean'],False)
        self.assertEqual(r['release'],'NO_GO')
        self.assertEqual(r['document_state'],'PENDING_SCAN')
        self.executor.assert_not_called()
        return r

    def test_001_default_hold(self):
        self.assertEqual(self.call()['state'],'HOLD_T143_UNATTESTED_UNWIRED')
    def test_002_no_evidence(self):
        self.assertEqual(self.call(observation=None)['state'],'HOLD_NO_EVIDENCE')
    def test_003_duplicate_exact_idempotent(self):
        self.call();r=self.call();self.assertEqual(r['state'],'HOLD_DUPLICATE_NO_EFFECT')
        self.assertEqual(r['held_attempts'],1)
    def test_004_conflicting_reuse(self):
        self.call();self.assertEqual(self.call(action='SEARCH_INDEX')['state'],'HOLD_REQUEST_REUSE_CONFLICT')
    def test_005_stale_expected_revision(self):
        self.call();r=self.call(request_id='req2',expected_revision=1)
        self.assertEqual(r['state'],'HOLD_CAS_CONFLICT')
        self.assertEqual(self.gate.inspect(self.pin)['held_attempts'],1)
    def test_006_fresh_revision_also_hold(self):
        self.call();self.assertEqual(self.call(request_id='req2',expected_revision=2)['state'],
                                     'HOLD_T143_UNATTESTED_UNWIRED')
    def test_007_reopen_is_durable(self):
        self.call();other=OfflinePublishCASGate(self.path)
        self.assertEqual(self.call(gate=other)['state'],'HOLD_DUPLICATE_NO_EFFECT')
    def test_008_after_commit_fault_must_not_duplicate(self):
        with self.assertRaises(InjectedCrash):self.call(fault='after_commit')
        self.assertEqual(self.call()['state'],'HOLD_DUPLICATE_NO_EFFECT')
        self.assertEqual(self.gate.inspect(self.pin)['held_attempts'],1)
    def test_009_before_commit_fault_rolls_back(self):
        with self.assertRaises(InjectedCrash):self.call(fault='before_commit')
        self.assertEqual(self.gate.inspect(self.pin)['held_attempts'],0)
        self.assertEqual(self.call()['state'],'HOLD_T143_UNATTESTED_UNWIRED')
    def test_010_concurrent_writers_one_cas(self):
        other=OfflinePublishCASGate(self.path)
        def run(req,gate):return self.call(request_id=req,gate=gate)['state']
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(run,'requestA',self.gate)
            b=pool.submit(run,'requestB',other)
            got={a.result(),b.result()}
        self.assertEqual(got,{'HOLD_T143_UNATTESTED_UNWIRED','HOLD_CAS_CONFLICT'})
        self.assertEqual(self.gate.inspect(self.pin)['held_attempts'],1)
    def test_011_case_pin_changed(self):
        p=replace(self.pin,source_sha256='1'*64)
        self.assertEqual(self.call(pin=p)['state'],'HOLD_SOURCE_VERSION_CHANGED')
    def test_012_blob_version_changed_same_bytes(self):
        p=replace(self.pin,blob_version_id='2026-11-27T00:57:00Z')
        self.assertEqual(self.call(pin=p)['state'],'HOLD_SOURCE_VERSION_CHANGED')
    def test_013_etag_changed(self):
        p=replace(self.pin,blob_etag='0x1234567890abcdef')
        self.assertEqual(self.call(pin=p)['state'],'HOLD_SOURCE_VERSION_CHANGED')
    def test_014_event_id_changed(self):
        p=replace(self.pin,event_id='ffffffff-ffff-4fff-8fff-ffffffffffff')
        self.assertEqual(self.call(pin=p)['state'],'HOLD_SOURCE_VERSION_CHANGED')
    def test_015_tag_fingerprint_changed(self):
        p=replace(self.pin,tag_fingerprint='f'*64)
        self.assertEqual(self.call(pin=p)['state'],'HOLD_SOURCE_VERSION_CHANGED')
    def test_016_wrong_receipt_head(self):
        self.assertEqual(self.call(receipt_head='f'*64)['state'],'HOLD_POLICY_OR_RECEIPT_CHANGED')
    def test_017_policy_rotated_without_registry(self):
        self.assertEqual(self.call(policy_epoch=2)['state'],'HOLD_POLICY_OR_RECEIPT_CHANGED')
    def test_018_acl_epoch_rotated_without_registry(self):
        self.assertEqual(self.call(acl_epoch=2)['state'],'HOLD_POLICY_OR_RECEIPT_CHANGED')
    def test_019_rotate_acl_bumps_cas(self):
        r=self.gate.rotate_acl(self.pin,expected_revision=1,next_acl_epoch=2)
        self.assertEqual(r['state'],'HOLD_ACL_ROTATED')
        self.assertEqual(self.call()['state'],'HOLD_POLICY_OR_RECEIPT_CHANGED')
        self.assertEqual(self.call(acl_epoch=2,expected_revision=1)['state'],'HOLD_CAS_CONFLICT')
        self.assertEqual(self.call(acl_epoch=2,expected_revision=2)['state'],
                         'HOLD_T143_UNATTESTED_UNWIRED')
    def test_020_no_epoch_rollback(self):
        self.assertEqual(self.gate.rotate_acl(self.pin,expected_revision=1,next_acl_epoch=1)['state'],
                         'HOLD_ACL_EPOCH_NON_MONOTONIC')
    def test_021_unregistered_case(self):
        p=replace(self.pin,dispatch_case_id='other001')
        self.assertEqual(self.call(pin=p)['state'],'HOLD_CASE_NOT_REGISTERED')
    def test_022_registration_idempotent(self):
        self.assertEqual(self.gate.register(self.pin,receipt_head=H,policy_epoch=1,acl_epoch=1)['state'],
                         'HOLD_ALREADY_PINNED')
    def test_023_registration_conflict_receipt(self):
        self.assertEqual(self.gate.register(self.pin,receipt_head='f'*64,policy_epoch=1,acl_epoch=1)['state'],
                         'HOLD_CASE_PIN_CONFLICT')
    def test_024_registration_conflict_policy(self):
        self.assertEqual(self.gate.register(self.pin,receipt_head=H,policy_epoch=2,acl_epoch=1)['state'],
                         'HOLD_CASE_PIN_CONFLICT')
    def test_025_registration_conflict_case(self):
        p=replace(self.pin,blob_etag='0x1234567890abcdef')
        self.assertEqual(self.gate.register(p,receipt_head=H,policy_epoch=1,acl_epoch=1)['state'],
                         'HOLD_CASE_PIN_CONFLICT')
    def test_026_invalid_anchor(self):
        self.assertEqual(self.call(receipt_head='bad')['state'],'HOLD_ANCHOR_INVALID')
    def test_027_invalid_request(self):
        self.assertEqual(self.call(request_id='../etc/passwd')['state'],'HOLD_REQUEST_INVALID')
    def test_028_invalid_context_bool(self):
        self.assertEqual(self.call(expected_revision=True)['state'],'HOLD_CONTEXT_INVALID')
    def test_029_missing_executor_still_denied(self):
        r=self.gate.attempt('PUBLISH',self.pin,'request0',expected_revision=1,
                            receipt_head=H,policy_epoch=1,acl_epoch=1,executor=None)
        self.assertEqual(r['authorization_granted'],False)
    def test_030_forged_approval_is_held(self):
        obs={**SAMPLE,'document_release_authorized':True}
        self.assertEqual(self.call(observation=obs)['state'],'HOLD_FORGED_OR_UNTRUSTED_OBSERVATION')
    def test_031_forged_publisher_is_held(self):
        obs={**SAMPLE,'publisher_attested':True}
        self.assertEqual(self.call(observation=obs)['state'],'HOLD_FORGED_OR_UNTRUSTED_OBSERVATION')
    def test_032_forged_policy_is_held(self):
        obs={**SAMPLE,'authorization_granted':True}
        self.assertEqual(self.call(observation=obs)['state'],'HOLD_FORGED_OR_UNTRUSTED_OBSERVATION')
    def test_033_forged_release_go_is_held(self):
        obs={**SAMPLE,'release':'GO'}
        self.assertEqual(self.call(observation=obs)['state'],'HOLD_FORGED_OR_UNTRUSTED_OBSERVATION')
    def test_034_unknown_action(self):
        self.assertEqual(self.call(action='DEPLOY_AZURE')['state'],'HOLD_ACTION_UNKNOWN')
    def test_035_unknown_fault(self):
        self.assertEqual(self.call(fault='power_on')['state'],'HOLD_FAULT_UNKNOWN')
    def test_036_inspect_no_publication(self):
        self.assertEqual(self.gate.inspect(self.pin)['state'],'HOLD_INSPECT_BLOCKED')
    def test_037_no_raw_document_in_sqlite(self):
        self.call()
        data=self.path.read_bytes()
        self.assertNotIn(b'T137 deterministic origin bytes',data)
        self.assertNotIn(b'No threats found',data)
    def test_038_db_permission_0600(self):
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
    def test_039_world_readable_db_is_denied(self):
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):self.gate.inspect(self.pin)
    def test_040_symlink_db_path_is_denied(self):
        link=self.path.with_name('link.sqlite3');link.symlink_to(self.path)
        with self.assertRaises(ValueError):OfflinePublishCASGate(link)
    def test_041_hardlink_db_path_is_denied(self):
        hard=self.path.with_name('hard.sqlite3');os.link(self.path,hard)
        with self.assertRaises(ValueError):self.gate.inspect(self.pin)
    def test_042_nonabsolute_db_path_is_denied(self):
        with self.assertRaises(ValueError):OfflinePublishCASGate(Path('relative.db'))
    def test_043_no_epoch_increase_if_stale_cas(self):
        self.call()
        self.assertEqual(self.gate.rotate_acl(self.pin,expected_revision=1,next_acl_epoch=2)['state'],'HOLD_CAS_CONFLICT')
    def test_044_evidence_schema_wrong(self):
        self.assertEqual(self.call(observation=object())['state'],'HOLD_FORGED_OR_UNTRUSTED_OBSERVATION')
    def test_045_duplicate_after_acl_rotated(self):
        self.call();self.gate.rotate_acl(self.pin,expected_revision=2,next_acl_epoch=2)
        self.assertEqual(self.call(acl_epoch=2)['state'],'HOLD_DUPLICATE_NO_EFFECT')
    def test_046_db_has_no_release_transition(self):
        self.call()
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT state FROM cases').fetchone()[0],'BLOCKED')
    def test_047_zero_cas_rejected(self):
        self.assertEqual(self.call(expected_revision=0)['state'],'HOLD_CONTEXT_INVALID')
    def test_048_boolean_acl_epoch_rejected(self):
        self.assertEqual(self.call(acl_epoch=True)['state'],'HOLD_CONTEXT_INVALID')
    def test_049_empty_pin_rejected(self):
        self.assertEqual(self.call(pin='bad')['state'],'HOLD_PIN_MISSING')
    def test_050_nan_evidence_claim_has_no_impact(self):
        self.assertIn(self.call(observation={**SAMPLE,'float':float('nan')})['state'],
                      ('HOLD_T143_UNATTESTED_UNWIRED','HOLD_FORGED_OR_UNTRUSTED_OBSERVATION'))


def _make_action_case(action, variant):
    def test(self):
        if variant=='candidate':
            r=self.call(action=action)
            self.assertEqual(r['state'],'HOLD_T143_UNATTESTED_UNWIRED')
        elif variant=='no_evidence':
            self.assertEqual(self.call(action=action,observation=None)['state'],'HOLD_NO_EVIDENCE')
        elif variant=='forged_attestation':
            self.assertEqual(self.call(action=action,observation={**SAMPLE,'publisher_attested':True})['state'],
                             'HOLD_FORGED_OR_UNTRUSTED_OBSERVATION')
        elif variant=='stale':
            self.assertEqual(self.call(action=action,expected_revision=2)['state'],'HOLD_CAS_CONFLICT')
        elif variant=='crash_rollback':
            with self.assertRaises(InjectedCrash):self.call(action=action,fault='before_commit')
            self.assertEqual(self.gate.inspect(self.pin)['held_attempts'],0)
        elif variant=='replay':
            self.call(action=action)
            self.assertEqual(self.call(action=action)['state'],'HOLD_DUPLICATE_NO_EFFECT')
    test.__name__='test_action_'+action.lower()+'_'+variant
    return test

for action in sorted(ACTIONS):
    for variant in ('candidate','no_evidence','forged_attestation','stale','crash_rollback','replay'):
        setattr(PublishCasTests,'test_action_'+action.lower()+'_'+variant,
                _make_action_case(action,variant))


try:
    from boai import core as real_core
except ImportError:
    real_core=None


@unittest.skipIf(real_core is None,'T118 real core.py not included in portable ZIP; GitHub CI must execute')
class RealT118ReleaseTests(unittest.TestCase):
    def test_real_readiness_no_go(self):
        self.assertEqual(real_core.readiness()['release'],'NO_GO')
        self.assertEqual(real_core.readiness()['formal_st'],'0/20')
    def test_real_document_local_only(self):
        with tempfile.TemporaryDirectory() as d:
            db=real_core.connect(Path(d)/'real.sqlite3')
            try:
                real_core.initialize(db)
                doc=real_core.upload(db,'ACT-02','local.txt','T145 synthetic local dev source')
                self.assertEqual(doc['status'],'PENDING_DEV_SCAN')
                self.assertEqual(db.execute("SELECT status FROM documents WHERE id=?",(doc['id'],)).fetchone()[0],
                                 'PENDING_DEV_SCAN')
            finally:db.close()
    def test_real_no_publish_status_transition(self):
        with tempfile.TemporaryDirectory() as d:
            db=real_core.connect(Path(d)/'real.sqlite3')
            try:
                real_core.initialize(db)
                doc=real_core.upload(db,'ACT-02','local.txt','T145 synthetic dev')
                self.assertEqual(db.execute('SELECT count(*) FROM documents WHERE status IN (\'PUBLISHED\',\'CLEAN\')').fetchone()[0],0)
                self.assertEqual(doc['status'],'PENDING_DEV_SCAN')
            finally:db.close()

if __name__=='__main__':unittest.main()
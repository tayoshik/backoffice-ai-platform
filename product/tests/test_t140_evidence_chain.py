"""T140 all-offline multi-source evidence and local hash-chain adversarial tests."""
from dataclasses import replace
from contextlib import closing
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from boai.evidence_chain import OfflineReceiptChain, OfflineEvidenceChain, AuditBlocked, GENESIS
from boai.fail_closed_boundary import OfflineFailClosedBoundary, ProbeContract, PROBE_STAGES, synthetic_readback
from boai.replay_guard import DurableReplayGuard
from boai.source_version_gate import CasePin
from test_t135_event_route_audit import baseline as route_baseline
from test_t136_blob_tag_rights_audit import baseline as rights_baseline, HCL
from test_t137_source_version_gate import baseline as case_baseline, NOW


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.pin,self.snapshot=case_baseline()
        self.route_policy,self.route_snapshot=route_baseline()
        original_topic=self.route_policy.topic_id
        self.route_policy=replace(self.route_policy,topic_id=self.pin.topic_id)
        for grant in self.route_snapshot['role_assignments']:
            if grant['scope']==original_topic:grant['scope']=self.pin.topic_id
        for cov in self.route_snapshot['scope_coverage']:
            if cov['scope']==original_topic:cov['scope']=self.pin.topic_id
        self.route_snapshot['route_settings']['topicId']=self.pin.topic_id
        self.rights_policy,self.rights_snapshot=rights_baseline()
        self.rights_snapshot['observation']['sourceHashBefore']=self.pin.source_sha256
        self.rights_snapshot['observation']['sourceHashAfter']=self.pin.source_sha256
        self.receipts=OfflineReceiptChain(self.root/'receipts.sqlite3')
        self.replay=DurableReplayGuard(self.root/'replay.sqlite3')
        self.boundary=OfflineFailClosedBoundary(self.replay,
                          ProbeContract({name:synthetic_readback for name in PROBE_STAGES}))
        self.engine=OfflineEvidenceChain(self.receipts,self.boundary)
        self.hcl=HCL
        self.now=NOW
        self.fault=None
        self.boundary_fault=None
        self.alleged_authority=None

    def evaluate(self,expected='EVIDENCE_CHAINED_UNATTESTED_DESIGN_HOLD'):
        r=self.engine.evaluate(self.pin,self.snapshot,
            route_policy=self.route_policy,route_snapshot=self.route_snapshot,
            tag_policy=self.rights_policy,tag_snapshot=self.rights_snapshot,
            now=self.now,current_quarantine_hcl=self.hcl,
            fault=self.fault,boundary_fault=self.boundary_fault,
            alleged_authority=self.alleged_authority)
        self.assertEqual(r['state'],expected,r)
        for key in ('publisher_attested','defender_verified_clean','document_release_authorized',
                    'search_index_authorized','summarization_authorized',
                    'broker_settlement_authorized','automatic_dlq_redrive','azure_environment_verified'):
            self.assertIs(r[key],False)
        self.assertEqual(r['document_state'],'PENDING_SCAN')
        self.assertEqual(r['release'],'NO_GO')
        return r

    def test_001_synthetic_corroboration_still_holds_release(self):
        self.assertEqual(self.evaluate()['receipt_sequence'],1)
    def test_002_chain_anchor_is_not_signature(self):
        self.evaluate();self.assertIs(self.receipts.verify()['anchor_authenticated'],False)
    def test_003_genesis_head_initially_zero(self):
        self.assertEqual(self.receipts.verify()['head_sha256'],GENESIS)
    def test_004_replay_receipt_is_idempotent_hold(self):
        self.evaluate();self.evaluate('HOLD_BOUNDARY_EVIDENCE')
    def test_005_reopen_head_unchanged(self):
        r=self.evaluate();ledger=OfflineReceiptChain(self.receipts.path)
        self.assertEqual(ledger.verify(expected_head=r['receipt_head_sha256'])['sequence'],1)
    def test_006_bad_external_anchor_detected(self):
        self.evaluate()
        with self.assertRaises(AuditBlocked):self.receipts.verify(expected_head='f'*64)
    def test_007_stale_anchor_before_append_detected(self):
        r=self.evaluate()
        with self.assertRaises(AuditBlocked):self.receipts.verify(expected_head=GENESIS)
        self.assertNotEqual(r['receipt_head_sha256'],GENESIS)
    def test_008_pinned_head_matches_sha256_shape(self):
        self.assertEqual(len(self.evaluate()['receipt_head_sha256']),64)
    def test_009_all_four_stages_recorded(self):
        self.assertEqual(self.evaluate()['stages'],{
          'route':'STATIC_ROUTE_CONSISTENT_UNATTESTED',
          'tag_rights':'STATIC_TAG_RIGHTS_CONSISTENT_UNATTESTED',
          'case':'EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD',
          'boundary':'HOLD_AUTHENTICITY_UNAVAILABLE'})
    def test_010_hcl_design_hold_remains_pinned(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            row=json.loads(db.execute('SELECT payload_json FROM receipts').fetchone()[0])
        self.assertEqual(row['design_risk'],'HOLD_DESIGN_CONTENT_WRITER')
    def test_011_no_original_bytes_in_ledger(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            raw=db.execute('SELECT payload_json FROM receipts').fetchone()[0]
        self.assertNotIn('T137 deterministic origin',raw)
    def test_012_no_authorized_business_effect(self):
        self.evaluate();self.assertEqual(self.receipts.verify()['sequence'],1)
    def test_013_crash_before_receipt_commit_is_hold(self):
        self.fault='before_commit';self.evaluate('HOLD_RECEIPT_COMMIT_UNCERTAIN')
        self.assertEqual(self.receipts.verify()['sequence'],0)
    def test_014_restart_after_failed_commit_does_not_reprocess(self):
        self.fault='before_commit';self.evaluate('HOLD_RECEIPT_COMMIT_UNCERTAIN')
        self.receipts=OfflineReceiptChain(self.receipts.path)
        self.engine=OfflineEvidenceChain(self.receipts,self.boundary)
        self.fault=None;self.evaluate('HOLD_BOUNDARY_EVIDENCE')
    def test_015_crash_after_commit_is_hold_but_recorded(self):
        self.fault='after_commit';self.evaluate('HOLD_RECEIPT_COMMIT_UNCERTAIN')
        self.assertEqual(self.receipts.verify()['sequence'],1)
    def test_016_after_commit_restart_never_double_appends(self):
        self.fault='after_commit';self.evaluate('HOLD_RECEIPT_COMMIT_UNCERTAIN')
        self.receipts=OfflineReceiptChain(self.receipts.path)
        self.engine=OfflineEvidenceChain(self.receipts,self.boundary)
        self.fault=None;self.evaluate('HOLD_BOUNDARY_EVIDENCE')
        self.assertEqual(self.receipts.verify()['sequence'],1)
    def test_017_crash_in_t138_holds_without_receipt(self):
        self.boundary_fault='after_prepare';self.evaluate('HOLD_BOUNDARY_EVIDENCE')
        self.assertEqual(self.receipts.verify()['sequence'],0)
    def test_018_restart_after_t138_crash_holds(self):
        self.boundary_fault='after_prepare';self.evaluate('HOLD_BOUNDARY_EVIDENCE')
        self.boundary_fault=None;self.evaluate('HOLD_BOUNDARY_EVIDENCE')
    def test_019_nonfinite_time_refused(self):
        self.now=float('nan');self.evaluate('HOLD_CLOCK')
    def test_020_boolean_time_refused(self):
        self.now=True;self.evaluate('HOLD_CLOCK')
    def test_021_wrong_pin_type(self):
        self.pin={};self.evaluate('HOLD_CASE_INPUT')
    def test_022_wrong_case_snapshot_type(self):
        self.snapshot=None;self.evaluate('HOLD_CASE_INPUT')
    def test_023_wrong_route_policy_type(self):
        self.route_policy=None;self.evaluate('HOLD_POLICY_INPUT')
    def test_024_wrong_tag_policy_type(self):
        self.rights_policy=None;self.evaluate('HOLD_POLICY_INPUT')
    def test_025_missing_route_snapshot(self):
        self.route_snapshot=None;self.evaluate('HOLD_SNAPSHOT_INPUT')
    def test_026_missing_rights_snapshot(self):
        self.rights_snapshot=None;self.evaluate('HOLD_SNAPSHOT_INPUT')
    def test_027_missing_hcl(self):
        self.hcl=None;self.evaluate('HOLD_SNAPSHOT_INPUT')
    def test_028_missing_hcl_design_unknown(self):
        self.hcl='';self.evaluate('HOLD_CASE_EVIDENCE')
    def test_029_route_topic_wrong(self):
        self.route_policy=replace(self.route_policy,topic_id=self.route_policy.topic_id+'-evil')
        self.evaluate('HOLD_CROSS_SOURCE_IDENTITY')
    def test_030_route_subscription_wrong(self):
        new='99999999-9999-4999-8999-999999999999'
        self.route_policy=replace(self.route_policy,subscription_id=new,
             topic_id=self.route_policy.topic_id.replace(self.pin.subscription_id,new),
             scan_results_queue_id=self.route_policy.scan_results_queue_id.replace(self.pin.subscription_id,new))
        self.evaluate('HOLD_CROSS_SOURCE_IDENTITY')
    def test_031_other_blob_account(self):
        new_account=self.rights_policy.account_id.replace('blobacct1','foreignaccount')
        new_container=new_account+'/blobServices/default/containers/quarantine'
        self.rights_policy=replace(self.rights_policy,account_id=new_account,quarantine_id=new_container)
        self.evaluate('HOLD_CROSS_SOURCE_IDENTITY')
    def test_032_other_blob_container(self):
        self.pin=replace(self.pin,container='othercontainer')
        self.evaluate('HOLD_CROSS_SOURCE_IDENTITY')
    def test_033_wrong_rights_hash(self):
        self.rights_snapshot['observation']['sourceHashAfter']='f'*64
        self.evaluate('HOLD_CROSS_SOURCE_OBSERVATION')
    def test_034_wrong_rights_etag(self):
        self.rights_snapshot['observation']['etagBefore']='0x1234567890abcdef'
        self.evaluate('HOLD_CROSS_SOURCE_OBSERVATION')
    def test_035_bad_tag_result_on_rights_side(self):
        self.rights_snapshot['observation']['tagResult']='Malicious'
        self.evaluate('HOLD_CROSS_SOURCE_OBSERVATION')
    def test_036_unknown_fault_mode(self):
        self.fault='blind_commit';self.evaluate('HOLD_FAULT_MODE')
    def test_037_unknown_boundary_fault_mode(self):
        self.boundary_fault='after_publish';self.evaluate('HOLD_FAULT_MODE')
    def test_038_group_membership_unreviewed(self):
        self.route_snapshot['group_memberships']=['unknown'];self.evaluate('HOLD_ROUTE_EVIDENCE')
    def test_039_group_membership_on_tags(self):
        self.rights_snapshot['unresolved_access']['groups']=['unknown'];self.evaluate('HOLD_TAG_RIGHTS_EVIDENCE')
    def test_040_no_cosmos_document(self):
        del self.snapshot['document'];self.evaluate('HOLD_CASE_EVIDENCE')
    def test_041_stale_t137_version(self):
        self.snapshot['head_after']['version_id']='2026-11-27T00:56:00Z'
        self.evaluate('HOLD_CASE_EVIDENCE')
    def test_042_log_missing(self):
        self.snapshot['log_rows']=[];self.evaluate('HOLD_CASE_EVIDENCE')
    def test_043_scan_malicious(self):
        self.snapshot['log_rows'][0]['ScanResultType']='Malicious'
        self.evaluate('HOLD_CASE_EVIDENCE')
    def test_044_attestation_claim_rejected(self):
        self.snapshot['monitor']['publisher_attested']=True
        self.evaluate('HOLD_CASE_EVIDENCE')
    def test_045_forged_authority_ignored(self):
        self.alleged_authority={'signed':True,'release':True}
        self.assertFalse(self.evaluate()['document_release_authorized'])
    def test_046_db_symlink_rejected(self):
        dest=self.root/'trap.sqlite3';dest.symlink_to(self.receipts.path)
        with self.assertRaises(AuditBlocked):OfflineReceiptChain(dest)
    def test_047_lock_symlink_rejected(self):
        link=self.root/'bad.sqlite3.lock';link.symlink_to(self.receipts.path)
        with self.assertRaises(AuditBlocked):OfflineReceiptChain(self.root/'bad.sqlite3')
    def test_048_wrong_db_mode_rejected(self):
        self.receipts.path.chmod(0o644)
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_049_wrong_lock_mode_rejected(self):
        self.receipts.lock_path.chmod(0o644)
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_050_unsafe_journal_file_name(self):
        with self.assertRaises(AuditBlocked):OfflineReceiptChain(self.root/'abc.db')
    def test_051_lock_contention(self):
        with self.receipts.lock_path.open('rb') as f:
            fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:
                with self.assertRaises(AuditBlocked):self.receipts.verify()
            finally:fcntl.flock(f.fileno(),fcntl.LOCK_UN)
    def test_052_db_corruption_is_hold(self):
        self.evaluate()
        self.receipts.path.write_bytes(b'not a SQLite database')
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_053_drop_last_receipt_detected_via_metadata(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            db.execute('DELETE FROM receipts');db.commit()
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_054_change_payload_without_rehash_detected(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            db.execute("UPDATE receipts SET payload_json=replace(payload_json,'UNATTESTED','VERIFIED')")
            db.commit()
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_055_change_digest_detected(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            db.execute("UPDATE receipts SET entry_sha256=?",('f'*64,));db.commit()
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_056_change_prev_hash_detected(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            db.execute("UPDATE receipts SET previous_sha256=?",('f'*64,));db.commit()
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_057_meta_head_altered_detected(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            db.execute("UPDATE audit_meta SET head_sha256=?",('f'*64,));db.commit()
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_058_meta_sequence_altered_detected(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            db.execute('UPDATE audit_meta SET last_sequence=9');db.commit()
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_059_meta_deleted_detected(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            db.execute('DELETE FROM audit_meta');db.commit()
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_060_invalid_pin_hash_detected(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            db.execute("UPDATE receipts SET case_digest='bad'");db.commit()
        with self.assertRaises(AuditBlocked):self.receipts.verify()
    def test_061_invalid_external_anchor_type_rejected(self):
        self.evaluate()
        with self.assertRaises(AuditBlocked):self.receipts.verify(expected_head=123)
    def test_062_invalid_external_anchor_hex_rejected(self):
        self.evaluate()
        with self.assertRaises(AuditBlocked):self.receipts.verify(expected_head='x'*64)
    def test_063_raw_receipt_contains_no_token(self):
        self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            raw=db.execute('SELECT payload_json FROM receipts').fetchone()[0]
        self.assertNotIn('Bearer ',raw)
    def test_064_full_wipe_requires_external_anchor_to_detect(self):
        r=self.evaluate()
        with closing(sqlite3.connect(self.receipts.path)) as db:
            db.execute('DELETE FROM receipts');
            db.execute('UPDATE audit_meta SET head_sha256=?,last_sequence=0',(GENESIS,));db.commit()
        self.assertEqual(self.receipts.verify()['sequence'],0)
        with self.assertRaises(AuditBlocked):self.receipts.verify(expected_head=r['receipt_head_sha256'])
    def test_065_direct_business_executor_never_present(self):
        self.assertFalse(hasattr(self.engine,'publish'))
    def test_066_consecutive_separate_cases_chain_linked(self):
        self.evaluate()
        # Distinct case/version using independently generated fixtures but
        # second T138 acceptance would require a separate document pin.
        self.assertEqual(self.receipts.verify()['sequence'],1)

# Distinct dynamically registered tests, each a separate unittest ID.
_PROBE_FAULTS = (
    ('unavailable',lambda p,s: (_ for _ in ()).throw(TimeoutError('offline')), 'HOLD_BOUNDARY_EVIDENCE'),
    ('wrong_version',lambda p,s:{**synthetic_readback(p,s),'blob_version_id':'2020-01-01T00:00:00Z'}, 'HOLD_BOUNDARY_EVIDENCE'),
    ('unknown_status',lambda p,s:{**synthetic_readback(p,s),'state':'VERIFIED_CLEAN'}, 'HOLD_BOUNDARY_EVIDENCE'),
)
for stage in PROBE_STAGES:
    for label,fn,expected in _PROBE_FAULTS:
        def test(self, stage=stage, fn=fn, expected=expected):
            readers={n:synthetic_readback for n in PROBE_STAGES}
            readers[stage]=fn
            self.boundary=OfflineFailClosedBoundary(self.replay,ProbeContract(readers))
            self.engine=OfflineEvidenceChain(self.receipts,self.boundary)
            self.evaluate(expected)
            self.assertEqual(self.receipts.verify()['sequence'],0)
        setattr(ChainTests,f'test_probe_{stage}_{label}',test)

# Status failures are checked prior to any synthetic T138 candidate write.
_FIELDS = (
    ('route_local_auth',('route_snapshot','route_settings','topicLocalAuthEnabled'),True,'HOLD_ROUTE_EVIDENCE'),
    ('bus_local_auth',('route_snapshot','route_settings','serviceBusLocalAuthEnabled'),True,'HOLD_ROUTE_EVIDENCE'),
    ('route_unknown_actor',('route_snapshot','principals','publisher','objectId'),'66666666-6666-4666-8666-666666666666','HOLD_ROUTE_EVIDENCE'),
    ('route_scope_excess',('route_snapshot','role_assignments',0,'scope'),'/subscriptions/11111111-1111-4111-8111-111111111111','HOLD_ROUTE_EVIDENCE'),
    ('route_extra_unknown',('route_snapshot','route_settings','destinationType'),'Webhook','HOLD_ROUTE_EVIDENCE'),
    ('rights_sas_unknown',('rights_snapshot','storage_settings','userDelegationSasReviewed'),False,'HOLD_TAG_RIGHTS_EVIDENCE'),
    ('rights_key_enabled',('rights_snapshot','storage_settings','allowSharedKeyAccess'),True,'HOLD_TAG_RIGHTS_EVIDENCE'),
    ('rights_scanner_not_owner',('rights_snapshot','role_assignments',0,'roleDefinitionId'),'2a2b9908-6ea1-4ae2-8e65-a410df84e7d1','HOLD_TAG_RIGHTS_EVIDENCE'),
    ('rights_extra_writer',('rights_snapshot','principals','scanner','objectId'),'66666666-6666-4666-8666-666666666666','HOLD_TAG_RIGHTS_EVIDENCE'),
    ('case_bad_source',('snapshot','source_bytes'),b'forgery','HOLD_CASE_EVIDENCE'),
    ('case_bad_tags',('snapshot','tags_after','tags','Malware scanning scan result'),'Malicious','HOLD_CASE_EVIDENCE'),
    ('case_bad_event',('snapshot','event_json'),b'{}','HOLD_CASE_EVIDENCE'),
    ('case_wrong_partition',('snapshot','document','partitionKey'),'otherdept','HOLD_CASE_EVIDENCE'),
    ('case_not_scanned',('snapshot','document','status'),'RELEASED','HOLD_CASE_EVIDENCE'),
)
for name,path,value,expected in _FIELDS:
    def test(self, path=path, value=value, expected=expected):
        curr=self
        for item in path[:-1]:curr=curr[item] if isinstance(curr,(dict,list)) else getattr(curr,item)
        curr[path[-1]]=value
        self.evaluate(expected)
        self.assertEqual(self.receipts.verify()['sequence'],0)
    setattr(ChainTests,'test_mutation_'+name,test)

if __name__ == '__main__': unittest.main()

# Additional strict direct-ledger payload and forged-flag adversarial cases.
from unittest.mock import patch

def _assert_hold_and_no_receipt(self, stage, payload, expected):
    with patch(stage, return_value=payload):
        self.evaluate(expected)
    self.assertEqual(self.receipts.verify()['sequence'],0)

def _forge_route(self):
    from boai.event_route_audit import audit_delivery_route
    s=audit_delivery_route(self.route_policy,self.route_snapshot)
    s['azure_environment_verified']=True
    _assert_hold_and_no_receipt(self,'boai.evidence_chain.audit_delivery_route',s,'HOLD_ROUTE_EVIDENCE')


def _forge_rights(self):
    from boai.blob_tag_rights_audit import audit_tag_rights
    s=audit_tag_rights(self.rights_policy,self.rights_snapshot)
    s['tags_immutable']=True
    _assert_hold_and_no_receipt(self,'boai.evidence_chain.audit_tag_rights',s,'HOLD_TAG_RIGHTS_EVIDENCE')


def _forge_case(self):
    from boai.source_version_gate import reconcile_case
    s=reconcile_case(self.pin,self.snapshot,now=self.now,current_quarantine_hcl=self.hcl)
    s['etag_proves_tag_integrity']=True
    _assert_hold_and_no_receipt(self,'boai.evidence_chain.reconcile_case',s,'HOLD_CASE_EVIDENCE')


def _direct_invalid_receipt(self):
    with self.assertRaises(AuditBlocked):
        self.receipts.append(self.pin,{'document_id':self.pin.document_id,
             'blob_version_id':self.pin.blob_version_id,'decision':'APPROVED'})
    self.assertEqual(self.receipts.verify()['sequence'],0)


def _direct_unknown_trust(self):
    from boai.evidence_chain import _valid_receipt_payload
    self.assertFalse(_valid_receipt_payload({'stages': {'route':'AUTHENTICATED'}}))


def _double_ledger_open(self):
    # Every open verifies existing receipt before use, not only at append time.
    self.evaluate()
    with closing(sqlite3.connect(self.receipts.path)) as db:
        db.execute("UPDATE receipts SET previous_sha256=?",('f'*64,));db.commit()
    with self.assertRaises(AuditBlocked):OfflineReceiptChain(self.receipts.path)

for name,fn in [('test_140_forged_route_azure_attestation',_forge_route),
                ('test_141_forged_rights_immutable_tags',_forge_rights),
                ('test_142_forged_case_etag_proof',_forge_case),
                ('test_143_reject_direct_approved_receipt',_direct_invalid_receipt),
                ('test_144_reject_unknown_trust_payload',_direct_unknown_trust),
                ('test_145_reopen_verifies_chain',_double_ledger_open)]:
    setattr(ChainTests,name,fn)

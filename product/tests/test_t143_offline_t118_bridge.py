"""T143 offline source-level T118 SQLite -> T140/T142 integration tests.

Portable: exact published T118 schema represented with local SQLite fixtures.
When running in the full GitHub repository, additional tests invoke real T118
core.initialize/upload/ACL functions. Never test a real Azure environment.
"""
from __future__ import annotations

from dataclasses import replace
from unittest.mock import Mock
import copy
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest

from boai.offline_t118_bridge import LocalDocumentLink, OfflineT118EvidenceBridge
from boai.cross_surface_guard import OfflineCrossSurfaceGuard
from boai.provisional_classification import Document, ROLES
from boai.evidence_chain import OfflineEvidenceChain, OfflineReceiptChain
from boai.fail_closed_boundary import OfflineFailClosedBoundary, ProbeContract, PROBE_STAGES, synthetic_readback
from boai.replay_guard import DurableReplayGuard
from test_t135_event_route_audit import baseline as route_baseline
from test_t136_blob_tag_rights_audit import baseline as rights_baseline, HCL
from test_t137_source_version_gate import baseline as case_baseline, NOW, BLOB

try:
    from boai import core as real_core
except ImportError:
    real_core = None

SURFACES = {
    'WEB': 'VIEW_METADATA', 'API': 'VIEW_METADATA',
    'WORKER': 'SUMMARIZE', 'SEARCH': 'SEARCH',
    'SUMMARY': 'SUMMARIZE', 'TAG': 'VIEW_TAGS',
    'DELETE': 'DELETE', 'DOWNLOAD': 'DOWNLOAD',
}
LOCAL_ID = 'a' * 32


def local_schema(db):
    """A literal fixture for the T118 core.initialize layout, not an Azure DB."""
    db.executescript('''
        CREATE TABLE actors(id TEXT PRIMARY KEY,department INTEGER NOT NULL,
          role TEXT NOT NULL,synthetic INTEGER NOT NULL DEFAULT 1,
          active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE documents(id TEXT PRIMARY KEY,department INTEGER NOT NULL,
          owner TEXT NOT NULL,filename TEXT NOT NULL,content BLOB NOT NULL,
          content_sha256 TEXT NOT NULL,status TEXT NOT NULL,
          version INTEGER NOT NULL DEFAULT 1, preview256 TEXT,preview5120 TEXT,
          created_at REAL NOT NULL,updated_at REAL NOT NULL);
        CREATE TABLE document_acl(doc_id TEXT NOT NULL,actor_id TEXT NOT NULL,
          permission TEXT NOT NULL,PRIMARY KEY(doc_id,actor_id));
        CREATE TABLE jobs(id TEXT PRIMARY KEY,doc_id TEXT NOT NULL,
          source_version INTEGER NOT NULL,status TEXT NOT NULL,
          attempts INTEGER NOT NULL DEFAULT 0,lease_token TEXT,
          lease_until REAL NOT NULL DEFAULT 0,outcome TEXT,created_at REAL NOT NULL);
        CREATE TABLE audit(id INTEGER PRIMARY KEY AUTOINCREMENT,at REAL NOT NULL,
          actor_id TEXT NOT NULL,department INTEGER NOT NULL,action TEXT NOT NULL,
          doc_id TEXT,result TEXT NOT NULL);
    ''')
    for i in range(1,43):
        db.execute('INSERT INTO actors(id,department,role) VALUES(?,?,?)',
                   (f'ACT-{i:02d}',(i-1)//3+1,ROLES[(i-1)%3]))


def seed_document(db,*,id=LOCAL_ID,owner='ACT-02',department=1,source=BLOB):
    digest=hashlib.sha256(source).hexdigest()
    db.execute('INSERT INTO documents(id,department,owner,filename,content,content_sha256,status,version,created_at,updated_at) '
               'VALUES(?,?,?,?,?,?,?,?,?,?)',
               (id,department,owner,'source.txt',source,digest,'PENDING_DEV_SCAN',1,1.0,1.0))
    db.execute('INSERT INTO document_acl(doc_id,actor_id,permission) VALUES(?,?,?)',
               (id,owner,'READ'))
    db.execute('INSERT INTO jobs(id,doc_id,source_version,status,created_at) VALUES(?,?,?,?,?)',
               ('b'*32,id,1,'QUEUED',1.0))


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.db=sqlite3.connect(':memory:',isolation_level=None)
        self.addCleanup(self.db.close)
        local_schema(self.db)
        seed_document(self.db)
        self.pin,self.snapshot=case_baseline()
        self.route_policy,self.route_snapshot=route_baseline()
        prior_topic=self.route_policy.topic_id
        self.route_policy=replace(self.route_policy,topic_id=self.pin.topic_id)
        for grant in self.route_snapshot['role_assignments']:
            if grant['scope']==prior_topic:grant['scope']=self.pin.topic_id
        for item in self.route_snapshot['scope_coverage']:
            if item['scope']==prior_topic:item['scope']=self.pin.topic_id
        self.route_snapshot['route_settings']['topicId']=self.pin.topic_id
        self.tag_policy,self.tag_snapshot=rights_baseline()
        self.tag_snapshot['observation']['sourceHashBefore']=self.pin.source_sha256
        self.tag_snapshot['observation']['sourceHashAfter']=self.pin.source_sha256
        receipts=OfflineReceiptChain(self.root/'receipts.sqlite3')
        replay=DurableReplayGuard(self.root/'replay.sqlite3')
        boundary=OfflineFailClosedBoundary(replay,
            ProbeContract({name:synthetic_readback for name in PROBE_STAGES}))
        self.evidence=OfflineEvidenceChain(receipts,boundary)
        self.policy=OfflineCrossSurfaceGuard()
        self.addCleanup(lambda: self.policy.close())
        self.policy.install_test_document(Document(
            doc_id='DOC-'+self.pin.document_id,department=1,owner='ACT-02',
            classification='T141_DRAFT_INTERNAL'))
        self.ticket=self.policy.issue_offline_ticket('ACT-02','DOC-'+self.pin.document_id,now=int(NOW))
        self.link=LocalDocumentLink(LOCAL_ID,1,'ACT-02',1,
                                   'DOC-'+self.pin.document_id,self.pin.source_sha256)
        self.bridge=OfflineT118EvidenceBridge(self.db,self.evidence,self.policy)
        self.now=NOW
        self.surface='WEB';self.operation='VIEW_METADATA'
        self.hcl=HCL

    def evaluate(self, expected='HOLD_T118_GATE_NOT_WIRED',**changes):
        args=dict(surface=self.surface,operation=self.operation,now=self.now,
                  route_policy=self.route_policy,route_snapshot=self.route_snapshot,
                  tag_policy=self.tag_policy,tag_snapshot=self.tag_snapshot,
                  current_quarantine_hcl=self.hcl)
        args.update(changes)
        result=self.bridge.inspect(self.link,self.pin,self.snapshot,self.ticket,**args)
        self.assertEqual(result['state'],expected,result)
        for field in ('t118_web_api_worker_intercepted','t127_t132_live_adapters_integrated',
                      't118_database_modified','authorization_granted','publisher_attested',
                      'defender_verified_clean','document_release_authorized',
                      'search_index_authorized','summarization_authorized',
                      'download_authorized','broker_settlement_authorized',
                      'automatic_dlq_redrive','business_policy_approved','azure_environment_verified'):
            self.assertIs(result[field],False,field)
        self.assertEqual(result['document_state'],'PENDING_SCAN')
        self.assertEqual(result['formal_st'],'0/20')
        self.assertEqual(result['release'],'NO_GO')
        self.assertEqual(result['evidence_scope'],'OFFLINE_T118_SQLITE_TO_T140_T142_BRIDGE')
        return result

    def test_001_match_still_not_wired(self):
        r=self.evaluate();self.assertTrue(r['t118_source_snapshot_matches'])
    def test_002_receipt_kept_separate(self):
        self.evaluate();self.assertEqual(self.db.execute('SELECT COUNT(*) FROM audit').fetchone()[0],0)
    def test_003_real_t118_schema_has_no_classification(self):
        cols={i[1] for i in self.db.execute('PRAGMA table_info(documents)')}
        self.assertNotIn('classification',cols)
    def test_004_t140_replay_never_releases(self):
        self.evaluate();self.evaluate('HOLD_T140_EVIDENCE')
    def test_005_broker_job_remains_queued(self):
        self.evaluate();self.assertEqual(self.db.execute('SELECT status FROM jobs').fetchone()[0],'QUEUED')
    def test_006_no_t118_bytes_in_receipt(self):
        self.evaluate();self.assertNotIn(BLOB,Path(self.evidence.ledger.path).read_bytes())
    def test_007_forced_publication_executor_not_run(self):
        f=Mock();r=self.bridge.attempt_effect('release_document',f,self.link,self.pin,
              self.snapshot,self.ticket,surface='WEB',operation='VIEW_METADATA',now=self.now,
              route_policy=self.route_policy,route_snapshot=self.route_snapshot,
              tag_policy=self.tag_policy,tag_snapshot=self.tag_snapshot,current_quarantine_hcl=HCL)
        self.assertEqual(r['state'],'HOLD_T118_GATE_NOT_WIRED');f.assert_not_called()
    def test_008_unknown_effect_rejected(self):
        r=self.bridge.attempt_effect('promote',Mock());self.assertEqual(r['state'],'HOLD_UNKNOWN_ACTION')
    def test_009_bad_callable_rejected(self):
        r=self.bridge.attempt_effect('delete_document',None);self.assertEqual(r['state'],'HOLD_EXECUTOR_INVALID')
    def test_010_wrong_local_link(self):
        self.link=replace(self.link,mock_document_id='DOC-different')
        self.evaluate('HOLD_CROSS_CASE_LINK')
    def test_011_unknown_local_id(self):
        self.link=replace(self.link,local_document_id='f'*32)
        self.evaluate('HOLD_T118_DOCUMENT_MISSING')
    def test_012_local_version_changed(self):
        self.db.execute('UPDATE documents SET version=version+1')
        self.evaluate('HOLD_T118_DOCUMENT_CHANGED')
    def test_013_local_pending_dev_marked_ready(self):
        self.db.execute("UPDATE documents SET status='READY_DEV_ONLY'")
        self.evaluate('HOLD_T118_DOCUMENT_CHANGED')
    def test_014_source_byte_tampering(self):
        self.db.execute('UPDATE documents SET content=?',(b'forged',))
        self.evaluate('HOLD_T118_SOURCE_CHANGED')
    def test_015_content_hash_forgery(self):
        self.db.execute('UPDATE documents SET content_sha256=?',('f'*64,))
        self.evaluate('HOLD_T118_DOCUMENT_CHANGED')
    def test_016_cross_department(self):
        self.db.execute('UPDATE documents SET department=2')
        self.evaluate('HOLD_T118_DOCUMENT_CHANGED')
    def test_017_owner_deactivated(self):
        self.db.execute("UPDATE actors SET active=0 WHERE id='ACT-02'")
        self.evaluate('HOLD_T118_OWNER_IDENTITY')
    def test_018_owner_role_forged(self):
        self.db.execute("UPDATE actors SET role='DEPARTMENT_MANAGER' WHERE id='ACT-02'")
        self.evaluate('HOLD_T118_OWNER_IDENTITY')
    def test_019_non_owner_read_grant_rejected(self):
        self.db.execute("INSERT INTO document_acl VALUES(?,?,?)",(LOCAL_ID,'ACT-01','READ'))
        self.evaluate('HOLD_T118_LEGACY_READ_ACL')
    def test_020_acl_removed(self):
        self.db.execute('DELETE FROM document_acl')
        self.evaluate('HOLD_T118_LEGACY_READ_ACL')
    def test_021_local_worker_claimed_job(self):
        self.db.execute("UPDATE jobs SET status='LEASED',attempts=1")
        self.evaluate('HOLD_T118_JOB_CHANGED')
    def test_022_duplicate_job(self):
        self.db.execute('INSERT INTO jobs(id,doc_id,source_version,status,created_at) VALUES(?,?,?,?,?)',
                        ('c'*32,LOCAL_ID,1,'QUEUED',1))
        self.evaluate('HOLD_T118_JOB_CHANGED')
    def test_023_missing_jobs(self):
        self.db.execute('DELETE FROM jobs');self.evaluate('HOLD_T118_JOB_CHANGED')
    def test_024_missing_actor(self):
        self.db.execute('DELETE FROM actors WHERE id=?',('ACT-02',))
        self.evaluate('HOLD_T118_OWNER_IDENTITY')
    def test_025_source_blob_changed(self):
        self.snapshot['blob_bytes']=b'fake';self.evaluate('HOLD_T140_EVIDENCE')
    def test_026_malicious_scan_event(self):
        self.snapshot['tags_after']['tags']['Malware scanning scan result']='Malicious'
        self.evaluate('HOLD_T140_EVIDENCE')
    def test_027_forged_authority(self):
        self.evaluate('HOLD_FORGED_AUTHORITY',alleged_authority={'signed':True})
    def test_028_policy_expired(self):
        self.ticket=replace(self.ticket,expires_at=1100)
        self.evaluate('HOLD_T142_REJECTED')
    def test_029_policy_revoked(self):
        self.policy.simulate_policy_rotation()
        self.evaluate('HOLD_T142_REJECTED')
    def test_030_policy_retired_document(self):
        self.policy.simulate_retire_document('ACT-03','DOC-'+self.pin.document_id)
        self.evaluate('HOLD_T142_MOCK_MAPPING')
    def test_031_document_link_absent(self):
        self.link=None;self.evaluate('HOLD_LOCAL_LINK')
    def test_032_version_link_forged(self):
        self.link=replace(self.link,local_document_version=3)
        self.evaluate('HOLD_T118_DOCUMENT_CHANGED')
    def test_033_unsupported_action(self):
        self.evaluate('HOLD_UNSUPPORTED_SURFACE_ACTION',surface='WEB',operation='SUMMARIZE')
    def test_034_absent_doc_bytes(self):
        self.snapshot.pop('source_bytes');self.evaluate('HOLD_INPUT_OR_SESSION')
    def test_035_null_ticket(self):
        self.ticket=None;self.evaluate('HOLD_INPUT_OR_SESSION')
    def test_036_t142_mapping_changed(self):
        self.policy.db.execute("UPDATE documents SET owner='ACT-03'")
        self.evaluate('HOLD_T142_MOCK_MAPPING')
    def test_037_t140_hcl_missing(self):
        self.hcl='';self.evaluate('HOLD_T140_EVIDENCE')
    def test_038_wrong_job_version(self):
        self.db.execute('UPDATE jobs SET source_version=3')
        self.evaluate('HOLD_T118_JOB_CHANGED')
    def test_039_local_classification_migration_unreviewed(self):
        self.db.execute('ALTER TABLE documents ADD COLUMN classification TEXT')
        self.evaluate('HOLD_T118_CLASSIFICATION_MIGRATION_UNREVIEWED')
    def test_040_no_t118_schema(self):
        self.db.execute('DROP TABLE documents');self.evaluate('HOLD_T118_SCHEMA')

    def test_041_t118_preview_appeared(self):
        self.db.execute('UPDATE documents SET preview256=?',('looks harmless',))
        self.evaluate('HOLD_T118_JOB_CHANGED')
    def test_042_job_settlement_forged(self):
        self.db.execute("UPDATE jobs SET outcome='DONE'")
        self.evaluate('HOLD_T118_JOB_CHANGED')
    def test_043_lease_injected(self):
        self.db.execute('UPDATE jobs SET lease_until=99999')
        self.evaluate('HOLD_T118_JOB_CHANGED')
    def test_044_case_receipt_version_changed(self):
        self.snapshot['document']['blobVersionId']='2026-11-27T00:57:00Z'
        self.evaluate('HOLD_T140_EVIDENCE')
    def test_045_unauthorized_t140_replay(self):
        self.evaluate();self.evaluate('HOLD_T140_EVIDENCE')
    def test_046_unsupported_surface_nonstring(self):
        self.evaluate('HOLD_UNSUPPORTED_SURFACE_ACTION',surface=['WEB'])
    def test_047_unsupported_action_nonstring(self):
        self.evaluate('HOLD_UNSUPPORTED_SURFACE_ACTION',operation={})
    def test_048_t142_access_deny_unchanged_at_boundary(self):
        r=self.evaluate(surface='API',operation='READ_CONTENT')
        self.assertFalse(r['authorization_granted'])
    def test_049_t140_evidence_missing(self):
        self.snapshot['log_rows']=[]
        self.evaluate('HOLD_T140_EVIDENCE')
    def test_050_legacy_acl_permission_escalated(self):
        self.db.execute("UPDATE document_acl SET permission='OWNER'")
        self.evaluate('HOLD_T118_LEGACY_READ_ACL')
    def test_051_t142_acl_version_advanced(self):
        self.policy.simulate_policy_rotation()
        self.evaluate('HOLD_T142_REJECTED')
    def test_052_t118_actor_synthetic_off(self):
        self.db.execute('UPDATE actors SET synthetic=0 WHERE id=?',('ACT-02',))
        self.evaluate('HOLD_T118_OWNER_IDENTITY')
    def test_053_t118_owner_renamed(self):
        self.db.execute("UPDATE documents SET owner='ACT-03'")
        self.evaluate('HOLD_T118_DOCUMENT_CHANGED')
    def test_054_t118_doc_deleted(self):
        self.db.execute('DELETE FROM documents')
        self.evaluate('HOLD_T118_DOCUMENT_MISSING')
    def test_055_forced_executor_not_called_on_malware(self):
        self.snapshot['tags_after']['tags']['Malware scanning scan result']='Malicious'
        f=Mock()
        r=self.bridge.attempt_effect('index_for_search',f,self.link,self.pin,
              self.snapshot,self.ticket,surface='SEARCH',operation='SEARCH',now=self.now,
              route_policy=self.route_policy,route_snapshot=self.route_snapshot,
              tag_policy=self.tag_policy,tag_snapshot=self.tag_snapshot,
              current_quarantine_hcl=HCL)
        self.assertEqual(r['state'],'HOLD_T140_EVIDENCE')
        f.assert_not_called()
    def test_056_t140_exception_caught(self):
        self.evidence.evaluate=Mock(side_effect=RuntimeError('synthetic fault'))
        self.evaluate('HOLD_T140_UNAVAILABLE')
    def test_057_t142_exception_caught(self):
        self.policy.review=Mock(side_effect=RuntimeError('synthetic fault'))
        self.evaluate('HOLD_T142_UNAVAILABLE')
    def test_058_t140_invalid_response_caught(self):
        self.evidence.evaluate=Mock(return_value=None)
        self.evaluate('HOLD_T140_UNAVAILABLE')
    def test_059_t142_invalid_response_caught(self):
        self.policy.review=Mock(return_value=None)
        self.evaluate('HOLD_T142_UNAVAILABLE')
    def test_060_unknown_sqlite_row_provenance(self):
        self.db.execute('ALTER TABLE documents ADD COLUMN classification TEXT')
        self.evaluate('HOLD_T118_CLASSIFICATION_MIGRATION_UNREVIEWED')


# The matrix operates on T118-shaped SQLite local fixtures; no real users or cloud.
def matrix_case(dept, role, surface, operation):
    def test(self):
        owner=f'ACT-{(dept-1)*3+role+1:02d}'
        self.db.execute('DELETE FROM jobs')
        self.db.execute('DELETE FROM document_acl')
        self.db.execute('DELETE FROM documents')
        seed_document(self.db,owner=owner,department=dept)
        self.policy.close()
        self.policy=OfflineCrossSurfaceGuard()
        self.policy.install_test_document(Document(
            doc_id='DOC-'+self.pin.document_id,department=dept,owner=owner,
            classification='T141_DRAFT_INTERNAL'))
        self.ticket=self.policy.issue_offline_ticket(owner,'DOC-'+self.pin.document_id,now=int(NOW))
        self.link=replace(self.link,local_owner_id=owner,local_department=dept)
        self.bridge=OfflineT118EvidenceBridge(self.db,self.evidence,self.policy)
        self.evaluate(surface=surface,operation=operation)
    test.__name__=f'test_matrix_dept{dept:02d}_role{role}_{surface.lower()}'
    return test

for _dept in range(1,15):
    for _role in (1,2): # T118 REGISTRAR and DEPARTMENT_MANAGER are uploaders.
        for _surface,_action in SURFACES.items():
            setattr(PipelineTests,
                    f'test_matrix_dept{_dept:02d}_role{_role}_{_surface.lower()}',
                    matrix_case(_dept,_role,_surface,_action))


# Deliberately executes T118 *real* core functions when present in GitHub CI.
# In a portable T133-T143 offline archive, the original T118 files were not
# distributed: these tests are SKIPPED and never silently counted as verified.
@unittest.skipIf(real_core is None,'T118 core source absent from standalone offline archive')
class RealT118CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.db=real_core.connect(Path(self.tmp.name)/'t118.sqlite3')
        self.addCleanup(self.db.close)
        real_core.initialize(self.db)

    def test_001_real_local_upload_matches_t143_schema(self):
        record=real_core.upload(self.db,'ACT-02','source.txt',BLOB.decode('utf-8'))
        self.assertEqual(record['status'],'PENDING_DEV_SCAN')
        self.assertEqual(record['version'],1)
        from boai.offline_t118_bridge import _take
        pin,_=case_baseline()
        link=LocalDocumentLink(record['id'],1,'ACT-02',1,'DOC-'+pin.document_id,pin.source_sha256)
        state,_=_take(self.db,link,pin)
        self.assertEqual(state,'LOCAL_T118_SNAPSHOT_MATCHED_UNATTESTED')
        self.assertEqual(real_core.readiness()['release'],'NO_GO')

    def test_002_real_local_acl_grant_detects_legacy_gap(self):
        record=real_core.upload(self.db,'ACT-02','source.txt',BLOB.decode('utf-8'))
        real_core.set_document_acl(self.db,'ACT-03',record['id'],'ACT-01',True)
        from boai.offline_t118_bridge import _take
        pin,_=case_baseline()
        link=LocalDocumentLink(record['id'],1,'ACT-02',1,'DOC-'+pin.document_id,pin.source_sha256)
        self.assertEqual(_take(self.db,link,pin)[0],'HOLD_T118_LEGACY_READ_ACL')
        self.assertIsNotNone(real_core.get_document(self.db,'ACT-01',record['id']))
        self.assertEqual(real_core.readiness()['release'],'NO_GO')

    def test_004_real_upload_to_t140_t142_still_denied(self):
        record=real_core.upload(self.db,'ACT-02','source.txt',BLOB.decode('utf-8'))
        case=PipelineTests('test_001_match_still_not_wired')
        case.setUp()
        try:
            case.db=self.db
            case.link=replace(case.link,local_document_id=record['id'])
            case.bridge=OfflineT118EvidenceBridge(self.db,case.evidence,case.policy)
            out=case.evaluate()
            self.assertTrue(out['t118_source_snapshot_matches'])
            self.assertEqual(len(out['local_receipt_head']),64)
            self.assertEqual(real_core.get_document(self.db,'ACT-02',record['id'])['status'],
                             'PENDING_DEV_SCAN')
            self.assertEqual(real_core.readiness()['release'],'NO_GO')
        finally:
            case.doCleanups()

    def test_005_real_http_api_returns_local_only_marker(self):
        from boai import http_services, auth
        from http.server import ThreadingHTTPServer
        from threading import Thread
        from urllib.request import Request, urlopen
        import json
        db_path=self.db.execute('PRAGMA database_list').fetchone()[2]
        key='T143_TEST_SECRET_ONLY__nonproduction__0123456789abcdef'
        service=ThreadingHTTPServer(('127.0.0.1',0),
                 http_services._factory_api(db_path,key))
        self.addCleanup(service.server_close)
        thread=Thread(target=service.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(lambda: (service.shutdown(),thread.join(timeout=3)))
        # For test tokens, authentication uses the current wall clock.
        token=auth.mint('ACT-02',key)
        url='http://127.0.0.1:'+str(service.server_port)+'/v1/documents'
        response=urlopen(Request(url,headers={'Authorization':'Bearer '+token}),timeout=4)
        try:
            payload=json.loads(response.read())
            self.assertEqual(response.status,200)
            self.assertIn('documents',payload)
        finally:
            response.close()
        self.assertEqual(real_core.readiness()['release'],'NO_GO')

    def test_003_real_local_job_change_detected(self):
        record=real_core.upload(self.db,'ACT-02','source.txt',BLOB.decode('utf-8'))
        claim=real_core.claim_job(self.db,now=int(NOW))
        self.assertEqual(claim['doc_id'],record['id'])
        from boai.offline_t118_bridge import _take
        pin,_=case_baseline()
        link=LocalDocumentLink(record['id'],1,'ACT-02',1,'DOC-'+pin.document_id,pin.source_sha256)
        self.assertEqual(_take(self.db,link,pin)[0],'HOLD_T118_JOB_CHANGED')
        self.assertEqual(real_core.readiness()['release'],'NO_GO')


if __name__ == '__main__':
    unittest.main()

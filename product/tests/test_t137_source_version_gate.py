"""T137 synthetic cross-layer evidence identity and immutable version binding.

No Azure identity, actual Defender evidence, external audit signatures or release.
"""
import copy
from dataclasses import replace
import hashlib
import json
import unittest

from boai.source_version_gate import (CasePin, reconcile_case, _fingerprint,
    RESULT_TAG, TIME_TAG)
from test_t133_origin_gate import baseline as origin_baseline, NOW
from test_t136_blob_tag_rights_audit import HCL

BLOB = b'T137 deterministic origin bytes. Restricted to synthetic source only.'
SHA = hashlib.sha256(BLOB).hexdigest()
VER = '2026-11-27T00:55:00.0000000Z'
SCAN = '2026-11-27T00:59:00Z'
EVENT_TIME = '2026-11-27T01:00:00Z'
EVENT_ID = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
ETAG = '"0xABCDEF0123456789"'
TAGS = {RESULT_TAG: 'No threats found',TIME_TAG:SCAN}


def baseline():
    origin, t132, log = origin_baseline()
    pin = CasePin(
        source_case_id='source001', dispatch_case_id='dispatch001',
        document_id='doc001', outbox_id='out001', partition_key='dept001',
        account=origin.account, container=origin.container, blob_id=origin.blob_id,
        blob_etag=ETAG, blob_version_id=VER,source_sha256=SHA,source_size=len(BLOB),
        document_cosmos_etag='"d001"', outbox_cosmos_etag='"o001"',
        event_id=EVENT_ID,message_id='message001',correlation_id=origin.correlation_id,
        scan_finished_utc=SCAN,tag_fingerprint=_fingerprint(TAGS),
        topic_id=origin.topic_resource_id,defender_resource_id=origin.defender_resource_id,
        subscription_id=origin.subscription_id,workspace_id=origin.workspace_id)
    event = {'id':EVENT_ID,'eventType':'Microsoft.Security.MalwareScanningResult',
        'dataVersion':'1.0','metadataVersion':'1','topic':pin.topic_id,
        'subject':f'storageAccounts/{pin.account}/containers/{pin.container}/blobs/{pin.blob_id}',
        'eventTime':EVENT_TIME,'data':{
            'blobUri':pin.blob_uri,'eTag':ETAG,'correlationId':pin.correlation_id,
            'scanFinishedTimeUtc':SCAN,'scanResultType':'No threats found',
            'scanResultDetails':{'sha256':SHA,'malwareNamesFound':[]}}}
    raw=json.dumps(event,sort_keys=True).encode()
    head={'uri':pin.blob_uri,'etag':ETAG,'version_id':VER,'size':len(BLOB)}
    snapshot = {
        'source_bytes':BLOB,'blob_bytes':BLOB,
        'head_before':copy.deepcopy(head),'head_after':copy.deepcopy(head),
        'document':{'id':pin.document_id,'partitionKey':pin.partition_key,
            'blobId':pin.blob_id,'blobVersionId':VER,'contentSha256':SHA,
            'status':'PENDING_SCAN','_etag':pin.document_cosmos_etag},
        'outbox':{'id':pin.outbox_id,'documentId':pin.document_id,
            'partitionKey':pin.partition_key,'blobId':pin.blob_id,'blobVersionId':VER,
            'contentSha256':SHA,'status':'DISPATCHED','dispatchedMessageId':pin.outbox_id,
            '_etag':pin.outbox_cosmos_etag},
        'event_json':raw,
        'inbox':{'case_id':pin.dispatch_case_id,'event_id':pin.event_id,
            'message_id':pin.message_id,'event_sha256':hashlib.sha256(raw).hexdigest(),
            'classification':'NO_THREATS_CANDIDATE','state':'SETTLED_EVIDENCE_UNATTESTED',
            'content_sha256':SHA,'blob_version_id':VER},
        'tags_before':{'version_id':VER,'tags':copy.deepcopy(TAGS)},
        'tags_after':{'version_id':VER,'tags':copy.deepcopy(TAGS)},
        't132':dict(t132),
        'monitor':{'state':'CORROBORATED_UNATTESTED','publisher_attested':False,
                   'defender_verified_clean':False,'document_release_authorized':False,
                   'document_state':'PENDING_SCAN'},
        'log_rows':[log],
    }
    return pin, snapshot


def mutate_event(snapshot, path, value):
    data=json.loads(snapshot['event_json'])
    target=data
    for key in path[:-1]: target=target[key]
    target[path[-1]]=value
    snapshot['event_json']=json.dumps(data).encode()
    # Recompute local broker digest to isolate event binding checks, not journal mismatch.
    snapshot['inbox']['event_sha256']=hashlib.sha256(snapshot['event_json']).hexdigest()


def drop_event(snapshot,path):
    data=json.loads(snapshot['event_json']); target=data
    for key in path[:-1]: target=target[key]
    del target[path[-1]]
    snapshot['event_json']=json.dumps(data).encode()
    snapshot['inbox']['event_sha256']=hashlib.sha256(snapshot['event_json']).hexdigest()


class VersionGateTests(unittest.TestCase):
    def setUp(self):
        self.pin,self.snap=baseline();self.hcl=HCL;self.now=NOW

    def result(self, state):
        r=reconcile_case(self.pin,self.snap,now=self.now,current_quarantine_hcl=self.hcl)
        self.assertEqual(r['state'],state,r)
        for k in ('publisher_attested','defender_verified_clean','document_release_authorized',
                  'tags_immutable','etag_proves_tag_integrity','azure_environment_verified'):
            self.assertIs(r[k],False)
        self.assertEqual(r['document_state'],'PENDING_SCAN')
        self.assertEqual(r['evidence_scope'],'SYNTHETIC_UNTRUSTED_SNAPSHOTS')
        return r

    def test_001_consistent_evidence_does_not_close_design(self):
        self.assertTrue(self.result('EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD')['case_evidence_consistent'])

    def test_002_design_risk_always_preserved(self):
        self.assertEqual(self.result('EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD')['design_review'],
                         'HOLD_DESIGN_CONTENT_WRITER')

    def test_003_etag_cannot_authenticate_mutable_tags(self):
        self.assertFalse(self.result('EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD')['etag_proves_tag_integrity'])

    def test_004_mutation_of_tags_with_unchanged_etag_is_held(self):
        self.snap['tags_after']['tags'][RESULT_TAG]='Malicious'
        self.result('HOLD_TAGS')

    def test_005_replaced_original_source_is_held(self):
        self.snap['source_bytes']=b'Malicious rewrite'
        self.result('HOLD_SOURCE')

    def test_006_replaced_blob_bytes_are_held(self):
        self.snap['blob_bytes']=b'Malicious rewrite'
        self.result('HOLD_BLOB_CONTENT')

    def test_007_no_version_id_is_held(self):
        self.snap['head_after']['version_id']=None
        self.result('HOLD_BLOB_VERSION')

    def test_008_document_without_version_schema_is_held(self):
        del self.snap['document']['blobVersionId']
        self.result('HOLD_DOCUMENT')

    def test_009_outbox_without_version_schema_is_held(self):
        del self.snap['outbox']['blobVersionId']
        self.result('HOLD_OUTBOX')

    def test_010_event_has_no_version_id_and_cannot_attest_one(self):
        self.assertNotIn('blobVersionId',json.loads(self.snap['event_json'])['data'])
        self.result('EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD')

    def test_011_older_event_replay_is_held(self):
        self.now += 172800
        self.result('HOLD_EVENT_TIME')

    def test_012_unknown_terraform_design_cannot_be_approved(self):
        self.hcl=''
        r=self.result('HOLD_DESIGN_UNVERIFIED');self.assertTrue(r['case_evidence_consistent'])

    def test_013_no_pin(self):
        self.pin=None;self.result('HOLD_POLICY')

    def test_014_missing_snapshot(self):
        self.snap=None;self.result('HOLD_SNAPSHOT')

    def test_015_log_claim_not_a_signature(self):
        self.assertFalse(self.result('EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD')['publisher_attested'])

    def test_016_nonfinite_now(self):
        self.now=float('nan');self.result('HOLD_CLOCK')

    def test_017_boolean_clock_invalid(self):
        self.now=True;self.result('HOLD_CLOCK')

    def test_018_source_length_pinned(self):
        with self.assertRaises(ValueError):replace(self.pin, source_size=0)

    def test_019_scan_must_follow_version(self):
        with self.assertRaises(ValueError):replace(self.pin, blob_version_id='2026-11-27T01:05:00Z')

    def test_020_reject_unpinned_unsafe_blob_path(self):
        with self.assertRaises(ValueError):replace(self.pin,blob_id='../../secrets')

    def test_021_missing_pin_hash(self):
        with self.assertRaises(ValueError):replace(self.pin,source_sha256='wrong')

    def test_022_no_event_uuid(self):
        with self.assertRaises(ValueError):replace(self.pin,event_id='not-a-uuid')

    def test_023_source_pin_hash_substituted(self):
        self.pin=replace(self.pin,source_sha256='c'*64)
        self.result('HOLD_SOURCE')

    def test_024_tag_pin_changed(self):
        self.pin=replace(self.pin,tag_fingerprint='f'*64)
        self.result('HOLD_TAGS')

    def test_025_unapproved_scan_result(self):
        mutate_event(self.snap,('data','scanResultType'),'Malicious')
        self.result('HOLD_EVENT')

    def test_026_tag_changed_same_version_and_etag(self):
        self.snap['tags_after']['tags'][TIME_TAG]='2026-11-27T00:58:00Z'
        self.result('HOLD_TAGS')

    def test_027_monitor_claims_verification_is_rejected(self):
        self.snap['monitor']['publisher_attested']=True
        self.result('HOLD_MONITOR')

    def test_028_t132_claims_release_is_rejected(self):
        self.snap['t132']['document_release_authorized']=True
        self.result('HOLD_T132')

    def test_029_document_already_released_is_rejected(self):
        self.snap['document']['status']='PUBLISHED'
        self.result('HOLD_DOCUMENT')

    def test_030_outbox_not_dispatched(self):
        self.snap['outbox']['status']='SCAN_REQUESTED'
        self.result('HOLD_OUTBOX')


# Independent mutation cases. Each is a separately discovered unittest case,
# not repeated count inflation using subTest loops.
_MUTATIONS = [
    ('source_empty','source_bytes',b'','HOLD_SOURCE'),
    ('source_longer','source_bytes',BLOB+b'!','HOLD_SOURCE'),
    ('source_different','source_bytes',b'c'*len(BLOB),'HOLD_SOURCE'),
    ('source_none','source_bytes',None,'HOLD_SOURCE'),
    ('source_text','source_bytes',BLOB.decode(),'HOLD_SOURCE'),
    ('blob_none','blob_bytes',None,'HOLD_BLOB_CONTENT'),
    ('blob_other','blob_bytes',b'x'*len(BLOB),'HOLD_BLOB_CONTENT'),
    ('blob_empty','blob_bytes',b'','HOLD_BLOB_CONTENT'),
    ('head_before_etag','head_before.etag','"0x1234567890abcdef"','HOLD_BLOB_VERSION'),
    ('head_after_etag','head_after.etag','"0x1234567890abcdef"','HOLD_BLOB_VERSION'),
    ('head_before_version','head_before.version_id','2026-11-27T00:56:00Z','HOLD_BLOB_VERSION'),
    ('head_after_version','head_after.version_id','2026-11-27T00:56:00Z','HOLD_BLOB_VERSION'),
    ('head_before_uri','head_before.uri','https://evil.example/other','HOLD_BLOB_VERSION'),
    ('head_after_uri','head_after.uri','https://evil.example/other','HOLD_BLOB_VERSION'),
    ('head_before_size','head_before.size',3,'HOLD_BLOB_VERSION'),
    ('head_after_size','head_after.size',3,'HOLD_BLOB_VERSION'),
    ('head_before_missing_size','head_before.size',None,'HOLD_BLOB_VERSION'),
    ('head_after_missing_etag','head_after.etag',None,'HOLD_BLOB_VERSION'),
    ('document_id','document.id','doc999','HOLD_DOCUMENT'),
    ('document_partition','document.partitionKey','otherDept','HOLD_DOCUMENT'),
    ('document_blob','document.blobId','otherBlob','HOLD_DOCUMENT'),
    ('document_version','document.blobVersionId','2026-11-27T00:56:00Z','HOLD_DOCUMENT'),
    ('document_sha','document.contentSha256','a'*64,'HOLD_DOCUMENT'),
    ('document_etag','document._etag','"different"','HOLD_DOCUMENT'),
    ('outbox_id','outbox.id','differentOutbox','HOLD_OUTBOX'),
    ('outbox_document','outbox.documentId','differentDoc','HOLD_OUTBOX'),
    ('outbox_partition','outbox.partitionKey','otherDept','HOLD_OUTBOX'),
    ('outbox_blob','outbox.blobId','otherBlob','HOLD_OUTBOX'),
    ('outbox_version','outbox.blobVersionId','2026-11-27T00:56:00Z','HOLD_OUTBOX'),
    ('outbox_sha','outbox.contentSha256','b'*64,'HOLD_OUTBOX'),
    ('outbox_etag','outbox._etag','"other"','HOLD_OUTBOX'),
    ('outbox_dispatched_message','outbox.dispatchedMessageId','wrong','HOLD_OUTBOX'),
    ('inbox_case','inbox.case_id','wrong','HOLD_INBOX'),
    ('inbox_event','inbox.event_id','ffffffff-ffff-4fff-8fff-ffffffffffff','HOLD_INBOX'),
    ('inbox_message','inbox.message_id','wrong','HOLD_INBOX'),
    ('inbox_digest','inbox.event_sha256','f'*64,'HOLD_INBOX'),
    ('inbox_classification','inbox.classification','MALICIOUS_CANDIDATE','HOLD_INBOX'),
    ('inbox_settlement','inbox.state','SETTLEMENT_INTENT','HOLD_INBOX'),
    ('inbox_sha','inbox.content_sha256','b'*64,'HOLD_INBOX'),
    ('inbox_version','inbox.blob_version_id','2026-11-27T00:56:00Z','HOLD_INBOX'),
    ('tag_first_version','tags_before.version_id','2026-11-27T00:56:00Z','HOLD_TAGS'),
    ('tag_second_version','tags_after.version_id','2026-11-27T00:56:00Z','HOLD_TAGS'),
    ('tag_first_malicious','tags_before.tags.'+RESULT_TAG,'Malicious','HOLD_TAGS'),
    ('tag_second_error','tags_after.tags.'+RESULT_TAG,'Error','HOLD_TAGS'),
    ('tag_first_time','tags_before.tags.'+TIME_TAG,'2026-11-27T00:57:00Z','HOLD_TAGS'),
    ('tag_second_time','tags_after.tags.'+TIME_TAG,'2026-11-27T00:57:00Z','HOLD_TAGS'),
    ('t132_wrong_state','t132.state','HOLD_CONFLICT','HOLD_T132'),
    ('t132_wrong_doc_state','t132.document_state','RELEASED','HOLD_T132'),
    ('t132_claim_attested','t132.publisher_attested',True,'HOLD_T132'),
    ('monitor_wrong_state','monitor.state','HOLD_MONITOR_HTTP','HOLD_MONITOR'),
    ('monitor_release','monitor.document_release_authorized',True,'HOLD_MONITOR'),
    ('monitor_clean','monitor.defender_verified_clean',True,'HOLD_MONITOR'),
    ('monitor_doc_state','monitor.document_state','RELEASED','HOLD_MONITOR'),
    ('log_no_rows','log_rows',[],'HOLD_LOG'),
    ('log_duplicate','log_rows',None,'HOLD_LOG'),
    ('log_correl','log_rows.0.CorrelationId','wrong','HOLD_LOG'),
    ('log_wrong_blob','log_rows.0.ScannedObjectUri','https://evil.example/file','HOLD_LOG'),
    ('log_wrong_etag','log_rows.0.ScannedObjectEtag','0x1234567890abcdef','HOLD_LOG'),
    ('log_malicious','log_rows.0.ScanResultType','Malicious','HOLD_LOG'),
    ('log_wrong_tenant','log_rows.0.TenantId','11111111-1111-4111-8111-111111111111','HOLD_LOG'),
]


def _apply_change(root, path, value):
    parts=path.split('.')
    if len(parts)==1:
        root[parts[0]]=value
        return
    x=root
    for part in parts[:-1]:
        x=x[int(part)] if part.isdecimal() and isinstance(x,list) else x[part]
    x[parts[-1]]=value


def _make_mutation(name,field,value,expected):
    def testcase(self):
        if name=='log_duplicate':
            self.snap['log_rows'].append(copy.deepcopy(self.snap['log_rows'][0]))
        else:
            _apply_change(self.snap,field,value)
        self.result(expected)
    testcase.__name__='test_mutation_'+name
    return testcase

for name,field,value,expected in _MUTATIONS:
    setattr(VersionGateTests,'test_mutation_'+name,_make_mutation(name,field,value,expected))

_EVENT_MUTATIONS = [
    ('id',('id',),'ffffffff-ffff-4fff-8fff-ffffffffffff','HOLD_EVENT'),
    ('type',('eventType',),'Fake.Scanner','HOLD_EVENT'),
    ('schema',('dataVersion',),'2.0','HOLD_EVENT'),
    ('metadata',('metadataVersion',),'2','HOLD_EVENT'),
    ('topic',('topic',),'/subscriptions/fake','HOLD_EVENT'),
    ('subject',('subject',),'storageAccounts/other/blobs/other','HOLD_EVENT'),
    ('bloburi',('data','blobUri'),'https://evil.example/file','HOLD_EVENT'),
    ('etag',('data','eTag'),'0x1234567890abcdef','HOLD_EVENT'),
    ('correlation',('data','correlationId'),'wrong','HOLD_EVENT'),
    ('scan_time',('data','scanFinishedTimeUtc'),'2026-11-27T00:57:00Z','HOLD_EVENT'),
    ('result',('data','scanResultType'),'Error','HOLD_EVENT'),
    ('malware',('data','scanResultDetails','malwareNamesFound'),['Trojan'],'HOLD_EVENT'),
    ('sourcehash',('data','scanResultDetails','sha256'),'b'*64,'HOLD_EVENT'),
    ('future',('eventTime',),'2026-11-27T01:10:00Z','HOLD_EVENT_TIME'),
    ('negative_delta',('eventTime',),'2026-11-27T00:55:00Z','HOLD_EVENT_TIME'),
    ('missing_bloburi',('data','blobUri'),None,'HOLD_EVENT'),
]


def _event_test(name,path,value,expected):
    def testcase(self):
        if name=='missing_bloburi':drop_event(self.snap,path)
        else:mutate_event(self.snap,path,value)
        self.result(expected)
    testcase.__name__='test_event_'+name
    return testcase

for name,path,value,expected in _EVENT_MUTATIONS:
    setattr(VersionGateTests,'test_event_'+name,_event_test(name,path,value,expected))


if __name__=='__main__':
    unittest.main()

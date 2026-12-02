"""T132 synthetic independently queried Blob tag evidence (NO REAL AZURE)."""
from __future__ import annotations

import copy
from pathlib import Path
import sqlite3
import stat
import tempfile
import unittest
from xml.sax.saxutils import escape

from boai.azure_rest import AzureRest, ManagedIdentity, ProtocolBlocked, Response
from boai.scan_tag_gate import IndependentScanTagGate, parse_tag_xml, RESULT_TAG, TIME_TAG
import test_t131_scan_results as fixture
NOW = fixture.NOW


def xml_tags(tags):
    return ('<Tags><TagSet>'+''.join('<Tag><Key>'+escape(k)+'</Key><Value>'+escape(v)+'</Value></Tag>'
             for k,v in tags.items())+'</TagSet></Tags>').encode('utf-8')

class FakeIdentity(ManagedIdentity):
    def token(self, service):
        if service != 'blob': raise AssertionError('unexpected token audience')
        return 'synthetic-blob-identity-token'

class FakeTags:
    def __init__(self):
        self.tags={RESULT_TAG:'No threats found',TIME_TAG:'2026-11-27T00:59:00Z'}
        self.raw=None
        self.status=200
        self.calls=[]
        self.host='https://blobacct1.blob.core.windows.net/quarantine/file0001?comp=tags'
    def __call__(self,method,url,headers,body):
        self.calls.append((method,url,headers,body))
        assert headers.get('Authorization') == 'Bearer synthetic-blob-identity-token'
        return Response(self.status,{},self.raw if self.raw is not None else xml_tags(self.tags))


class TagGateTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture.ScanInboxTests('test_002_qualified_clean_event_remains_unattested')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.bus=self.fixture.bus
        self.fake=FakeTags()
        self.rest=AzureRest(FakeIdentity(),transport=self.fake)
        self.path=self.fixture.root/'tags.sqlite'
        self.gate=IndependentScanTagGate(self.path,inbox=self.fixture.inbox,rest=self.rest,now=lambda:NOW)

    def ready(self):
        x=self.fixture.run_event()
        self.assertEqual(x['state'],'EVIDENCE_SAVED_BROKER_SETTLED_UNATTESTED')

    def expect(self, code, callback):
        with self.assertRaises(ProtocolBlocked) as e: callback()
        self.assertEqual(str(e.exception),code)

    def test_001_no_event_is_hold(self):
        self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_INBOX_NOT_SETTLED')
    def test_002_matching_tag_is_still_unattested(self):
        self.ready(); r=self.gate.evaluate('dispatch01')
        self.assertEqual(r['state'],'MATCHED_UNATTESTED');self.assertFalse(r['publisher_attested'])
    def test_003_matching_tag_never_releases(self):
        self.ready();r=self.gate.evaluate('dispatch01')
        self.assertFalse(r['document_release_authorized']);self.assertFalse(r['defender_verified_clean'])
        self.assertEqual(self.fixture.cosmos.records['doc0001']['status'],'PENDING_SCAN')
    def test_004_only_one_tag_read(self):
        self.ready();self.gate.evaluate('dispatch01');self.assertEqual(len(self.fake.calls),1)
    def test_005_tag_read_uses_correct_url(self):
        self.ready();self.gate.evaluate('dispatch01');self.assertEqual(self.fake.calls[0][1],self.fake.host)
    def test_006_tag_read_is_get(self):
        self.ready();self.gate.evaluate('dispatch01');self.assertEqual(self.fake.calls[0][0],'GET')
    def test_007_no_sas_or_auth_override(self):
        self.ready();self.gate.evaluate('dispatch01')
        headers=self.fake.calls[0][2];self.assertEqual(headers['Authorization'],'Bearer synthetic-blob-identity-token')
        self.assertNotIn('sig=',self.fake.calls[0][1]);self.assertIsNone(self.fake.calls[0][3])
    def test_008_no_existing_tag_status(self):
        self.assertEqual(self.gate.status('dispatch01')['state'],'NO_INDEPENDENT_TAG_EVIDENCE')
    def test_009_existing_status_reports_no_release(self):
        self.ready();self.gate.evaluate('dispatch01');r=self.gate.status('dispatch01')
        self.assertEqual(r['state'],'MATCHED_UNATTESTED');self.assertFalse(r['document_release_authorized'])
    def test_010_duplicate_identical_is_idempotent(self):
        self.ready();self.gate.evaluate('dispatch01');r=self.gate.evaluate('dispatch01')
        self.assertEqual(r['reason'],'IDENTICAL_OBSERVATION_ALREADY_RECORDED')
    def test_011_conflicting_tag_after_record_not_overwritten(self):
        self.ready();self.gate.evaluate('dispatch01');self.fake.tags[RESULT_TAG]='Malicious'
        self.expect('T132_EVIDENCE_CONFLICT_NO_OVERWRITE',lambda:self.gate.evaluate('dispatch01'))
    def test_012_journal_has_0600_permissions(self):
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o600)
    def test_013_lock_has_0600_permissions(self):
        self.assertEqual(stat.S_IMODE(self.gate.lock_path.stat().st_mode),0o600)
    def test_014_closed_source_case_fails(self):
        self.ready();self.expect('T132_CASE_ID_INVALID',lambda:self.gate.evaluate('../outside'))
    def test_015_no_arbitrary_case(self):
        self.assertEqual(self.gate.evaluate('othercase1')['state'],'HOLD_INBOX_NOT_SETTLED')
    def test_016_no_tagger_defender_proof(self):
        self.ready();r=self.gate.evaluate('dispatch01');self.assertFalse(r['publisher_attested'])
    def test_017_raw_event_never_saved_to_new_journal(self):
        self.ready();self.gate.evaluate('dispatch01');raw=self.path.read_bytes()
        self.assertNotIn(b'Microsoft.Security.MalwareScanningResult',raw)
    def test_018_tags_xml_has_no_raw_contents_in_db(self):
        self.ready();self.gate.evaluate('dispatch01');self.assertNotIn(b'Malware scanning scan result',self.path.read_bytes())
    def test_019_malicious_tag_blocks(self):
        self.ready();self.fake.tags[RESULT_TAG]='Malicious';self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_MALICIOUS')
    def test_020_error_tag_blocks(self):
        self.ready();self.fake.tags[RESULT_TAG]='Error';self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_SCAN_ERROR')
    def test_021_not_scanned_blocks(self):
        self.ready();self.fake.tags[RESULT_TAG]='Not scanned';self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_NOT_SCANNED')
    def test_022_not_scanned_caps_blocks(self):
        self.ready();self.fake.tags[RESULT_TAG]='Not Scanned';self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_NOT_SCANNED')
    def test_023_unknown_scan_tag_blocks(self):
        self.ready();self.fake.tags[RESULT_TAG]='CLEAN';self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_NO_RESULT')
    def test_024_missing_result_blocks(self):
        self.ready();del self.fake.tags[RESULT_TAG];self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_NO_RESULT')
    def test_025_missing_time_blocks(self):
        self.ready();del self.fake.tags[TIME_TAG];self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_NO_RESULT')
    def test_026_expired_scan_tag_blocks(self):
        self.ready();self.fake.tags[TIME_TAG]='2020-01-01T00:00:00Z';self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_INVALID_TIME')
    def test_027_future_scan_tag_blocks(self):
        self.ready();self.fake.tags[TIME_TAG]='2026-11-30T00:00:00Z';self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_INVALID_TIME')
    def test_028_non_utc_scan_tag_blocks(self):
        self.ready();self.fake.tags[TIME_TAG]='2026-11-27T00:59:00+00:00';self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_INVALID_TIME')
    def test_029_invalid_date_scan_tag_blocks(self):
        self.ready();self.fake.tags[TIME_TAG]='2026-99-27T00:59:00Z';self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_INVALID_TIME')
    def test_030_failed_tag_get_is_not_clean(self):
        self.ready();self.fake.status=403;self.expect('REMOTE_HTTP_REJECTED',lambda:self.gate.evaluate('dispatch01'))
    def test_031_failed_tags_http_404_is_not_clean(self):
        self.ready();self.fake.status=404;self.expect('REMOTE_HTTP_REJECTED',lambda:self.gate.evaluate('dispatch01'))
    def test_032_wrong_success_status_is_not_clean(self):
        self.ready();self.fake.status=204;self.expect('T132_TAG_READ_NOT_SUCCESSFUL',lambda:self.gate.evaluate('dispatch01'))
    def test_033_etag_changed_during_read_blocks(self):
        self.ready()
        original=self.fixture.blob._head;counter=[0]
        def different(blob):
            counter[0]+=1
            return original(blob) if counter[0]<3 else Response(200,{'ETag':'"0x999999999"'},b'')
        self.fixture.blob._head=different
        self.expect('T132_BLOB_CHANGED_DURING_READ',lambda:self.gate.evaluate('dispatch01'))
    def test_034_blob_head_unavailable_blocks(self):
        self.ready();self.fixture.blob.visible=False
        self.expect('SAGA_BLOB_NOT_VISIBLE',lambda:self.gate.evaluate('dispatch01'))
    def test_035_conflicting_cosmos_document_blocks(self):
        self.ready();self.fixture.cosmos.records['doc0001']['status']='RELEASED'
        self.expect('DISPATCH_DOCUMENT_STATUS_UNKNOWN',lambda:self.gate.evaluate('dispatch01'))
    def test_036_changed_local_blob_bytes_block(self):
        self.ready();self.fixture.blob.corrupt=True
        self.expect('BLOB_READBACK_HASH_MISMATCH',lambda:self.gate.evaluate('dispatch01'))
    def test_037_no_auto_delivery_or_cosmos_writes(self):
        self.ready();posts=self.fixture.cosmos.posts; sent=self.fixture.jobs.posts
        self.gate.evaluate('dispatch01')
        self.assertEqual(self.fixture.cosmos.posts,posts);self.assertEqual(self.fixture.jobs.posts,sent)
    def test_038_open_existing_journal_is_stable(self):
        self.ready();self.gate.evaluate('dispatch01')
        another=IndependentScanTagGate(self.path,inbox=self.fixture.inbox,rest=self.rest,now=lambda:NOW)
        self.assertEqual(another.status('dispatch01')['state'],'MATCHED_UNATTESTED')
    def test_039_document_never_becomes_clean(self):
        self.ready();self.gate.evaluate('dispatch01')
        self.assertEqual(self.fixture.cosmos.records['doc0001']['status'],'PENDING_SCAN')
    def test_040_journal_tampering_denied(self):
        self.ready();self.gate.evaluate('dispatch01')
        with sqlite3.connect(self.path) as conn:conn.execute('UPDATE tag_review SET state="PUBLISHED"')
        self.expect('T132_JOURNAL_TAMPERED',lambda:self.gate.status('dispatch01'))
    def test_041_db_file_mode_change_denied(self):
        self.ready();self.path.chmod(0o644)
        self.expect('T132_JOURNAL_UNSAFE',lambda:self.gate.evaluate('dispatch01'))
    def test_042_journal_symlink_denied(self):
        self.ready()
        link=self.fixture.root/'alias.sqlite';link.symlink_to(self.path)
        self.expect('T132_JOURNAL_PATH_INVALID',lambda:IndependentScanTagGate(link,inbox=self.fixture.inbox,rest=self.rest))
    def test_043_journal_relative_path_denied(self):
        self.expect('T132_JOURNAL_PATH_INVALID',lambda:IndependentScanTagGate('relative.db',inbox=self.fixture.inbox,rest=self.rest))
    def test_044_own_inbox_database_collision_denied(self):
        self.expect('T132_JOURNAL_PATH_INVALID',lambda:IndependentScanTagGate(self.fixture.inbox.path,inbox=self.fixture.inbox,rest=self.rest))
    def test_045_invalid_rest_dependency_denied(self):
        self.expect('T132_DEPENDENCY_INVALID',lambda:IndependentScanTagGate(self.fixture.root/'other.sqlite',inbox=self.fixture.inbox,rest=object()))
    def test_046_input_wrong_case_type_denied(self):
        self.expect('T132_CASE_ID_INVALID',lambda:self.gate.evaluate(None))
    def test_047_status_invalid_case_denied(self):
        self.expect('T132_CASE_ID_INVALID',lambda:self.gate.status('../'))
    def test_048_empty_tagset_blocks(self):
        self.ready();self.fake.tags={};self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_NO_RESULT')
    def test_049_scan_tag_conflict_after_clean_record_denied(self):
        self.ready();self.gate.evaluate('dispatch01');self.fake.tags[TIME_TAG]='2026-11-27T00:58:00Z'
        self.expect('T132_EVIDENCE_CONFLICT_NO_OVERWRITE',lambda:self.gate.evaluate('dispatch01'))
    def test_050_inbox_not_broker_settled_denied(self):
        self.fixture.run_ready();self.bus.fail='after';self.fixture.inbox.receive_once('dispatch01')
        self.assertEqual(self.gate.evaluate('dispatch01')['state'],'HOLD_INBOX_NOT_SETTLED')


class TagParserTests(unittest.TestCase):
    def blocked(self,code,raw):
        with self.assertRaises(ProtocolBlocked) as error:parse_tag_xml(raw)
        self.assertEqual(str(error.exception),code)
    def test_051_valid_tags(self):self.assertEqual(parse_tag_xml(xml_tags({'A':'B'})),{'A':'B'})
    def test_052_duplicate_keys_denied(self):self.blocked('T132_TAG_DUPLICATE_OR_OVERSIZE',xml_tags({'x':'1'}) .replace(b'</TagSet>',b'<Tag><Key>x</Key><Value>2</Value></Tag></TagSet>'))
    def test_053_invalid_xml_denied(self):self.blocked('T132_TAG_XML_MALFORMED',b'<Tags><TagSet>')
    def test_054_dtd_denied(self):self.blocked('T132_TAG_XML_DIRECTIVE',b'<!DOCTYPE foo><Tags><TagSet/></Tags>')
    def test_055_entity_denied(self):self.blocked('T132_TAG_XML_DIRECTIVE',b'<!ENTITY p "x"><Tags><TagSet/></Tags>')
    def test_056_pi_denied(self):self.blocked('T132_TAG_XML_DIRECTIVE',b'<?bad test?><Tags><TagSet/></Tags>')
    def test_057_namespace_denied(self):self.blocked('T132_TAG_SCHEMA',b'<Tags xmlns="foo"><TagSet/></Tags>')
    def test_058_wrong_root_denied(self):self.blocked('T132_TAG_SCHEMA',b'<Other><TagSet/></Other>')
    def test_059_wrong_key_layout_denied(self):self.blocked('T132_TAG_SCHEMA',b'<Tags><TagSet><Tag><Value>x</Value><Key>y</Key></Tag></TagSet></Tags>')
    def test_060_extra_elements_denied(self):self.blocked('T132_TAG_SCHEMA',b'<Tags><TagSet><Tag><Key>a</Key><Value>b</Value><Extra/></Tag></TagSet></Tags>')
    def test_061_empty_body_denied(self):self.blocked('T132_TAG_BODY_SIZE',b'')
    def test_062_oversized_body_denied(self):self.blocked('T132_TAG_BODY_SIZE',b'X'*16385)
    def test_063_wrong_type_denied(self):self.blocked('T132_TAG_BODY_SIZE','<Tags/>')
    def test_064_nested_values_denied(self):self.blocked('T132_TAG_SCHEMA',b'<Tags><TagSet><Tag><Key>a</Key><Value><X/></Value></Tag></TagSet></Tags>')
    def test_065_duplicate_tag_elements_denied(self):self.blocked('T132_TAG_DUPLICATE_OR_OVERSIZE',b'<Tags><TagSet><Tag><Key>a</Key><Value>1</Value></Tag><Tag><Key>a</Key><Value>2</Value></Tag></TagSet></Tags>')

    def test_066_valid_azure_xml_declaration(self):
        self.assertEqual(parse_tag_xml(b'<?xml version="1.0" encoding="utf-8"?><Tags><TagSet><Tag><Key>A</Key><Value>B</Value></Tag></TagSet></Tags>'),{'A':'B'})

if __name__=='__main__':unittest.main()

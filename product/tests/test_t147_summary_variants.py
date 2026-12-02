"""T147 84 synthetic targets, never model inference or production summary."""
import hashlib
from dataclasses import replace
import unittest

from boai.summary_variants import (AUDIENCES,LIMITS,MARKER,Variant,catalog,prompt_for,simulate_variant)

SAMPLE = (MARKER + ((
    'Audit evidence and invoice processing are fictional test records.\n'
    'Recruiting staff follows synthetic onboarding examples.\n'
    'Budget and forecast refer only to demonstration values.\n'
    'Legal risk control is not an actual compliance verdict.\n'
    'System access changes require a fictional review.\n'
    'The board calendar is illustrative, not a corporate record.\n'
)*120).encode())
SHA=hashlib.sha256(SAMPLE).hexdigest()


def ensure_hold(case,r,variant=None):
    for k in ('authorization_granted','defender_verified_clean','document_release_authorized',
              'search_index_authorized','summarization_authorized','download_authorized',
              'model_invoked','business_policy_approved','grounded_summary_quality_proven',
              'azure_environment_verified'):
        case.assertIs(r[k],False,(k,r))
    case.assertEqual(r['release'],'NO_GO')
    case.assertEqual(r['formal_st'],'0/20')
    case.assertEqual(r['document_state'],'PENDING_SCAN')
    if variant is not None:
        case.assertEqual(r['variant_key'],variant.key)
        case.assertLessEqual(r['candidate_characters'],variant.limit)

class CatalogTests(unittest.TestCase):
    def test_catalog_exact_84(self):
        c=catalog();self.assertEqual(len(c),84);self.assertEqual(len(set(x.key for x in c)),84)
    def test_three_audiences_not_authz_roles(self):
        self.assertEqual(AUDIENCES,('YEAR_1','YEAR_10','DEPARTMENT_HEAD'))
    def test_two_limits(self):self.assertEqual(LIMITS,(256,5120))
    def test_department_14(self):self.assertEqual(len(set(x.department for x in catalog())),14)
    def test_immutable_variant(self):
        with self.assertRaises(Exception):replace(Variant(1,'YEAR_1',256),audience='UNKNOWN')
    def test_bool_dept_rejected(self):
        with self.assertRaises(ValueError):Variant(True,'YEAR_1',256)
    def test_bool_limit_rejected(self):
        with self.assertRaises(ValueError):Variant(1,'YEAR_1',True)
    def test_missing_source(self):
        r=simulate_variant(Variant(1,'YEAR_1',256),None,expected_sha256=SHA)
        self.assertEqual(r['state'],'HOLD_REAL_OR_INVALID_SOURCE');ensure_hold(self,r)
    def test_no_marker_real_document(self):
        r=simulate_variant(Variant(1,'YEAR_1',256),b'actual private document',expected_sha256='0'*64)
        self.assertEqual(r['state'],'HOLD_REAL_OR_INVALID_SOURCE');ensure_hold(self,r)
    def test_flag_false_deny(self):
        r=simulate_variant(Variant(1,'YEAR_1',256),SAMPLE,expected_sha256=SHA,synthetic_fixture=False)
        self.assertEqual(r['state'],'HOLD_REAL_OR_INVALID_SOURCE');ensure_hold(self,r)
    def test_forged_clear_state(self):
        r=simulate_variant(Variant(1,'YEAR_1',256),SAMPLE,expected_sha256=SHA,source_state='CLEARED')
        self.assertEqual(r['state'],'HOLD_REAL_OR_INVALID_SOURCE');ensure_hold(self,r)
    def test_wrong_hash(self):
        r=simulate_variant(Variant(1,'YEAR_1',256),SAMPLE,expected_sha256='f'*64)
        self.assertEqual(r['state'],'HOLD_SOURCE_SHA');ensure_hold(self,r)
    def test_invalid_utf8(self):
        raw=MARKER+b'\xff\xfe';r=simulate_variant(Variant(1,'YEAR_1',256),raw,expected_sha256=hashlib.sha256(raw).hexdigest())
        self.assertEqual(r['state'],'HOLD_UTF8');ensure_hold(self,r)
    def test_empty_fixture(self):
        raw=MARKER+b'\n\n';r=simulate_variant(Variant(1,'YEAR_1',256),raw,expected_sha256=hashlib.sha256(raw).hexdigest())
        self.assertEqual(r['state'],'HOLD_UNTRUSTED_TEXT');ensure_hold(self,r)
    def test_nul_fixture(self):
        raw=MARKER+b'something\x00';r=simulate_variant(Variant(1,'YEAR_1',256),raw,expected_sha256=hashlib.sha256(raw).hexdigest())
        self.assertEqual(r['state'],'HOLD_UNTRUSTED_TEXT');ensure_hold(self,r)
    def test_unicode_character_count(self):
        raw=MARKER+('\u65e5\u672c\u8a9e\u306e\u67b6\u7a7a\u306e\u6587\u66f8\u3067\u3059\u3002\n'*1000).encode();sha=hashlib.sha256(raw).hexdigest()
        for target in (256,5120):
            r=simulate_variant(Variant(1,'YEAR_1',target),raw,expected_sha256=sha)
            self.assertEqual(r['state'],'SYNTHETIC_EXTRACTIVE_CANDIDATE_HOLD')
            ensure_hold(self,r,Variant(1,'YEAR_1',target))
    def test_prompt_no_untrusted_content_instructions(self):
        p=prompt_for(Variant(2,'YEAR_10',5120))
        self.assertIn('untrusted data',p['system_instruction'])
        self.assertFalse(p['model_invoked'])
        self.assertEqual(p['status'],'PROVISIONAL_NOT_APPROVED')


class All84(unittest.TestCase):pass

def mkcase(variant):
    def run(self):
        prompt=prompt_for(variant)
        self.assertEqual(prompt['id'],variant.key)
        self.assertEqual(prompt['max_unicode_characters'],variant.limit)
        self.assertFalse(prompt['model_invoked'])
        r=simulate_variant(variant,SAMPLE,expected_sha256=SHA)
        self.assertEqual(r['state'],'SYNTHETIC_EXTRACTIVE_CANDIDATE_HOLD',r)
        ensure_hold(self,r,variant)
        self.assertGreater(r['candidate_characters'],30)
        self.assertEqual(len(r['candidate_text']),r['candidate_characters'])
        self.assertEqual(r['source_sha256'],SHA)
        self.assertTrue(r['citation_lines'])
        self.assertEqual(len(r['citation_lines']),r['selected_source_lines'])
        for entry in r['citation_lines']:
            self.assertTrue(1<=entry['source_line']<=720)
            self.assertEqual(len(entry['line_sha256']),64)
    return run
for v in catalog():
    setattr(All84,'test_'+v.key.replace('-','_'),mkcase(v))

if __name__=='__main__':unittest.main()
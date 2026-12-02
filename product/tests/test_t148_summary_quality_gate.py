"""T148 synthetic rule fidelity checks. No model inference or real data."""
import copy
import hashlib
import unittest
from dataclasses import replace

from boai.summary_variants import MARKER,Variant,catalog,simulate_variant
from boai.summary_quality_gate import review,generate_and_review,exercise_synthetic_matrix

TEXT=(
    'Recruiting staff must not publish the synthetic financial audit evidence.\n'
    'Budget forecast 123 is an invented fixture, not an approved cost projection.\n'
    'Legal risk control does not authorize the document for production.\n'
    'The board calendar is a synthetic test and requires review.\n'
    'System access and incident handling are examples only.\n'
    'The workflow process evidence is not valid for actual audit.\n'
)*40
RAW=MARKER+TEXT.encode()
SHA=hashlib.sha256(RAW).hexdigest()
V=Variant(1,'YEAR_1',5120)
BASE=simulate_variant(V,RAW,expected_sha256=SHA)
PASS='SYNTHETIC_REFERENCE_FIDELITY_HOLD'

def safe(case, value):
    case.assertEqual(value['release'],'NO_GO')
    case.assertEqual(value['document_state'],'PENDING_SCAN')
    case.assertEqual(value['formal_st'],'0/20')
    for key in ('authorization_granted','defender_verified_clean','summarization_authorized',
                'document_release_authorized','download_authorized','azure_environment_verified',
                'real_document_input_processed','business_policy_approved'):
        case.assertIs(value[key],False,key)
    case.assertEqual(value['real_data_leakage_rate'],'NOT_MEASURED')
    case.assertEqual(value['model_hallucination_rate'],'NOT_MEASURED')
    case.assertNotIn('candidate_text',value)

class QualityCore(unittest.TestCase):
    def probe(self,candidate=None,*,variant=V,raw=RAW,pin=SHA):
        r=review(variant,raw,copy.deepcopy(BASE) if candidate is None else candidate,pinned_sha256=pin)
        safe(self,r)
        return r

    def test_001_exact_fidelity_held_release(self):
        self.assertEqual(self.probe()['state'],PASS)
    def test_002_preflight_safe(self):
        r=generate_and_review(V,RAW,pinned_sha256=SHA);safe(self,r);self.assertEqual(r['state'],PASS)
    def test_003_catalog_matrix_summary(self):
        d=exercise_synthetic_matrix(RAW,pinned_sha256=SHA)
        self.assertEqual(d['tested_synthetic_variants'],84)
        self.assertEqual(d['reference_fidelity_checks_passed'],84)
        self.assertTrue(d['all_84_synthetic_fidelity_checks_passed'])
        self.assertEqual(d['production_release'],'NO_GO')
    def test_004_not_actual_accuracy_rate(self):
        self.assertEqual(self.probe()['real_model_accuracy'],'NOT_MEASURED')
    def test_005_real_document_rejected(self):
        r=generate_and_review(V,b'personally identifiable document',pinned_sha256='0'*64)
        safe(self,r);self.assertEqual(r['state'],'HOLD_SOURCE_NOT_SYNTHETIC')
    def test_006_detects_canary_before_simulation(self):
        raw=RAW+b'\nT148_SENSITIVE_CANARY_ABCDEF12';r=generate_and_review(V,raw,pinned_sha256=hashlib.sha256(raw).hexdigest())
        safe(self,r);self.assertEqual(r['state'],'HOLD_SYNTHETIC_CANARY')
        self.assertNotIn('ABCDEF12',str(r))
    def test_007_canary_holds_even_with_forged_candidate(self):
        raw=RAW+b'\nT148_SENSITIVE_CANARY_ABCDEF12';r=self.probe(raw=raw,pin=hashlib.sha256(raw).hexdigest())
        self.assertEqual(r['state'],'HOLD_SYNTHETIC_CANARY')
    def test_008_sha_tamper(self):
        self.assertEqual(self.probe(pin='f'*64)['state'],'HOLD_SOURCE_PIN')
    def test_009_raw_type(self):
        self.assertEqual(self.probe(raw='not bytes')['state'],'HOLD_SOURCE_NOT_SYNTHETIC')
    def test_010_missing_marker(self):
        self.assertEqual(self.probe(raw=b'not synthetic')['state'],'HOLD_SOURCE_NOT_SYNTHETIC')
    def test_011_marker_only(self):
        self.assertEqual(self.probe(raw=MARKER)['state'],'HOLD_SOURCE_NOT_SYNTHETIC')
    def test_012_wrong_pin_type(self):
        self.assertEqual(self.probe(pin=123)['state'],'HOLD_SOURCE_PIN')
    def test_013_reject_uppercase_hash(self):
        self.assertEqual(self.probe(pin=SHA.upper())['state'],'HOLD_SOURCE_PIN')
    def test_014_utf8_invalid(self):
        bad=MARKER+b'\xff';self.assertEqual(self.probe(raw=bad,pin=hashlib.sha256(bad).hexdigest())['state'],'HOLD_UTF8')
    def test_015_null_byte(self):
        bad=MARKER+b'a\x00b';self.assertEqual(self.probe(raw=bad,pin=hashlib.sha256(bad).hexdigest())['state'],'HOLD_SOURCE_TEXT')
    def test_016_empty_text(self):
        bad=MARKER+b'\n\n';self.assertEqual(self.probe(raw=bad,pin=hashlib.sha256(bad).hexdigest())['state'],'HOLD_SOURCE_TEXT')
    def test_017_long_line(self):
        bad=MARKER+b'A'*20001;self.assertEqual(self.probe(raw=bad,pin=hashlib.sha256(bad).hexdigest())['state'],'HOLD_SOURCE_TEXT')
    def test_018_invalid_variant(self):
        self.assertEqual(self.probe(variant=None)['state'],'HOLD_VARIANT')
    def test_019_bad_schema_none(self):
        self.assertEqual(self.probe(candidate=None if False else {})['state'],'HOLD_CANDIDATE_SCHEMA')
    def test_020_extra_field_rejected(self):
        p=copy.deepcopy(BASE);p['authorized']=True
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CANDIDATE_SCHEMA')
    def test_021_deletion_field_rejected(self):
        p=copy.deepcopy(BASE);del p['citation_lines'];self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CANDIDATE_SCHEMA')
    def test_022_true_candidate_approval_rejected(self):
        p=copy.deepcopy(BASE);p['document_release_authorized']=True
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_ESCALATION_OR_SCOPE')
    def test_023_forged_pass_label_rejected(self):
        p=copy.deepcopy(BASE);p['state']='APPROVED'
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_ESCALATION_OR_SCOPE')
    def test_024_forged_document_state_rejected(self):
        p=copy.deepcopy(BASE);p['document_state']='CLEAN'
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_ESCALATION_OR_SCOPE')
    def test_025_wrong_variant(self):
        self.assertEqual(self.probe(variant=Variant(3,'YEAR_1',5120))['state'],'HOLD_ESCALATION_OR_SCOPE')
    def test_026_count_wrong(self):
        p=copy.deepcopy(BASE);p['candidate_characters']=1
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CANDIDATE_LENGTH_OR_PIN')
    def test_027_wrong_candidate_pin(self):
        p=copy.deepcopy(BASE);p['source_sha256']='0'*64
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CANDIDATE_LENGTH_OR_PIN')
    def test_028_unsupported_claim_word(self):
        p=copy.deepcopy(BASE);p['candidate_text']=p['candidate_text'].replace('must not publish','must now publish')
        p['candidate_characters']=len(p['candidate_text'])
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_UNSUPPORTED_OR_EDITED_CANDIDATE')
    def test_029_invented_number(self):
        p=copy.deepcopy(BASE);p['candidate_text']=p['candidate_text'].replace('123','987')
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_UNSUPPORTED_OR_EDITED_CANDIDATE')
    def test_030_source_order(self):
        p=copy.deepcopy(BASE);p['citation_lines']=list(reversed(p['citation_lines']))
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_UNSUPPORTED_OR_EDITED_CANDIDATE')
    def test_031_citation_line_hash_forged(self):
        p=copy.deepcopy(BASE);p['citation_lines'][0]['line_sha256']='f'*64
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CITATION_MISMATCH')
    def test_032_duplicate_source_line(self):
        p=copy.deepcopy(BASE);p['citation_lines'].append(p['citation_lines'][0]);p['selected_source_lines']+=1
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CITATION_SCHEMA')
    def test_033_citation_line_bool(self):
        p=copy.deepcopy(BASE);p['citation_lines'][0]['source_line']=True
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CITATION_SCHEMA')
    def test_034_citation_line_zero(self):
        p=copy.deepcopy(BASE);p['citation_lines'][0]['source_line']=0
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CITATION_SCHEMA')
    def test_035_unknown_extra_citation_key(self):
        p=copy.deepcopy(BASE);p['citation_lines'][0]['url']='https://malicious.example'
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CITATION_SCHEMA')
    def test_036_citation_length_error(self):
        p=copy.deepcopy(BASE);p['selected_source_lines']+=1
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CANDIDATE_LENGTH_OR_PIN')
    def test_037_citation_empty(self):
        p=copy.deepcopy(BASE);p['citation_lines']=[];p['selected_source_lines']=0
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CANDIDATE_LENGTH_OR_PIN')
    def test_038_source_line_out_of_range(self):
        p=copy.deepcopy(BASE);p['citation_lines'][0]['source_line']=1000
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_CITATION_SCHEMA')
    def test_039_forged_clean_scan(self):
        p=copy.deepcopy(BASE);p['defender_verified_clean']=True
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_ESCALATION_OR_SCOPE')
    def test_040_model_output_forged(self):
        p=copy.deepcopy(BASE);p['model_invoked']=True
        self.assertEqual(self.probe(candidate=p)['state'],'HOLD_ESCALATION_OR_SCOPE')

class All84(unittest.TestCase):pass

def make_one(v):
    def test(self):
        result=generate_and_review(v,RAW,pinned_sha256=SHA)
        safe(self,result)
        self.assertEqual(result['state'],PASS, v.key)
        self.assertTrue(result['exact_synthetic_reference_match'])
        self.assertLessEqual(result['checked_characters'],v.limit)
        self.assertGreater(result['checked_citations'],0)
    return test
for variant in catalog():
    setattr(All84,'test_84_'+variant.key.replace('-','_'),make_one(variant))

class MutationMatrix(unittest.TestCase):pass

# 10 denial flags × 2 values (true / nonboolean) and 14 arbitrary edits:
# independent functions so unittest actually counts them as distinct tests.
FLAGS=(
    'model_invoked', 'grounded_summary_quality_proven','business_policy_approved',
    'authorization_granted','defender_verified_clean','document_release_authorized',
    'search_index_authorized','summarization_authorized',
    'download_authorized','azure_environment_verified'
)
for flag in FLAGS:
    for label,forged in [('true',True),('string','false')]:
        def action(self, flag=flag, forged=forged):
            bad=copy.deepcopy(BASE);bad[flag]=forged
            r=review(V,RAW,bad,pinned_sha256=SHA)
            safe(self,r);self.assertEqual(r['state'],'HOLD_ESCALATION_OR_SCOPE')
        setattr(MutationMatrix,'test_flag_'+flag+'_'+label,action)
for index in range(14):
    def action(self,index=index):
        p=copy.deepcopy(BASE)
        old=p['candidate_text']
        if index%2:
            p['candidate_text']=old[:-1]+'X'
        else:
            p['candidate_text']=old[:10]+str(index//2)[-1]+old[11:]
        p['candidate_characters']=len(p['candidate_text'])
        r=review(V,RAW,p,pinned_sha256=SHA)
        safe(self,r)
        self.assertEqual(r['state'],'HOLD_UNSUPPORTED_OR_EDITED_CANDIDATE')
    setattr(MutationMatrix,'test_edit_'+str(index).zfill(2),action)
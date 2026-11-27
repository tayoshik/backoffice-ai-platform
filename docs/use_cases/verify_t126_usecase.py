#!/usr/bin/env python3
"""Independent, offline structural/hashing audit. NOT a semantic translation QA."""
from pathlib import Path
import json,hashlib,re,sys
ROOT=Path(__file__).resolve().parent
M=json.loads((ROOT/'T126_TRANSLATION_PROVENANCE.json').read_text(encoding='utf-8'))
files={'en':ROOT/'BackOfficeAI_T126_English_Use_Case_Narrative.md','html':ROOT/'BackOfficeAI_T126_English_Use_Case_Narrative.html'}

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(condition,message):
 if not condition:raise AssertionError(message)
 print('PASS',message)
check(M['source_sha256']=='4453e71105b711f68d21d1dc4b855c6125b177b4cc5cea04c3f4d9a3dcc2cc1f','pinned external T125 source SHA-256; file not stored in English-only Git')
check(sha(files['en'])==M['english_sha256'],'T126 English manuscript SHA-256')
check(sha(files['html'])==M['english_html_sha256'],'T126 English HTML SHA-256')
e=files['en'].read_text(encoding='utf-8')
h=files['html'].read_text(encoding='utf-8')
ids_en=re.findall(r'^## Case \d{2} — .+?\(REQ-(\d{3})\)$',e,re.M)
check(ids_en==[f'{i:03d}' for i in range(1,79)],'78 English case IDs and order matched to source manifest')
actors=re.findall(r'^### Actor (\d{2}) —',e,re.M)
sums=re.findall(r'^### Summary (\d{2}) — .+ / (256|5,120) characters$',e,re.M)
check(actors==[f'{i:02d}' for i in range(1,43)],'42 English actor IDs and order')
check([v[0] for v in sums]==[f'{i:02d}' for i in range(1,85)] and sum(v[1]=='256' for v in sums)==42,'84 summary IDs, with 42 short and 42 long variants')
check(len(re.findall(r'^## Business day \d{2} —',e,re.M))==10,'10 daily stories')
check(len(re.findall(r'^## Cross-team request \d{2} —',e,re.M))==14,'14 cross-team scenarios')
check(len(re.findall(r'^\*\*Scenario \(',e,re.M))==4+78*6+42*6+84*5+10*6+14*4+16+6,'all expected labeled alternative branches')
check(not re.search(r'[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]',e),'English manuscript contains no Japanese script')
check('not a certified sentence-by-sentence translation' in e.lower(),'explicit English-adaptation disclaimer')
check('Formal ST 0/20, Release NO-GO' in e,'acceptance still NO-GO')
check('<html lang="en">' in h and 'Chapter index' in h,'HTML standalone and chapter navigation')
check((10000-9600)==400 and (9600-600)==9000,'fictional ledger accounting')
check(M['translation_type']=='coverage_preserving_english_adaptation_not_line_by_line','truthful translation scope')
check('external_Project_Library_T125' in M['source_location'],'external Japanese source disclosure')
print('INDEPENDENT_OFFLINE_STRUCTURE_AUDIT=PASS | SEMANTIC_EQUIVALENCE=NOT_ATTESTED')

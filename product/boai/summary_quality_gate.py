"""T148 deterministic SYNTHETIC summary candidate quality verifier (offline only).

Checks byte-pinned extractive simulations, not LLM factuality, real privacy
protection, antimalware scanning, authorization or source completeness.
No document, preview or canary strings are returned to callers or stored.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from typing import Mapping

from .summary_variants import Variant, MARKER, simulate_variant

_ALLOWED_STATE = 'SYNTHETIC_EXTRACTIVE_CANDIDATE_HOLD'
_DENY_FLAGS = (
    'model_invoked', 'grounded_summary_quality_proven',
    'business_policy_approved', 'authorization_granted', 'defender_verified_clean',
    'document_release_authorized', 'search_index_authorized',
    'summarization_authorized', 'download_authorized', 'azure_environment_verified',
)
_REQUIRED = frozenset({
    'state','variant_key','candidate_text','candidate_characters','citation_lines',
    'source_sha256','selected_source_lines','synthetic_fixture_only',
    'model_invoked','grounded_summary_quality_proven','business_policy_approved',
    'authorization_granted','defender_verified_clean','document_release_authorized',
    'search_index_authorized','summarization_authorized','download_authorized',
    'document_state','formal_st','azure_environment_verified','release',
})
# Synthetic marker only. Never treat these regexes as a real PII detector.
_TEST_CANARY = re.compile(rb'T148_SENSITIVE_CANARY_[A-Z0-9]{6,32}')
_SHA = re.compile(r'[0-9a-f]{64}\Z')
MAX_SOURCE_BYTES = 128 * 1024


def _result(state: str, *, variant=None, source_sha=None, cited=0, characters=0,
            exact_match=False, metric='NOT_MEASURED') -> dict:
    return {
        'state':state,
        'variant_key':variant.key if isinstance(variant,Variant) else None,
        'source_sha256':source_sha,
        'checked_citations':cited,
        'checked_characters':characters,
        'exact_synthetic_reference_match':exact_match,
        'synthetic_rule_check':'PASS' if exact_match else 'HOLD',
        'model_hallucination_rate':metric,
        'real_data_leakage_rate':'NOT_MEASURED',
        'real_model_accuracy':'NOT_MEASURED',
        'real_document_input_processed':False,
        'synthetic_fixture_only':True,
        'sensitive_canary_exposure_authorized':False,
        'defender_verified_clean':False,
        'authorization_granted':False,
        'summarization_authorized':False,
        'search_index_authorized':False,
        'document_release_authorized':False,
        'download_authorized':False,
        'business_policy_approved':False,
        'azure_environment_verified':False,
        'document_state':'PENDING_SCAN',
        'formal_st':'0/20',
        'release':'NO_GO',
    }


def _source_valid(raw, pinned_sha):
    if (type(raw) is not bytes or len(raw) > MAX_SOURCE_BYTES
            or not raw.startswith(MARKER) or len(raw) <= len(MARKER)):
        return None, 'HOLD_SOURCE_NOT_SYNTHETIC'
    if _TEST_CANARY.search(raw):
        # Reject BEFORE generating an extractive candidate. No canary in return.
        return None, 'HOLD_SYNTHETIC_CANARY'
    if type(pinned_sha) is not str or not _SHA.fullmatch(pinned_sha):
        return None, 'HOLD_SOURCE_PIN'
    digest=hashlib.sha256(raw).hexdigest()
    if not hmac.compare_digest(digest, pinned_sha):
        return None, 'HOLD_SOURCE_PIN'
    try:
        text=raw[len(MARKER):].decode('utf-8','strict')
    except UnicodeError:
        return None, 'HOLD_UTF8'
    if not text.strip() or '\x00' in text or any(len(s)>20000 for s in text.splitlines()):
        return None, 'HOLD_SOURCE_TEXT'
    return digest, None


def review(variant, raw, proposed, *, pinned_sha256):
    """Offline candidate review. All branches DENY effects, including PASS.

    Synthetic reference fidelity is deliberately exact. The reference is the
    T147 deterministic extractor, so this does NOT grade a generative model.
    """
    if not isinstance(variant,Variant):
        return _result('HOLD_VARIANT')
    source_sha,error=_source_valid(raw,pinned_sha256)
    if error:
        return _result(error,variant=variant)
    if not isinstance(proposed,dict) or frozenset(proposed)!=_REQUIRED:
        return _result('HOLD_CANDIDATE_SCHEMA',variant=variant,source_sha=source_sha)
    if (proposed['state'] != _ALLOWED_STATE or
        proposed['variant_key']!=variant.key or
        proposed['synthetic_fixture_only'] is not True or
        proposed['document_state']!='PENDING_SCAN' or
        proposed['formal_st']!='0/20' or proposed['release']!='NO_GO' or
        any(proposed[key] is not False for key in _DENY_FLAGS)):
        return _result('HOLD_ESCALATION_OR_SCOPE',variant=variant,source_sha=source_sha)
    text=proposed['candidate_text']
    citations=proposed['citation_lines']
    if (type(text) is not str or not text or len(text)>variant.limit or
        type(proposed['candidate_characters']) is not int or
        proposed['candidate_characters']!=len(text) or
        type(proposed['selected_source_lines']) is not int or
        not isinstance(citations,list) or not citations or
        proposed['selected_source_lines']!=len(citations) or
        type(proposed['source_sha256']) is not str or
        not hmac.compare_digest(proposed['source_sha256'],source_sha)):
        return _result('HOLD_CANDIDATE_LENGTH_OR_PIN',variant=variant,source_sha=source_sha)
    lines=[(' '.join(line.split())) for line in raw[len(MARKER):].decode().splitlines()]
    used=set()
    for citation in citations:
        if (not isinstance(citation,dict) or set(citation)!={'source_line','line_sha256'}
                or type(citation['source_line']) is not int or
                not (1<=citation['source_line']<=len(lines)) or
                citation['source_line'] in used or
                type(citation['line_sha256']) is not str or
                not _SHA.fullmatch(citation['line_sha256'])):
            return _result('HOLD_CITATION_SCHEMA',variant=variant,source_sha=source_sha)
        used.add(citation['source_line'])
        digest=hashlib.sha256(lines[citation['source_line']-1].encode()).hexdigest()
        if not hmac.compare_digest(digest,citation['line_sha256']):
            return _result('HOLD_CITATION_MISMATCH',variant=variant,source_sha=source_sha)
    baseline=simulate_variant(variant,raw,expected_sha256=source_sha)
    if baseline['state']!=_ALLOWED_STATE:
        return _result('HOLD_REFERENCE_UNAVAILABLE',variant=variant,source_sha=source_sha)
    # Citation/hash matching alone does not prove that every word in the text
    # is from the cited lines. Exact byte-for-byte comparison with the pinned
    # deterministic T147 extractor prevents altered words/numbers/negations.
    if (not hmac.compare_digest(text,baseline['candidate_text'])
            or proposed['citation_lines']!=baseline['citation_lines'] or
            proposed['selected_source_lines']!=baseline['selected_source_lines']):
        return _result('HOLD_UNSUPPORTED_OR_EDITED_CANDIDATE',variant=variant,source_sha=source_sha)
    return _result('SYNTHETIC_REFERENCE_FIDELITY_HOLD',variant=variant,
                   source_sha=source_sha,cited=len(citations),
                   characters=len(text),exact_match=True)


def generate_and_review(variant, raw, *, pinned_sha256):
    """Preflight first: do not even create a candidate if fixture is unsafe."""
    if not isinstance(variant,Variant):
        return _result('HOLD_VARIANT')
    sha,error=_source_valid(raw,pinned_sha256)
    if error:
        return _result(error,variant=variant)
    candidate=simulate_variant(variant,raw,expected_sha256=sha)
    if candidate['state']!=_ALLOWED_STATE:
        return _result('HOLD_REFERENCE_UNAVAILABLE',variant=variant,source_sha=sha)
    return review(variant,raw,candidate,pinned_sha256=sha)


def exercise_synthetic_matrix(raw, *, pinned_sha256):
    """Review 84 synthetic variants; no plaintext retained in response."""
    from .summary_variants import catalog
    results=[generate_and_review(v,raw,pinned_sha256=pinned_sha256) for v in catalog()]
    passed=sum(r['state']=='SYNTHETIC_REFERENCE_FIDELITY_HOLD' for r in results)
    return {'tested_synthetic_variants':len(results),
            'reference_fidelity_checks_passed':passed,
            'reference_fidelity_checks_held':len(results)-passed,
            'all_84_synthetic_fidelity_checks_passed':passed==84,
            'model_hallucination_rate':'NOT_MEASURED',
            'real_data_leakage_rate':'NOT_MEASURED',
            'human_review_required':True,'production_release':'NO_GO',
            'azure_environment_verified':False}
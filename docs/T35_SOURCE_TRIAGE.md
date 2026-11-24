# T35 Offline Mock Source - Publication Triage

**Status:** Documentation-only Draft PR review; all T35 original source publication BLOCKED until security and rights approval. No source files or confidential values are included.

## Identity and verification

- Repo: tayoshik/backoffice-ai-platform (private at time of audit).
- T35 original ZIP SHA-256: 7bf4fe9690851cc125accac6fd4ca736666f2de6d73cfb598ffd609d8b3ddc48.
- User-provided WSL inventory: CRC PASS, 830 ZIP members, 26 of 26 required T35 paths present.
- User-provided WSL content-risk scan: 30 paths absent from the pinned GitHub tree; 799 other ZIP members unclassified.
- SHA256SUMS.txt is present but not verified as a T35 member-hash attestation. There is no submitted T36 independent scan.

## Pattern-scan triage (not publication approval)

| Category | Count | Interpretation |
|---|---:|---|
| Content-review candidates | 30 | Only a preliminary subset |
| Candidates requiring ordinary content review | 25 | Not automatically safe |
| Potential secret-assignment pattern | 5 | Manual security investigation required; not confirmed secrets |
| Japanese text pattern | 22 | Translation plus behavior re-verification needed |
| Confidentiality/context terminology flag | 6 | Compare with approved security policy |
| Synthetic-data verification flag | 3 | Fixtures need independent provenance review |
| Other ZIP members not classified by this scan | 799 | Entire set remains unapproved |

## Five pattern-flagged paths requiring manual inspection

| Path | Recorded flag |
|---|---|
| app/auth.html | POTENTIAL_SECRET_ASSIGNMENT |
| tests/test_auth_browser.py | POTENTIAL_SECRET_ASSIGNMENT |
| app/rbac.html | POTENTIAL_SECRET_ASSIGNMENT |
| app/confidentiality.html | POTENTIAL_SECRET_ASSIGNMENT |
| tests/test_confidentiality_browser.py | POTENTIAL_SECRET_ASSIGNMENT |

These paths are recorded only to direct private review; no flagged source lines or values are disclosed. An automated flag does not prove a real secret, and the absence of a flag does not prove safety.

## Required review order

1. Establish version provenance, ownership and rights to distribute.
2. Inspect the five flagged files privately, recording conclusions without reproducing any possible secret values.
3. Inventory and classify all 799 unclassified members, including generated evidence and user manuals.
4. Verify fixture provenance and SHA256SUMS.txt semantics; request separate T36 attestation if needed.
5. Translate eligible code, comments, fixtures and tests to English without changing expected outcomes, then rerun pinned tests.
6. Complete independent security review and two-person PR review before any source additions or merge.

## Explicit boundary

This document uses user-submitted metadata only. It does not include the raw source, original ZIP, member contents, logs, test identities or secrets. Publication state for raw source remains DO_NOT_PUSH.

# T126 English scenario publication — scope and limitations

## Publication target

Existing open **Draft PR #12** (`audit/t118-multiformat-bulk-20261127`) in `tayoshik/backoffice-ai-platform`, appended without overwriting product code or earlier PRs. The Japanese source stays outside this English-only repository.

## What this deliverable is

An **English editorial adaptation** of the complete T125 scenario inventory. It contains all 78 individually identifiable requirement cases with six alternative branches each, all 42 separately numbered actors (three roles per each of fourteen departments) with six branches each, all 84 summary-use cases (two proposed lengths per role) with five branches each, a ten-business-day fictional progress ledger, fourteen cross-team discussions, sixteen moments in one document's lifecycle, and a six-decision day-eleven scenario.

The English edition preserves the business meaning and unique identities/incident themes but reauthors and consolidates repeated narration. It is **NOT a verified sentence-by-sentence Japanese-to-English translation**. It does not certify that every sentence, nuance, quoted dialogue, or paragraph in the Japanese source has an exact English counterpart. Review against the retained source before using as a legal, contractual, or formally approved specification.

## Immutable Japanese source

- The complete original T125 source remains in the Project Library / conversation files (not in Git, to comply with the repository English-only content gate), verified locally with original SHA-256 `4453e71105b711f68d21d1dc4b855c6125b177b4cc5cea04c3f4d9a3dcc2cc1f`.
- The external original source had incomplete fragments in the appendix/provenance and closing editorial afterword; these are preserved as-is, not silently reconstructed or asserted to have been recovered. Their existence does not shorten the earlier 78/42/84 sections.
- English character and word counts are **manuscript length**, not evidence of translated sentence equivalence.

## Product status and acceptance

This is a **documentation-only** addition; production Web/API/Worker behavior is not modified. T118 is a Python standard-library **local-only** prototype with restricted TXT/MD/DOCX/XLSX text extraction, PDF and legacy Office *archive-only* intake, bounded ZIP validation, SQLite receipts/Worker, development identity and ACL. True enterprise malware scanning, real Entra SSO, genuine 84 AI summaries, Azure deployment and Cosmos document/outbox atomicity remain unimplemented or unverified. **Formal ST 0/20, release NO-GO.** Do not use editorial story outcomes as product test evidence.

## Consistency safeguards

1. Authorized read: the uploader and same-department manager; other same-department users require explicit per-document manager ACL; no cross-department private-original access.
2. Accepted documents != successfully extracted text != generated AI summaries != security acceptance.
3. 8 MiB local per-request limit != 2,000 ZIP-member limit != pending queue guard.
4. The 10,000/9,600/600/400 ledger is fictional, not a measured load test. It distinguishes 600 flagged items *inside* the 9,600 terminal items, and 400 still pending.
5. Verification checks source preservation and structural inventory, not human semantic equivalence.

## Files

- `BackOfficeAI_T126_English_Use_Case_Narrative.md` — English editorial manuscript.
- `BackOfficeAI_T126_English_Use_Case_Narrative.html` — static, standalone English reading copy.
- Original Japanese reference — outside this English-only repository, pinned to the T125 source SHA-256 in the manifest.
- `T126_TRANSLATION_PROVENANCE.json` — immutable hashes and inventory.
- `build_en.py` — stdlib-only deterministic English-edition generator. Optional `T126_JA_SOURCE=/path/to/T125.md` verifies the external original SHA-256.
- `verify_t126_usecase.py` — stdlib-only independent inventory, SHA-256, and structure checks.

Rebuild: `python3 docs/use_cases/build_en.py`.
Verify: `python3 docs/use_cases/verify_t126_usecase.py`.

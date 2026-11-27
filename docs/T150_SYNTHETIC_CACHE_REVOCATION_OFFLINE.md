# T150: Synthetic cross-surface cache invalidation and revocation evidence

**STATUS: TESTED OFFLINE ONLY; BUSINESS APPROVAL OPEN; T118/T149 RUNTIME WIRING OPEN; PRODUCTION NO_GO.**

## Goal and precise boundaries

Test that synthetic Web/API/Worker/Search/Summary/Tag/Delete/Download cached decision receipts cannot be replayed after an ACL change, actor disablement, document retirement, classification/source version change, or policy generation rotation. A policy *draft match* is **not authorization**. All T150 results explicitly carry `authorization_granted=false`, `document_release_authorized=false`, `summarization_authorized=false`, `search_index_authorized=false`, `defender_verified_clean=false`, `business_policy_approved=false`, and `release=NO_GO`.

T150 is a new **standalone SQLite metadata-only simulator**; it is not wired into T118 local HTTP endpoints, the actual T118 search/preview worker, T149's independent mock scheduler, Azure Search/Cache/Service Bus, Blob Tags, Entra, Defender, or any production system. It never invokes an effect executor and stores no document bytes, prompt, synthetic summary output, actual credentials, or scanned file. Its source sha is a *fixture hash*, not authenticated Blob provenance. The synthetic roster is 42 actor IDs across 14 departments; draft classifications are the three expressly unapproved T141 test labels. Business sign-off on REQ-073 is still OPEN.

## Durable local consistency experiment

`product/boai/cache_revocation_guard.py` uses a locally owned **0600** SQLite file. For each cached *denial-only receipt*, it binds `nonce, actor_id, document_id, surface, action, source_sha256, actor_epoch, document_version, acl_epoch, policy_epoch, issue_time, expiry_time` to a persisted row. Review obtains current policy and document state inside one `BEGIN IMMEDIATE`, rather than trusting cached permission bits. A 300-second synthetic expiry is also checked; the TTL is **not** permission to bypass invalidation.

- **ACL grant/revoke:** manager and same department required; exact document version and ACL epoch compare-and-swap; invalidate *all* surfaces' cache receipts for that document atomically with the revision bump and synthetic audit event.
- **Classification or source version change:** same compare-and-swap and entire-document invalidation, not only the read-only surface.
- **Identity disablement:** invalidate all receipts for that synthetic actor; cannot disable a different department's synthetic actor.
- **Policy rotation:** compare-and-swap global policy epoch and invalidate all receipts. It does NOT set any business policy to approved.
- **Document retirement:** invalidate document receipts and prevent new synthetic captures.
- **Crash/race safety:** failure before transaction commit rolls back state and invalidation together; committed tombstones survive restart; multiple local SQLite connections observe the same state. This does not establish multi-region or distributed cache consistency.
- **Scope mismatch / forged authority:** an unknown operation, cross-department actor, fabricated receipt or claimed approval is held. Even valid draft matches are only `DRAFT_MATCH_DENIED`.

T150 does **not** repair or claim repair the earlier T118/T142 enforcement gap. It is the design-and-test evidence for that later integration. T136's Blob Index Tag writer design HOLD, T140 chain anchoring limitations, T145 real public gate wiring and authentic scan attestation remain open.

## Regression tests, counts, and limitations

- 100 separately named `test_001`..`test_100` standard-library cases for epoch invalidation, stale-CAS, replay, revocation, policy rotation, expiration, documentation-only snapshots, file permissions, and crash/restart handling.
- 84 independently named synthetic T147/T148 quality evidence tests, one per configured summary variant.
- An additional **1,008 synthetic actor/classification/surface combinations** (42 × 3 × 8) are checked using `subTest` inside **ONE** named unit test above; these 1,008 assertions must NOT be added to the unittest method count.
- New T150: **184** counted unittest methods + the 1,008 combinations as an explicitly separate scenario metric.
- T147 (101) + T148 (158) + T149 (159) + T150 (184) = **602/602 local portable unit tests** (assuming this checked source version). No real model, Azure, real document, or physical-device UAT is covered.

All tests are synthetic. No measured LLM hallucination rate, real-world PII leakage rate, real Defender clean result, approved owner, live distributed invalidation latency, production cache integration or certified system/UAT result is implied.

## Verification

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t150_cache_revocation_guard.py' -q
python3 -m unittest discover -s tests -q
```

The T150 single-package WSL script verifies the T149 pinned source ZIP, CRC and per-file SHA-256. `--quick` independently re-extracts and reruns 602 standard-library tests twice; `--full` also executes the T149 inherited full chain. T148 `--full` and T149 `--quick` were separately confirmed on an isolated local user's WSL2 with 0 exit code; previous success evidence must not be inaccurately described as a newly rerun T150 full suite.

## Next engineering priority

T151: integrate approved, server-side policy and cache invalidation with actual T118 Web/API/Worker and job/work-item version stamps (after owner approval); add end-to-end device and fault injection tests when an authorized nonproduction environment is available. Do not grant production access while waiting.

**Formal Azure ST: 0/20. Document release state: PENDING_SCAN. Production: NO_GO.**

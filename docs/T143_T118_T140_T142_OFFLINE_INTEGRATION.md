# T143: T118 local SQLite / T140 evidence / T142 provisional ABAC integration

**Stage: offline integration reference ONLY. Production NO_GO.** Formal Azure ST 0/20; genuine Defender origin not verified, no authoritative classification policy, no Azure connection, no production Entra/identity attestation. `PENDING_SCAN` remains the canonical hold. The T118 legacy local mock state is literally `PENDING_DEV_SCAN` and must **never** be called a real scan.

## Scope and rationale

This new standalone reference module, `product/boai/offline_t118_bridge.py`, reads the actual published T118 SQLite table structures (`documents`, `actors`, `document_acl`, `jobs`) and cross-correlates a locally registered mock document with a pinned T137 `CasePin`. It calls the actual T140 `OfflineEvidenceChain.evaluate` and T142 `OfflineCrossSurfaceGuard.review`, which in turn reuse T135/T136 IAM/Blob-tag modeling and T137/T138/T139 evidence, replay and Fail-Closed components. T127-T132 are **not** directly exercised through real Azure REST protocols here; their outputs are represented only by deterministic T137/T140 synthetic fixtures.

The new module performs **read-only** operations against the T118 SQLite connection (`PRAGMA` and `SELECT`). T140 and T138 write only to **separate local** SQLite metadata/receipt databases. It does not invoke `core.upload` itself, alter T118 document state, settle Service Bus jobs, copy blobs, index, publish, summarize, delete, or grant access. Tests run actual `core.upload`, `core.set_document_acl`, `core.claim_job`, a loopback HTTP endpoint and SQLite schemas **in the complete GitHub checkout**. In the standalone portable archive these five real-T118 tests are explicitly reported as SKIPPED, because the original T118 program files are not redistributed by this handoff. Local SQLite fixtures are not described as actual HTTP integration.

The maximum healthy simulated result is `HOLD_T118_GATE_NOT_WIRED`. It may include a local T140 hash-chain head and a synthetic document/source SHA-256, but **never** a scanner signature or an access authorization. Every outcome guarantees `document_release_authorized=false`, `authorization_granted=false`, `search_index_authorized=false`, `broker_settlement_authorized=false`, `business_policy_approved=false`, `release=NO_GO`, and `t118_web_api_worker_intercepted=false`. No real incoming T118 API request is blocked by this new reference adapter: **the production integration gap remains OPEN**.

## Evidence mapping and failure handling

The `LocalDocumentLink` records the T118 UUID, owner/dept/version, a mock `DOC-*` ID, and frozen source SHA-256. It is *caller-supplied synthetic metadata*, not a signed authentic binding. Its content digest, length, owner and department are independently rechecked against the T118 database and T137 `CasePin`. The T118 table must contain a single unclaimed `QUEUED` job of the correct version and a sole owner `READ` ACL. Any additional T118 `READ` ACL is held, because its broad content capability cannot be mapped safely to T141's metadata-only provisional grant. The mock T142 owner/dept, ticket, session version/ACL epoch and policy decision are rechecked independently. Then T140 evaluates the synthetic scan-and-IAM evidence. An unchanged T118 snapshot is read again afterwards to identify ordinary mid-request changes (not distributed atomicity).

Failure cases held include missing or malformed schema, altered original bytes/hash, changed T118 status/version, disabled/forged synthetic actor, added/removed ACLs, missing/duplicated/claimed job, changed Blob version, forged safety claims, altered scan or Monitor evidence, T140/T142 exceptions, stale policy, an unknown surface/operation, and a local record change between reads. All ten synthetic effect interfaces explicitly discard their passed executor: the reference has **no effect dispatch path**. A local preview becoming non-null before inspection is also held.

**Known limitations:** The T118 legacy `core._visible`, HTTP handler and worker still use their original logic and have not been patched to call T143. A thread or external process can change the T118 database between the final readback and a separate business action, because there is no shared cross-store transaction or distributed CAS. T136's quarantine Blob content writer design risk and unapproved REQ-073 taxonomy persist. T137's new Blob Version ID fields are not migrated into T118/T129/T131 records. SHA-256 receipts are not externally signed. The test fixture only models per-document result matching; it does not prove actual T127-T132 REST idempotence across real Azure. Existing local mock content may be readable through the current T118 endpoints; the T143 observer does not prevent it.

## Traceability and test execution

- 14 departments x 2 uploader roles (REGISTRAR, DEPARTMENT_MANAGER) x 8 synthetic surfaces = 224 generated unit tests. The 42 synthetic actor roster is retained in test fixture tables.
- 60 named behavioral, failure-injection and compatibility tests.
- 5 additional tests in full GitHub checkout that call the actual existing `boai.core` methods and a loopback `boai.http_services` API. These five are **SKIPPED** when original T118 code is not present in the portable archive; the skip is not a PASS.
- New test discovery count: 289. Standalone: 284 tests executed, 5 skipped. With full product source available: 289 tests executed. Full portable regression totals 3,095 discovered, 3,090 executed and 5 skipped (including previous 2,806). The GitHub full product suite count should rise from 3,321 to 3,610 when all five actual-core tests pass; do not claim this until CI confirms it.

Full checkout:

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t143_offline_t118_bridge.py' -q
python3 -m unittest discover -s tests -q
```

All sources are English-only, Python stdlib, no Azure credentials and no deployments. Existing T133-T142 reference source is pinned, not replaced. The WSL2 distribution contains a self-contained T143 ZIP with its nested original T142 and earlier ZIPs. The offline verification runner must explicitly report five skipped actual-core tests, rather than silently counting them as passed.

## Remaining work and next rank

Priority 11 **PARTIAL**: exact local T118 SQLite schema and actual core/loopback HTTP behavior are now source-level cross-tested; mock evidence/ABAC is reconciled in an external hold-only bridge. Real Web/API/Worker runtime interception, Azure mock transport T127-T132 wiring, signed original/version custody and approved ABAC policies are not yet integrated. This cannot close the production or formal ST gates. Priority 12 is crash recovery, retry, deduplication and idempotency across the mock Web/API/Worker pipeline, following explicit runtime integration.

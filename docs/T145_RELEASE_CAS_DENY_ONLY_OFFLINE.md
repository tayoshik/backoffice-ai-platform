# T145: Deny-only publication, indexing, and summary CAS (offline reference)

**Scope:** local SQLite + Python stdlib; **no live Azure, Microsoft Defender authenticity, Entra identity, human business approval, document release, actual search indexing, model summary, or production promotion.** Formal ST `0/20`, document `PENDING_SCAN`, production `NO_GO`. Existing Draft PR #12 must remain unmerged pending review.

## Motivation and exact inherited baseline

T143's `OfflineT118EvidenceBridge` explicitly returns `HOLD_T118_GATE_NOT_WIRED`: it can compare actual T118 `PENDING_DEV_SCAN` rows to T137/T140/T142 synthetic evidence, but the actual Web/API/Worker routes do **not** call these mock authorization gates. T144 repaired two issues in `core.py` and `bulk.py`: exhausted head claims are retired without blocking the next eligible item, and late failure claims are fenced by their lease expiry. Neither T143 nor T144 establishes authenticated Defender clearance or true publication authorization. The existing T136 quarantine content-writer risk, T141 unapproved classification scheme, and the T137 version migration gaps remain OPEN.

## Deny-only compare-and-swap contract

The new `product/boai/publish_cas_gate.py` adds `OfflinePublishCASGate`, a **single-host, local** SQLite reference. An immutable synthetic `CasePin` is frozen with the SHA-256 of all identifying metadata, Blob Version ID, source SHA-256, caller-supplied receipt head, policy epoch, and ACL epoch. Registering a different pin under an existing case ID fails closed. Protected actions are `PUBLISH`, `SEARCH_INDEX`, `SUMMARIZE`, `COPY_PROCESSED`, `DOWNLOAD`, `BROKER_COMPLETE`, `MARK_SCAN_CLEAN`, and `TAG_WRITE`.

Each request must provide a unique bounded request ID and the exact current case revision. A `BEGIN IMMEDIATE` transaction and conditional `UPDATE ... WHERE revision=?` ensure that only one request can append a **held** intent at a particular revision; a loser returns `HOLD_CAS_CONFLICT`. An exact duplicate ID returns `HOLD_DUPLICATE_NO_EFFECT`, and same ID/different action is rejected as `HOLD_REQUEST_REUSE_CONFLICT`. `rotate_acl()` simulates monotonic ACL-epoch invalidation, also under CAS. All branches return `document_release_authorized=false`, `search_index_authorized=false`, `summarization_authorized=false`, `authorization_granted=false`, `publisher_attested=false`, document `PENDING_SCAN`, and `release=NO_GO`.

A plausible mock evidence dict may be stored as a **denied candidate**; it never grants permission. A claim that document release/authorization/publisher attestation is true is rejected as `HOLD_FORGED_OR_UNTRUSTED_OBSERVATION`. The `executor` parameter is never called. Fault injection `before_commit` rolls back the intent; `after_commit` raises an uncertain-result exception after durable commit, and a retry using the same request ID cannot append or execute a second effect. A missing or corrupted SQLite database, overly broad database permissions, symlink/hardlink, unrecognized action, changed pin/version/receipt, stale policy/ACL epoch, or stale CAS revision fail closed.

## Security limits and integration gap

- **A denied intent is not an authorized execution.** The SQLite CAS solves only local candidate receipt serialization and duplicate accounting. It does **not** implement a cross-service distributed transaction, Blob ETag CAS, Cosmos DB `_etag` CAS, broker settlement idempotency, indexing transactions, real HTTP middleware, or real Worker release logic.
- This reference does not itself call actual T143 `inspect()` to authenticate evidence. Caller-supplied `observation` remains untrusted even if it mimics a T143/T140 result; the verdict is always deny. T143 mock correlation and T140 receipt custody are separate prior test results, not proof of publisher identity.
- The local SQLite journal is not cryptographically tamper-proof and is not externally signed; the caller-supplied 64-character receipt hash is not an authenticated anchor. A sufficiently privileged local adversary can rewrite records. No release should be attempted on this basis.
- Existing T118 `core.py` may still expose **synthetic local previews**, which are explicitly *not* published documents, Azure scans, or true AI summaries. Its actual Web/API/Worker code is **not wired to T145**. The real application must implement server-side security checks and authenticated publisher evidence before any future release gate can be designed.
- No real classification approval (REQ-073), Defender scan attestation, Azure real environment test, or production deployment was performed. The final target remains OFFLINE-READY, not Production GO.

## Regression coverage

`product/tests/test_t145_publish_cas_gate.py` includes focused tests for durable duplicate request IDs, conflicting idempotency keys, concurrency races, ETag/version/SHA/receipt/policy substitution, ACL invalidation, pre/post-commit crash, database hardening, forged observations, and all eight protected actions across six failure patterns. Full GitHub checkout adds real T118 `core.py` readiness/source-state checks; portable ZIP explicitly skips them when the real source is absent. Every test uses synthetic inputs and no network.

Run in full repository checkout:

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t145_publish_cas_gate.py' -q
python3 -m unittest discover -s tests -q
```

## Next priority

T146: implement actual bounded parsing/extraction of supported file formats and verify that malicious/malformed documents cannot bypass scanning or disclosure checks. Do **not** treat the T145 reference as a production security component. Integrating real T118 routes with the fail-closed gates and resolving T136's writer permission should be handled before any production release decision.
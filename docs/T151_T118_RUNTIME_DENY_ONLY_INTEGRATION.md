# T151 — T118 runtime deny-only mode and SQLite cache-epoch integration

**Status: NEW PORTABLE REFERENCE TESTS PASS; REAL T118 GitHub COMMIT UPDATED; GITHUB RUNNER EXECUTION OPEN; AZURE ST 0/20; PRODUCTION NO_GO.**

## Source and scope

T151 extends the existing local T118 SQLite app, Web BFF/API and bulk Worker at `tayoshik/backoffice-ai-platform`, Draft PR #12. The new `boai.t151_runtime_guard` uses the exact SQLite tables `actors`, `documents`, and `document_acl`. It **does not** approve T141's provisional confidentiality taxonomy, T150 cached decisions, Microsoft Entra, Azure Defender, Azure Blob, Service Bus, Search, production SSO, or any document release.

`BOAI_T151_SECURITY_MODE=STRICT` causes all protected core/worker actions to return a local `423 T151_UNAPPROVED_AUTHORIZATION_HOLD`. Unknown or empty mode also fails closed. The unmodified T118 legacy **synthetic** demo remains the default `LOCAL_DEMO` to avoid breaking previous instructional tests; it is explicitly **not secure mode**, **not production**, and **not a release permission**. Operators wishing to exercise strict mode must opt into it explicitly. Do not promote the demo configuration to production. No preview, content or metadata is authorized for release even in strict mode.

## Actual wiring

- `core.initialize`: additive `t151_guard_epochs`, `t151_guard_config`, `t151_guard_receipts` tables, with no destructive schema migration.
- `core.upload`, `get_document`, `list_documents`, `set_document_acl`, `delete_document`, `audit_events`: all invoke the strict gate at entry. Local HTTP API handlers call these core functions, and Web BFF proxies through API.
- `core.claim_job`, `settle_job`, `fail_job`: strict mode blocks source Worker leases, writes and failures.
- `bulk._uploader`, `_batch`, `list_batches`, `claim_item`, `settle_item`, `fail_item`: strict mode blocks bulk creation, upload, batch metadata and ingestion Worker effects.
- `core.set_document_acl`: increment ACL epoch and discard cached HOLD receipts in the **same SQLite transaction** as the grant/revoke, before audit commit. `core.delete_document`: bump object epoch, mark the document guard retired and invalidate receipts in the same transaction.
- Receipts are non-authorizing snapshots only. `review` re-reads current actor/role/active flag, ACL hash, stored content hash and actual content SHA-256, document version and status, policy epoch, local guard epochs. No branch returns a permit. Unauthorized direct SQL mutations are at least detected on readback when possible; the sample schema has no triggers and is not a security boundary against a malicious DB administrator.
- The T150 simulated cache store is **not synchronized** with this new local T151 guard store. T151 adds an independent T118-attached cache epoch ledger; actual distributed cache invalidation and eventual consistency remain OPEN.

## Tests and truth conditions

- `product/tests/test_t151_runtime_guard.py` runs 33 new standard-library tests against **synthetic SQLite fixtures with the actual relevant T118 column names**. The test suite includes an assertion loop for 42 actors x 8 protected operations (336 subcases), but these are **not 336 independent unittest methods**. Tests include policy rotation, version/ACL/source mutation, content hash mismatch, rollback and commit, unknown mode, and permanent denial of synthetic effects.
- `product/tests/test_t151_real_t118_integration.py` adds **18 GitHub-only tests** importing the actual T118 core and bulk modules; strict mode blocking, demo backward compatibility, transactional ACL revocation, and rollback are asserted. These 18 are not included in the portable PASS count and remain **unverified until GitHub CI runs**.
- The T147–T151 portable regression runs 635 unittest tests with 0 skips from the T150 fixture tree plus T151 offline fixture suite. It **does not** execute T118's full HTTP/API/Worker code and cannot establish production system readiness.

## Outstanding blockers

1. The GitHub Actions infrastructure currently reports many workflows as `failure` before any job steps, without retrievable logs. Do not report CI PASS until successful jobs have actually run.
2. Legacy local demo continues to return previews and allows synthetic bulk uploads outside strict mode; it is not a production service. The strict configuration blocks these operations rather than implementing approved business-grant permissions.
3. Entra authentication, canonical REQ-073 approval, Defender real scan proof, T136 content writer least privilege, real Azure dependency chains, distributed token/Redis cache invalidation, all formal ST/UAT cases, and production gate remain OPEN.
4. Original T150 synthetic cache, T149 summary scheduler and T143 evidence bridge are not yet connected to this runtime guard for online workflows.

**Conservative final state:** `PENDING_SCAN`, `FORMAL_ST=0/20`, `PRODUCTION_RELEASE=NO_GO`, no actual business action authorized. T152 priority: tighten T118 direct/bulk ingestion and Web BFF paths under enforced strict deployment policy, and establish GitHub runner evidence or an offline full-source replay before claiming integrated tests complete.
# T142: Cross-surface provisional ABAC consistency and ACL revocation (offline only)

**Decision boundary: REQ-073 classification taxonomy and business-owner approval are still OPEN. Local T118 Web/API/Worker enforcement is NOT integrated. Real Azure ST 0/20; production NO_GO; documents PENDING_SCAN.**

## Source and priority

T142 addresses ranked priority 10, following T141 rank 9. The inherited Draft PR #12 baseline is `4d5a1326f9f2c5b0b66e07f778b8295414edf6b0`. The actual T118 `product/boai/core.py` holds 14 departments, synthetic `VIEWER`, `REGISTRAR`, `DEPARTMENT_MANAGER` roles (42 actor IDs), a simple `document_acl` READ table, and local-only document operations. It currently lacks an approved classification taxonomy, classification approval fields, server-wide ABAC revision/epoch checking, real Entra authentication and Defender release gates. In particular, T118 `core._visible` grants same-department managers read access without a confidentiality barrier. Those limits are not silently repaired or declared successful by this test harness.

T141 introduced **unapproved, synthetic** labels `T141_DRAFT_INTERNAL`, `T141_DRAFT_CONFIDENTIAL`, `T141_DRAFT_RESTRICTED`, for modeling only; it cannot grant any real access. It evaluates identity, document classification, operation, actor/ACL/document revision, `PENDING_SCAN` and business-approval state, and returns `POLICY_MATCH_DRAFT_ONLY` at most. T142 **calls T141's exact `decide` code** without modifying T141 or replacing it with another guessed policy.

## What is implemented

`product/boai/cross_surface_guard.py` contains `OfflineCrossSurfaceGuard`, a single-host SQLite **policy simulator**. It has no document content and never invokes an effect executor. Its eight closed, simulated entry-point names are:

1. `WEB`: metadata, content, upload, delete, ACL, download.
2. `API`: T141's operation vocabulary.
3. `WORKER`: content, summarize, tag view and tag edit.
4. `SEARCH`: search and metadata.
5. `SUMMARY`: summarization and content.
6. `TAG`: read and edit tags.
7. `DELETE`: delete only.
8. `DOWNLOAD`: download only.

A mock ticket is tied to one synthetic actor and document, a freshly stored 128-bit random nonce, actor epoch, document version, ACL epoch, policy generation and a five-minute validity window. It is an **offline fixture correlation token, not authentication**. Every review reads the latest actor, ACL, classification and document status from the SQLite database under `BEGIN IMMEDIATE`; cross-surface results do not rely on cached previous decisions. Wrong surface/operation combinations, stale epochs, forged token fields, inactive users, cross-department actors, expired tickets and retired documents are rejected. Any T141 draft match is transformed to `DRAFT_MATCH_DENIED`, **never ALLOW**.

The simulator implements explicit **test-only** operations to grant/revoke metadata ACLs, disable an actor, advance an actor epoch, update a draft classification (bumping document version and ACL epoch), advance policy generation, and retire a document. These operations update only the local **synthetic** SQLite database and do not alter T118 `core`, actual Web sessions, source documents, search indices, tag tables, Service Bus or Azure. ACL changes invalidate earlier tickets even when the permission is later re-granted. Persistent SQLite simulations show a revocation still holds after reopening the local store. Manager/owner and department checks remain the T141 draft exercise rather than a business-approved corporate rule.

`attempt_effect` deliberately never calls the supplied executor, even when the draft policy would otherwise match. `inspect_t118_classification_gap` reports `HOLD_T118_CLASSIFICATION_NOT_INTEGRATED` for the existing T118 schema, or `HOLD_BUSINESS_APPROVAL` when only plausible classification field *names* exist. Neither is interpreted as permission to release.

Every response carries `authorization_granted=false`, `business_policy_approved=false`, `classification_canonical=false`, `document_release_authorized=false`, `search_index_authorized=false`, `summarization_authorized=false`, `tags_write_authorized=false`, `delete_authorized=false`, `download_authorized=false`, `broker_settlement_authorized=false`, `publisher_attested=false`, `defender_verified_clean=false`, `document_state=PENDING_SCAN`, `release=NO_GO` and `t118_enforcement_integrated=false`.

## Tests and what counts mean

- **1,008** distinct synthetic input combinations = 42 actor IDs x 8 entry-point names x 3 unapproved draft classification labels.
- **106** individually named checks include stale ACLs across all eight pathways, refreshed and forged tickets, role/department controls, local actor deactivation, policy rotation, classification escalation, document retirement, expired time windows, SQLite persistence after restart, file symlink/permission/hardlink rejection, and effect executor non-invocation.
- **1,114** new T142 tests. In the portable offline chain, T133--T141 contribute **1,692** earlier tests for a cumulative **2,806** tests. These are synthetic test instances, not 2,806 real system/UAT requirements or security attestations.

Standalone commands:

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t142_cross_surface_guard.py' -q
python3 -m unittest discover -s tests -q
```

The GitHub CI also imports the existing repository `boai.core`, initializes its SQLite schema and verifies the absence of classification/approval fields and the unchanged T118 42-person roster. It checks the original T141 source Git blob remains unchanged. No Azure login, network calls, external packages, secrets, or production effects are required.

## Security and governance limitations

- These tickets and the synthetic admin operations **must not be used as real authentication or production authorization**. A caller with direct write access to the local database can change its records. There is no independent tamper-proof custodian, Entra identity or actual permission enforcement.
- SQLite transaction serialization only covers a **local simulation decision**. Because no business effect follows, it does **not** solve distributed TOCTOU, multihost revocation propagation, or live Web/Worker caching.
- Existing T118 Web/API/Worker routes, real tag/search/summary/delete endpoints and Azure adapters are **NOT** wired to T142. They need server-enforced ABAC at every path before any release claim.
- The T136 quarantine Blob writer design HOLD, T137 Version ID integration, T140 receipt custody and T141 REQ-073 approval remain open. No real scan result or document publication is authorized.

## Next priority: T143

Integrate the existing T118 local Web/API/Worker code with T127--T140 fake Azure REST/Cosmos/Blob/Service Bus/Defender protocol adapters, under an explicit no-production-release gate, while retaining T142's synthetic policy review boundaries. Avoid claims of actual Defender attestation or approved confidentiality policy.

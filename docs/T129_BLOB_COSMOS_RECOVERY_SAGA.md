# T129 — Durable Blob + Cosmos Document/Outbox Recovery Saga (Offline Protocol)

**Status:** Offline reference and synthetic fault injection only. **NOT wired to the T118 Web/API/Worker product.** Real Azure Blob Storage, Cosmos DB, Defender, Service Bus, Entra ID and formal acceptance testing have **not** been executed. Formal ST **0/20**, release **NO-GO**.

## 1. Purpose and what is actually implemented

The previous T128 adapter stages and commits a bounded Block Blob with full-content SHA-256 readback. T127 adds a same-logical-partition Cosmos DB NoSQL transactional batch creating a Document and an Outbox row together. Azure Blob Storage and Cosmos DB do **not** participate in one cross-service atomic transaction. T129 coordinates these adapters through a **durable local SQLite state machine** and uses non-mutating observations when an outcome is ambiguous.

Sources:
- Microsoft Cosmos transactional batch REST: https://learn.microsoft.com/en-us/rest/api/cosmos-db/transactional-batch
- Transactional Outbox guidance: https://learn.microsoft.com/en-us/azure/architecture/databases/guide/transactional-out-box-cosmos
- Get Block List for uncommitted/committed blocks: https://learn.microsoft.com/en-us/rest/api/storageservices/get-block-list

This is a local *reference design*, not an Azure-integrated product pipeline or a system-wide orphan sweeper.

## 2. Source-of-truth boundaries

| Component | Implemented in T129 | Not yet implemented |
|---|---|---|
| T128 Blob | Stage, resume, commit and readback SHA-256 | Running against a real Storage account, encryption-key and Defender validations |
| T127 Cosmos | One same-partition Create+Create batch; optional fixed-ID read for 404 observation | Real Cosmos execution, production consistency/retry strategy |
| T129 journal | SQLite durable REGISTERED/BLOB_IN_FLIGHT/BLOB_VERIFIED/COSMOS_ATTEMPTED/REVIEW_REQUIRED/COMMITTED_VERIFIED; local file-lock concurrency guard | Multi-instance lease, durable distributed coordinator, production-migrated database schema |
| T129 reconciliation | Revalidate **actual Blob bytes** and both Cosmos row identities, partition, hash, Blob identity and allowed states; no mutating reads | Global inventory reconciliation, live change-feed/outbox dispatch, operator approved cleanup |
| Malware scan | Initial Document always PENDING_SCAN; Outbox requests SCAN_REQUESTED | Verified clean event, scan quarantine release, scan trust chain |

The `COMMITTED_VERIFIED` local journal state says only that the synthetic protocol checked Blob and Cosmos records. It **does not** mean the payload is malware-free, accessible to users, or accepted into production.

## 3. Durable state progression and unknown outcomes

1. `register(case_id, plan, pk, document, outbox)` validates T128's plan and both T127 records, requiring exact `blobId`, `blobSize`, `uploadId`, `storageAccount`, `blobContainer`, `contentSha256` across **both** records. It writes a local immutable binding with a SHA-256 checksum and unique local claims for the Blob key and both Cosmos IDs.
2. `resume(case_id, source_path)` marks `BLOB_IN_FLIGHT` **before** calling `BlobBlockUpload.resume_upload`. The Blob adapter can reconstruct staged blocks by deterministic block IDs and verifies the committed bytes, not only HEAD metadata. It next persists `BLOB_VERIFIED`.
3. The Blob is read-verified again. Immediately **before** the Cosmos batch POST, T129 durably writes `COSMOS_ATTEMPTED`. That state is never rolled backward. A power loss between the journal write and the POST can result in a false-uncertain state; safety intentionally wins over progress.
4. On confirmed Cosmos batch success, two fixed-ID reads check **all expected fields** and allowed processing states, followed by Blob readback. Only then is the local state `COMMITTED_VERIFIED`.
5. A timeout, connection loss, 409/429, unexpectedly structured response or lost acknowledgment is **not** used to infer that the batch failed. On restart in `COSMOS_ATTEMPTED`, the only permitted operations are read-only Blob and Cosmos checks. T129 never performs a second Cosmos POST for that case.
6. If either item is not visible, mismatched, unexpectedly advanced or temporarily unavailable, return `MANUAL_REVIEW_OR_RECHECK`; do not delete any Blob or create a replacement event. This can deliberately leave a case waiting for human-led remediation even when the initial POST was never sent.
7. `inspect(case_id)` classifies a verified Blob with two non-visible Cosmos records as `BLOB_ONLY_ORPHAN_CANDIDATE_NOT_PROVEN`. A single 404 is an observation, **not proof** that a transaction did not commit or that deletion is safe. It returns `deletion_authorized: false` and performs no Delete calls.

## 4. Data binding contract

The Document record must have `{id, partitionKey, recordType: "Document", status: "PENDING_SCAN", contentSha256, blobId, blobSize, uploadId, storageAccount, blobContainer}`. The Outbox requires `{id, partitionKey, recordType: "Outbox", status: "PENDING_DISPATCH", eventType: "SCAN_REQUESTED", documentId, contentSha256, blobId, blobSize, uploadId, storageAccount, blobContainer}`. Both use precisely the same partition key and content hash. Cosmos must use the `document-outbox` container defined in `infra/terraform/workload/data_services.tf`, partition key `/partitionKey`.

The journal tracks IDs and metadata only; nevertheless names and hashes may be sensitive. The test journal is mode 0600; for production, use controlled storage, retention, backup and tamper-resistant evidence. The journal's stored SHA-256 is **not a MAC or signature** and does not protect against an administrator rewriting both the record and its hash.

## 5. Deterministic test commands

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t129_intake_saga.py' -v
python3 -m unittest discover -s tests -q
PYTHONPATH=. python3 - <<'PY'
from boai.azure_rest import azure_readiness
assert azure_readiness()['blob_cosmos_recovery_saga'] == 'OFFLINE_PROTOCOL_ONLY_NOT_CONNECTED'
assert azure_readiness()['release'] == 'NO_GO'
print('T129_OFFLINE_ONLY_NO_GO=PASS')
PY
```

Test cases include crash after remote commit, crash before POST, restart with the local journal, lost response, missing/partial pair, Blob tampering, unauthorized rebind, duplicate resource claim, symlink journal, file permissions, no auto DELETE, no auto second POST, 404 read-only compatibility and release guard. **These tests use synthetic fakes, not real cloud credentials.**

## 6. Remaining blockers (for T130+)

- Design and integrate a production-ready distributed journal/lease and case ownership across instances. This T129 SQLite journal is local-process evidence, not a shared Azure coordinator.
- Build event delivery by change feed/outbox -> Service Bus with idempotent MessageId, DLQ and retry; verify the scan-result chain before document release.
- Implement a complete Azure Blob inventory/list service plus retention-aware, explicitly approved compensation; never treat a single 404 as safe deletion evidence.
- Test Cosmos consistency/session behavior, deployed RBAC/Managed Identity, controlled network paths, live Blob readbacks and ETag changes.
- Wire the T118 browser/API/Worker product into the T128/T127 adapters. No such integration or deployment occurs in T129.
- Real execution/UAT across 42 actors and PC/iPhone/Android, and 20 signed acceptance gates. Formal ST remains **0/20**.

The code purposefully refuses to provide automatic cleanup, an exactly-once global delivery guarantee, or any proof of production readiness.

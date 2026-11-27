# T127 — Cosmos DB NoSQL atomic Document + Outbox REST protocol (offline)

**Status: NOT CONNECTED TO THE PRODUCT / NO LIVE AZURE / NO SIGNED ACCEPTANCE; RELEASE NO-GO.**

## Architecture and source binding

T126 GitHub Draft PR #12 (`audit/t118-multiformat-bulk-20261127`) is the existing base. The repository's Terraform workload declares a Cosmos DB NoSQL account, database `backoffice`, container `document-outbox`, and `/partitionKey` as the logical partition-key path. `product/boai/azure_rest.py` already contains the T116 managed-identity REST adapter but previously rejected any atomic Document + Outbox write. T127 only extends that adapter; **no Azure calls have been made** and the local SQLite pipeline remains unchanged.

The caller must first store an immutable, content-hashed source in the Blob quarantine container and establish a durable blob reference. That workflow is not yet implemented end-to-end. With an authenticated managed identity and the separately reviewed service permission, the intended Cosmos write uses **one POST to `/dbs/backoffice/colls/document-outbox/docs`** with:

- `x-ms-cosmos-is-batch-request: True`, `x-ms-cosmos-batch-atomic: True`
- `x-ms-documentdb-partitionkey: ["dept001"]`
- `Content-Type: application/json`, date, REST version, and an Azure AD authorization token for `https://cosmos.azure.com/`.
- Two `Create` operations, never `Upsert`: `Document` (initial status `PENDING_SCAN`), and `Outbox` (initial status `PENDING_DISPATCH`, event `SCAN_REQUESTED`).
- Both records carry `partitionKey`, an identical SHA-256 string of the source bytes, stable unique IDs, and `Outbox.documentId` referring to `Document.id`.

Only the documented NoSQL same-logical-partition atomic batch provides an all-or-none guarantee. This implementation **does not** use the November 2026 multi-partition distributed transactions preview. The Azure REST client retains its development bound of 128,000 bytes of request JSON (stricter than the service's 2 MB batch limit).

## Acknowledgment / retry / reconciliation

The adapter examines the response array, requiring exactly two operation results with numeric HTTP statusCode `201`. A top-level HTTP 200 or 207 **alone** is not accepted. A conflicting create, 429, timeout, unexpected JSON, or incomplete per-operation result is rejected; no automatic extra writes are made and no successful outbox dispatch is claimed. Cosmos DB can commit a write despite a client-side timeout, so an ambiguous outcome **must not** be treated as a confirmed failure or success.

`confirm_document_outbox()` is a read-only step for such ambiguous cases. It issues two point reads using fixed IDs and the same partition key and checks record types, source SHA-256, reference, event type and recognized states. It returns a narrowly scoped pair-presence result, **not an authorization decision, approved malware scan, or confirmation that a Service Bus message has been sent**. A missing/mismatched item fails closed. Product-level dispatch, persisted outbox scanning, ETag fencing, TTL, duplicate detection, 429 backoff and continuous replay are still future tasks.

The approved user ACL remains: uploader and same-department manager can read; other users in that department need manager-granted document-specific READ permission; no cross-department grants. The offline batch adapter does not authorize reads by itself, and nothing may be searchable or summarized before trusted Defender scan results and approved authorization checks.

## Test and inspection commands

```bash
cd product
python3 -m unittest discover -s tests -v
python3 -m unittest -v tests.test_t127_cosmos_atomic
```

All tests inject a fake transport and fake token provider. They cover all-or-none request formation, partition and SHA binding, duplicate prevention, 200/207/409/429/error replies, malformed responses, network ambiguity, and read-only reconciliation including missing/wrong records. The tests do not prove interoperability with the real Cosmos service.

## Remaining delivery gates

1. Document and outbox **connected** to the actual Blob quarantine transaction boundary, including compensating records for orphaned Blob stages.
2. Trusted Defender clean/quarantine scan event binding, event deduplication, and immutable audit evidence; scan workflow must not be bypassed.
3. Outbox publisher / Service Bus message IDs / dispatcher leasing / dead-letter and replay recovery; no event permitted before durable acceptance.
4. Live Azure integration tests with role-scoped managed identities, private network and realistic consistency/concurrency tests; execute with operator approval only.
5. Formal ST, 42 authentic principals, 3 physical device classes, all 78 requirements, 84 controlled AI variants; **formal ST remains 0/20 and release remains NO-GO**.

## Primary Microsoft references (reviewed 2026-11-27)

- https://learn.microsoft.com/en-us/rest/api/cosmos-db/transactional-batch
- https://learn.microsoft.com/en-us/azure/cosmos-db/transactional-batch
- https://learn.microsoft.com/en-us/azure/architecture/databases/guide/transactional-out-box-cosmos
- https://learn.microsoft.com/en-us/rest/api/cosmos-db/http-status-codes-for-cosmosdb

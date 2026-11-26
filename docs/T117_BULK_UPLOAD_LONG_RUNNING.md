# T117 — Persistent bulk intake with gradual processing (stdlib-only local development)

**Status:** Executable local proof of concept; NOT Azure-deployed, NOT compliant enterprise storage, NOT real malware detection, NOT an LLM pipeline. Release remains NO-GO; formal ST approvals remain 0/20.

## User goal and chosen behavior

Accept a very large **number** of documents, without requiring fast processing or keeping the browser open while the Worker drains the backlog. Avoid unbounded in-memory batches and retain auditable item-level status. Python standard library only.

T116 decisions remain in force: same-department uploader and department manager can read a document, additional same-department actors require manager-issued explicit ACL; cross-department access denied. Target cloud persistence is Blob Storage + Cosmos DB + Service Bus + AI Search, but T117 **does not connect** these adapters to the product.

## Local request/data flow

```text
Browser selects many files (.txt / .md, <=64 KiB each)
  -> Web BFF (localhost + synthetic cookie/CSRF)
  -> API POST /v1/batches => opaque batch ID
  -> for each file: POST /v1/batches/{id}/items
       -> SQLite transaction commits one item before HTTP 201
       -> duplicate client key returns same item ID; conflict fails closed
       -> too many waiting items returns HTTP 429 with Retry-After
  -> POST /v1/batches/{id}/seal after all uploads
  -> independent continuously running Worker process:
       claim item with fenced lease
       SQLite atomic transaction inserts document + initial ACL + job + audit,
       marks batch item IMPORTED and frees the intake BLOB
       process standard T115 job (development-only synthetic scan + text preview)
  -> GET /v1/batches/{id}, GET /v1/batches/{id}/items?offset=0&limit=100
       per-batch counts and bounded page of per-file outcomes
```

Closing the browser **does not stop the Worker** (it is a separate process). Closing the browser **does stop uploading files not yet accepted**. For interrupted uploads the user selects the same files and OPEN batch to resend; SHA-based `client_key` deduplicates already acknowledged requests. Local app restart retains the SQLite file by default and leases are reclaimed after expiry. Restarting an application is not the same as guaranteeing it is always running; operators must ensure the process is supervised.

## State machine and safety invariants

- Batch: `OPEN` (accept items) -> `SEALED` (no new item keys; idempotent replays still accepted). Display state `UPLOADING`, `PROCESSING`, `COMPLETED`, or `COMPLETED_WITH_ISSUES`.
- Item: `QUEUED` -> `LEASED` -> `IMPORTED`, `DUPLICATE` or `FAILED`; leased items may be reclaimed after timeout. Worker ingestion retries at most 5 attempts with backoff capped at 60 s.
- Document: `PENDING_DEV_SCAN` -> `PREVIEW_READY_DEV_ONLY` or `DEV_TEST_QUARANTINED`; downstream job can go to DLQ after 3 failed attempts in the T115 synthetic Worker.
- Intake is **durable after HTTP 201**, as long as the local disk and SQLite database survive. It does not claim multi-zone availability or losslessness across disk destruction.
- Creation of document + owner ACL + job + audit and intake settlement occurs in ONE SQLite transaction. Crashes before commit roll back every write. Fenced expired workers cannot commit.
- `client_key` is unique per batch; replay with different file bytes/filename is rejected 409, not silently overwritten. Same-department content duplicates return a separate `DUPLICATE` outcome without leaking the existing document identifier.
- Viewer cannot create/upload. Same-department manager can inspect counters and item status; unrelated viewers and foreign departments get 404 for batch metadata.
- Body size per request and queue backlog are bounded; batch statistics are SQL-aggregated without loading all rows into Python memory. Every file is transmitted in its own request.
- Web and API remain bound to `127.0.0.1` only; synthetic actor tokens MUST NEVER be used for real identity.

## Configured limits (defaults)

| Control | Current local value | Impact |
|---|---:|---|
| File size | 64 KiB per `.txt`/`.md` | PDF, DOCX, XLSX, ZIP and large file streams unsupported |
| One HTTP body | 160,000 bytes | One request per file; no giant JSON upload |
| Outstanding staged items | 2,000 globally | HTTP 429 and browser 5-second wait until Worker drains backlog |
| Items in a single batch | 1,000,000 | Still limited by local disk, hardware and duration |
| Ingest retries | 5 | Exhausted items become FAILED and are shown in ledger |
| Downstream development job attempts | 3 | DLQ visible; no automatic human-free repair of irrecoverable errors |
| Item status page | 100 items | Pagination avoids huge status responses |
| Local data | `${XDG_STATE_HOME:-$HOME/.local/state}/backoffice-ai-dev/boai.sqlite3` | Persistent across script restarts by default |

### Commands

```bash
cd product
python3 -m unittest discover -s tests -v
bash start_local.sh
# Browser: http://127.0.0.1:8765 (use synthetic text fixtures only)
```

The UI creates an opaque batch ID, accepts files one-by-one, supports choosing an existing OPEN batch and reselecting files, seals when accepted, and shows batch counts. To inspect failures, select a batch and refresh (first 100 items per page; API paginates beyond this). For a failed item whose bytes were discarded at the retry limit, start a *new* batch and resubmit it after investigating the cause.

## Test matrix

- 1,000 distinct synthetic documents accepted and processed to COMPLETE in local SQLite.
- Interruption after intake / new SQLite connection / process restart; expired lease reclaim; stale lease fencing; post-commit replay; SQLite rollback injection.
- Duplicate `client_key`, conflicting payload, duplicate content, intake overload 429, bounded pagination, invalid file and key rejection.
- Cross-department and unauthorized viewer denial; manager monitoring; CSRF; no sensitive file body in status API.
- Downstream DLQ and synthetic test marker quarantine mapped to `COMPLETED_WITH_ISSUES`.
- T115 46 and T116 35 tests retained with no modification to previous frozen drafts.

## Critical Azure design obligations (NOT implemented)

**A. Durable raw file upload:** for large office documents use authorized chunked Blob `Put Block` and `Put Block List` with source version/ETag pinning and verified digest. Uncommitted blocks have service retention and must not be treated as permanent. Use a signed upload session and a service-side ledger; never hold an entire large document in a Python process. Ensure malware scanning and publisher identity are validated before content is released. See Azure Blob REST specifications.

**B. Authoritative queue state:** a Cosmos DB document and outbox item in the SAME `/partitionKey` must be committed via an actual atomic transactional batch (or another fully reviewed solution). Service Bus messages are *hints*, NOT the only durable source of pending work; implement an outbox dispatcher and periodic reconciliation for queue TTL, expired lock, missed send and crash recovery. T116 intentionally blocks Azure atomic batch; T117 does not lift that gate.

**C. Worker long-running processing:** Service Bus Peek-Lock with renewable locks, deduplication by business id and version, CAS, stale-epoch fencing, idempotent side effects, bounded retry with jitter and 429/503 handling, DLQ triage, cancellation/tombstones, concurrency caps and auto-scaled deployment; check platform execution and lock maximums. Enforce source Blob generation, Defender scan confirmation, search ACL enforcement and independent audit.

**D. SLA and cost:** user has not supplied expected documents/day, burst concurrency, document sizes, allowed total wait, retention/RPO and hosting scale. There is no guarantee of unlimited upload or completion time; Azure storage capacity, queue TTL (T116 Terraform currently `P14D`), indexing quota, subscription throttling, cost and service availability must be budgeted. For >14-day backlogs, Cosmos reconciliation must recover work rather than relying on expired Service Bus messages.

**E. Acceptance boundary:** REAL ENTRA/DEFENDER/COSMOS/SERVICE BUS/AI SEARCH INTEGRATION NOT EXECUTED. DO NOT use real data with local synthetic login. Real 42-actor ST remains unexecuted, formal ST 0/20, HCL maturity score previously 83/100 unchanged, Release NO-GO.

## Next work (T118)

1. Add a secure chunked-Blob intake implementation with resumable checkpoint and source digest pinning for large files; validate REST semantics with fake HTTPS transport before any actual Azure calls.
2. Implement and test Cosmos same-partition document/outbox atomic batch, then staged outbox dispatch and reconciliation (avoid Service Bus TTL being the sole source of truth).
3. Add real queue Worker long-lease/backoff, Defender scan verification and private-network deployment/identity gates.
4. Confirm requirements on target document formats, expected maximum file size, peak document count and acceptable processing delay before setting cloud quotas and SKUs.

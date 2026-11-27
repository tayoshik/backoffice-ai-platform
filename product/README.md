# BackOffice AI — Python standard-library Web/API/Worker baseline (T115)

**Operational scope:** functional **loopback-only local development** application. This is real executable source, not merely Terraform or a test fixture, but it is **NOT production-ready** and has **NOT been deployed to Azure**.

All application and test code uses the Python **standard library only**. No `pip`, no Node, no external SDK, no JavaScript framework, and no cloud credentials are necessary. The Web page uses ordinary browser JavaScript; the server-side implementation is Python.

## Prerequisites

- Python 3.10+ (tested with the container's installed interpreter) and Bash for the convenience launcher.
- Linux or WSL for `start_local.sh`. All services bind to loopback `127.0.0.1` exclusively.
- No Azure login, network, or npm/pip packages.

## Start all three services (WSL)

```bash
cd product
bash start_local.sh
```

Open **http://127.0.0.1:8765** in your browser. The script creates a new temporary **local synthetic-data SQLite** database and a new ephemeral HMAC secret. It starts three distinct processes: Web port 8765, API port 8766, and Worker. Press Ctrl-C to stop them. The database directory is reported on exit; delete it manually after verification if desired. **Use synthetic documents only.**

To run tests without starting services:

```bash
cd product
python3 -m unittest discover -s tests -v
python3 -m compileall -q boai run.py
```

To launch processes manually, use the **same** secret and database path for all three:

```bash
export BOAI_MODE=dev
export BOAI_DEV_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
DB="$(mktemp -d)/boai.sqlite3"
python3 run.py init --db "$DB"
python3 run.py api --db "$DB" --port 8766   # terminal 1
python3 run.py web --db "$DB" --port 8765 --api-port 8766 # terminal 2
python3 run.py worker --db "$DB"               # terminal 3
```

## Implemented local behaviors

- 42 **synthetic** actors across 14 departments and provisional roles (`VIEWER`, `REGISTRAR`, `DEPARTMENT_MANAGER`). No real user identities.
- A local browser Web BFF with HttpOnly SameSite session cookie, same-origin checks, CSRF token and server-side API bearer forwarding.
- Loopback API using HMAC-signed **development-only** bearer tokens. Actor role/department is resolved from the database, not supplied in client-request headers.
- UTF-8 `.txt` / `.md` upload (up to 64 KiB), SHA-256 duplicate recognition within each department, document metadata and SQLite durable storage.
- Deny-by-default **per-document read ACL**: uploader and manager can access a document; other same-department actors require a manager's explicit grant. Cross-department access and grants are rejected. Managers can revoke access. Search is document-ACL-filtered.
- Async Worker with SQLite transactional outbox, claim lease, lease-token fencing, source version checks (CAS), retry limit, DLQ status, tombstone handling and duplicate replay suppression **in the local SQLite process model**.
- Deterministic extractive previews (256 and 5120 characters), clearly marked **NOT AI summaries**. Synthetic test-marker quarantine is **NOT antivirus**.
- Department-scoped audit trail with actor/action/document/status and no raw document content; document delete logically tombstones the row and clears the active content column.
- Fail-closed operational status: `GET /healthz` reports `NO_GO` and all absent production services.

## Local API surface

| Method | Path | Authorization | Purpose |
|---|---|---|---|
| GET | `/healthz` | Local loopback only | Readiness limitations |
| GET | `/v1/me` | Dev bearer | Synthetic actor profile |
| GET | `/v1/documents?q=...` | Dev bearer + document ACL | List/search allowed documents |
| POST | `/v1/documents` | Registrar/manager | Upload text and atomically queue job |
| GET | `/v1/documents/{id}` | Dev bearer + document ACL | View status and preview |
| POST | `/v1/documents/{id}/acl` | Same-department manager | Grant/revoke read ACL using JSON `{ "actor_id": "ACT-01", "grant": true }` |
| DELETE | `/v1/documents/{id}` | Same-department manager | Logical tombstone |
| GET | `/v1/audit` | Same-department manager | Sanitized department audit events |

On the Web server, requests under `/api/v1/...` are proxied to the loopback API after validating the local session and CSRF token. No cross-origin browser API access is enabled.

## Critical limitations — NOT a production system

1. **No real Entra authentication.** Anybody able to use this **local** development instance can select a synthetic test actor; HMAC tokens are not Entra access tokens. Dev mode must never be reachable from a public/private enterprise network. `BOAI_MODE=dev` is mandatory, and the listener binds loopback only.
2. **No Azure integration.** SQLite is a single-host local store. It cannot directly substitute for distributed Blob Storage, Cosmos DB, Service Bus, Search, or the isolated Azure App Service/Container Apps in the existing Terraform HCL. Cloud adapters and separate approved identity configuration remain to be built.
3. **No actual anti-malware scan.** The Worker recognizes only a synthetic test-marker and labels outputs `DEV_ONLY`; never treat an uploaded document as Defender-verified clean.
4. **No AI summary or 84-role/department variations.** Extractive previews are deterministic first-character previews, not LLM-generated and not suitable as acceptance evidence.
5. **REQ-072/073 rules are unapproved.** The actor/ACL policy is **provisional** and must be reconciled with approved business rules before any production use.
6. **No secure erase guarantee.** SQLite rollback journal/WAL, storage layers, snapshots and backups may preserve bytes after logical tombstoning. Enterprise retention and physical deletion remain unimplemented.
7. **No enterprise encryption, WORM, remote evidence attestation, external RBAC, Defender Event Grid delivery, Azure Private Link, recovery, physical device UAT, or real authorization tests.** Formal ST remains **0/20** and release remains **NO-GO**.

## Next work

- Approve actual role / document ACL / cross-department sharing policy.
- Select durable Azure backend contract (Blob + Cosmos + Service Bus + Search) that can be implemented using `urllib.request` and Managed Identity REST where approved; replace local-only storage and Worker transports.
- Integrate Entra identity through verified, platform-protected authentication and user-delegation, not the dev HMAC token.
- Replace synthetic scan marker with independently authenticated Defender results and source generation pinning; replace extractive previews with approved Azure OpenAI inference.
- Execute ST and UAT on an approved nonproduction product build, sign results, then reassess release.


## T117: bulk ingestion with long-running local Worker (development only)

The loopback-only Web page now supports selecting many `.txt` / `.md` files, one HTTP request per document. The browser shows a progress ledger, and the importer uses per-item idempotency keys; if a tab closes before an upload finishes, re-select the same files and an **OPEN** batch to retry safely. The browser cannot continue submitting files after it has closed. Files already acknowledged by the server are durably recorded in local SQLite and the Worker can process them after the tab closes.

`bash start_local.sh` now stores the development database under `${XDG_STATE_HOME:-$HOME/.local/state}/backoffice-ai-dev/boai.sqlite3` (or explicitly set `BOAI_LOCAL_DB`). Stopping and restarting this script retains the database; a new synthetic session is created because the local HMAC key is regenerated. Protect the host; do not upload real internal documents.

Each accepted item is committed separately and the batch can be sealed when all files are submitted. The Worker consumes staged items, atomically creates document + ACL + processing job, and then processes each job. Batch progress reports accepted, waiting, imported, processed, quarantined, duplicate and failed counters. An interrupted importer lease can be reclaimed; retries use bounded exponential backoff. A bounded 2000-item staged-queue watermark returns HTTP 429 for backpressure while the Worker catches up. No promise of infinite throughput, storage or uninterrupted processing is made.

T117-era limitations (format restrictions below superseded by the T118 extension): each JSON `.txt`/`.md` upload is capped at **64 KiB** UTF-8; this original route does not implement PDF/DOCX/XLSX/ZIP parsing, virus protection, OCR, generative summarization or large-file streaming. The local SQLite file stores plaintext synthetic document content. Status `COMPLETED` means development-only extractive previews finished, not an enterprise processing or security acceptance. Azure durable queues/outbox, real scanning, deployment monitoring and human UAT remain blocked.

Test (offline):

```bash
cd product
python3 -m unittest discover -s tests -v
```

Test of 1000 small synthetic files, restart/reclaim, idempotency, CSRF/ACL, backpressure and denied access is included in `tests/test_bulk.py` and `tests/test_bulk_http.py`.

## T118 multi-format batch extension (local synthetic prototype only)

The batch uploader accepts `.txt`, `.md`, `.pdf`, `.docx`, `.doc`, `.xlsx`, `.xls` and `.zip` on a **new binary upload route**. ZIP contents are checked for unsafe paths and bounded, then staged atomically as individual documents. DOCX and XLSX get limited stdlib XML text previews; PDF and legacy Office are **archived only** and explicitly counted as extraction unavailable. Neither safe-document declarations nor real malware scans, real AI summaries, or real Azure connectivity are proven. Max 8 MiB per individual request, max 2,000 ZIP entries and 64 MiB expanded, pending queue backpressure at 2,000. The original 64 KiB JSON text path remains compatible. See `docs/T118_MULTI_FORMAT_DURABLE_BULK.md` at repository root.

## T127 Cosmos DB Document + Outbox transactional batch adapter

`boai.azure_rest.CosmosRest.atomic_document_outbox` builds a validated, same-partition
2-operation Azure Cosmos DB NoSQL REST transactional batch. It treats 409, 429,
ambiguous transport, and malformed or partial results as failures requiring explicit
reconciliation (two safe point reads) before further handling. This is an **offline
adapter only**, not connected to the T118 SQLite product; no Azure call or signed ST
was executed. For details see `docs/T127_COSMOS_ATOMIC_OUTBOX.md`.


## T128: resumable Azure Blob block-upload protocol (offline only)

`boai/blob_blocks.py` provides `create_plan`, `save_plan`, `load_plan` and
`BlobBlockUpload.resume_upload` for **Python stdlib-only** Azure Blob REST.
The local Web/API/Worker continues to use SQLite and is NOT connected to Azure.
The upload uses deterministic stage block IDs, content-addressed SHA-256 per block,
Content-MD5 for transport, an immutable 0600 manifest and a full-blob readback
SHA-256 check after Put Block List. The development cap is 64 MiB per file and
256 KiB per block; 256 blocks maximum. A repeated successful upload performs
read-only reconciliation, never overwrites an existing blob.

See `docs/T128_BLOB_BLOCK_UPLOAD_OFFLINE.md`. T128 adds 57 synthetic tests; the
local suite has 261 tests and does not prove real Azure interoperability.
Formal ST 0/20, release NO-GO.

### T129 — Offline Blob+Cosmos recovery saga

`boai/intake_saga.py` uses a durable local SQLite journal and fail-closed
read-only reconciliation to chain T128 Blob content verification with T127
same-partition Document+Outbox creation. A Cosmos send intent is recorded
**before** its POST; after an unknown outcome a second POST is prohibited.
`inspect()` only reports possible Blob-only orphans for manual review; it never
deletes data. This is NOT connected to the local Web/API/Worker, real Azure,
Defender or Service Bus. Run `python3 -m unittest discover -s tests -q`
locally. See `docs/T129_BLOB_COSMOS_RECOVERY_SAGA.md`. Formal ST 0/20;
release NO-GO.


### T130 — fail-closed Cosmos Outbox to Service Bus send (offline only)

`boai/outbox_dispatch.py` requires a fully reverified T129 durable intake case
before registering a single `SCAN_REQUESTED` outbox send intent. It persists a
`SEND_INTENT` before calling `ServiceBusRest.send` with a stable MessageId (the
Outbox record ID). A 201 broker response permits a separately journaled,
ETag-conditional Cosmos update to `DISPATCHED`; a lost response freezes
mutations until an explicit supervised reconciliation. `DISPATCHED` indicates
only a verified broker send acknowledgment and Cosmos marker; it does not
mean message consumption, Defender malware clearance, or document release.

The local SQLite journal is single-host only. The passive DLQ and scan-result
triage classifies *untrusted observations* for manual review; it cannot read or
re-drive the Service Bus DLQ and never attests a clean scan. No Azure call was
made and this protocol is **not connected** to the T118 Web/API/Worker product.
Run `python3 -m unittest discover -s tests -q` from `product`; see
`docs/T130_OUTBOX_SERVICEBUS_DISPATCH_OFFLINE.md`. Formal ST 0/20,
release NO-GO.

### T131 — Defender scan-result candidate receipt, no malware clearance

`boai/scan_results.py` receives synthetic `Microsoft.Security.MalwareScanningResult`
evidence from the Terraform-provisioned `scan-results` Service Bus queue via
Peek-Lock (HTTP 201) and journals one candidate before a single Complete
(HTTP 200). It rechecks the T130 dispatched case, T129 Blob SHA-256, Cosmos
identity and the observed Blob ETag; malformed, duplicate and inconsistent
claims are left for manual review. A matching `No threats found` claim is **not
publisher authentication** and never changes `PENDING_SCAN` or releases a
Blob. A lost Complete acknowledgement is not automatically retried.

65 new no-network tests, total offline suite 449. This single-host protocol
reference is not connected to T118 Web/API/Worker or real Azure. See
`docs/T131_DEFENDER_SCAN_RESULT_INBOX_OFFLINE.md`. Formal ST 0/20;
release NO-GO.


## T132 — Independent Blob scan-result tag corroboration (offline only)

`boai.scan_tag_gate.IndependentScanTagGate` uses a separately supplied AzureRest
identity to GET Blob Index Tags (`?comp=tags`) from the fixed, authorized
Blob account/container and rechecks T131 settled evidence, canonical T129
SHA-256 source bytes, Cosmos Document/Outbox, and Blob ETag before/after the
read. Results are recorded in a private 0600 SQLite journal. Conflicting
observations are blocked; no overwrite, retry or state promotion.

Matching clean claims only result in `MATCHED_UNATTESTED`. **Blob index tags
can be written by other authorized identities, so they are not an independent
publisher signature**. This module never sets `defender_verified_clean`, never
changes `PENDING_SCAN`, and never releases the document. It is disconnected
from the T118 application. **No live Azure calls.**

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t132_scan_tag_gate.py' -v
python3 -m unittest discover -s tests -q
```

See `docs/T132_DEFENDER_TAG_INDEPENDENT_CORROBORATION.md`.

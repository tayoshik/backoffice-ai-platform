# T118 — Multi-format durable batch upload: PDF, Word, Excel, ZIP

**Status: LOCAL LOOPBACK DEV PROTOTYPE; NO AZURE, NO REAL ANTIVIRUS, NO FORMAL ST; RELEASE NO-GO.**

## Scope and explicit decisions

The user required high-volume batches to include PDF, Word, Excel and ZIP in addition to text/Markdown. This change extends T117's durable SQLite intake, per-document queue, retry/fencing/idempotency, 42 synthetic-actor provisional authorization and progress endpoints, without removing or overwriting preceding artifacts. All Python implementation and tests use **only the Python standard library**.

| Format | Accepted in bulk | Text preview | Caveat |
|---|---|---|---|
| `.txt`, `.md` | Yes | UTF-8, normalized whitespace, up to 5,120 characters | Single JSON text upload remains limited to 64 KiB; new binary batch endpoint supports up to 8 MiB |
| `.docx` | Yes | Bounded extraction from WordprocessingML `word/document.xml` | Does not process drawings, embedded files, footnotes or complex formatting; never execute embedded content |
| `.xlsx` | Yes | Basic cell data, shared strings, inline strings and cached numbers | Formulas are **not evaluated**, styles/dates are not interpreted, limited to 32 worksheets |
| `.pdf` | Yes | **None**; archive-only with `EXTRACTION_UNAVAILABLE_DEV_ONLY` | Cannot reliably extract arbitrary PDF text or OCR without a separately approved parser/service |
| `.doc`, `.xls` | Yes with CFB magic | **None**; archive-only | Legacy binary Microsoft Office text parsing not implemented in stdlib |
| `.zip` | Yes | Decomposed into permitted child documents | No nested ZIP, encrypted ZIP, active files, symlinks, traversal, duplicate basenames |

## Local operational limits

- **Per HTTP binary upload and ZIP archive:** 8 MiB compressed/request; no chunked/resumable mid-file HTTP transfer yet. File-selection retry is per-file, not mid-file.
- **ZIP:** up to **2,000 entries**, **64 MiB** aggregate declared expanded bytes, and **8 MiB** per extracted document. Compression expansion ratio limited to 100:1. These are development safety limits, not an enterprise capacity guarantee.
- **Queues:** maximum 2,000 staged-but-not-imported items (HTTP 429 when reached); up to 1,000,000 item records per batch over time; processing progresses as the Worker drains the queue. SQLite storage, disk capacity, concurrency and execution supervision are separate constraints.
- **ZIP atomicity:** one SQLite transaction commits all staged ZIP children and archive idempotency key. If any child is invalid or admission hits backpressure, **no child is committed**. Reusing one `client_key` for a different archive is rejected with 409.
- **Post-import:** SQLite atomically creates one document/ACL/job/audit per child. If the Worker is stopped, data remains durable at the SQLite level and processing resumes after restart. Browser close stops sending items not yet accepted.
- **Status for PDF and `.doc`/`.xls`:** `EXTRACTION_UNAVAILABLE_DEV_ONLY`, counted separately as `extraction_unavailable`, so the batch shows `COMPLETED_WITH_ISSUES`, NOT full completion. Original source bytes are retained locally; not publicly served by the current document API.

## Safety and acceptance boundaries

ZIP members must have safe paths; filenames are flattened after validating the full archive; duplicate basenames even in different directories are rejected. Member count/size/ratio are checked before bounded reads. Office ZIP parts are parsed with XML entity/DTD rejection, XML size caps and active content filename rejection. These checks **do not constitute malware scanning**. Adversarial archives can still exploit implementation flaws; use isolation, Defender, private storage and separately authorized content processing in any real environment.

The T115 synthetic malware marker cannot detect a marker inside a compressed DOCX/ZIP. No such detection is claimed. The standard library cannot replace robust PDF parsers/OCR, legacy Office parsers, Azure Document Intelligence or Microsoft Defender.

No actual Azure Blob chunks, Cosmos transactional batch, Service Bus operation, Entra delegate, AI Search index, AI summary, signed observation, WORM retention or physically tested devices are implemented by T118. The T116 cloud adapter remains unconnected from these local processes. This **must not** be represented as production readiness.

## Code and local test commands

```bash
cd product
python3 -m unittest discover -s tests -v
bash start_local.sh
```

Open `http://127.0.0.1:8765`; use a **synthetic actor** with `REGISTRAR`/`DEPARTMENT_MANAGER`; select multiple documents/ZIP files. One file is submitted per API request over loopback to `POST /v1/batches/{id}/files?filename=<encoded>&client_key=<sha>`, content type `application/octet-stream`. The Web BFF requires the existing CSRF/session checks. The existing `POST /v1/batches/{id}/items` JSON route continues to accept only UTF-8 `.txt/.md` up to 64 KiB. Observe `/v1/batches/{id}`, `/v1/batches/{id}/items` and per-document status to monitor completion/format-specific needs. To stop local services, terminate the launched processes; restart the same storage path for continuity.

## Priorities for T119

1. Blob staged block/chunk upload for files beyond 8 MiB with bounded memory and resumable, verifiable per-chunk hashes.
2. A trusted malware-scan-result binding to the exact Blob content/generation (fail closed) before parsing or indexing.
3. Cosmos DB atomic `Document + Outbox` write in a single logical partition, plus outbox reconciliation and Service Bus replay-safe settlements.
4. Reviewed PDF/Office parsing or Document Intelligence connector with format-specific OCR/error states, all 84 approved summary variants and source attribution.
5. Real nonproduction source-to-image provenance, Entra users, 42 actors, private DNS, identity/RBAC, cost/retention quotas, physical-device UAT and formal ST.

**Reported T118 tests:** 48 new synthetic+loopback cases plus 121 T115–T117/T116 regressions = **169/169 PASS** on the author's current local runtime. These are not real Azure or formal ST results. Existing Terraform HCL maturity score remains 83/100; formal ST 0/20; release NO-GO.

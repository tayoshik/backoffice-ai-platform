# T115 — Python standard-library product-source baseline

**Status: LOCAL FUNCTIONAL SOURCE / NO AZURE DEPLOYMENT / NO FORMAL ST APPROVAL / RELEASE NO-GO**

## Baseline and intent

This Draft PR follows T114 Draft PR #8 and preserves the T111–T114 assurance work. The prior repository contained Terraform Web/API/Worker resources, synthetic actor case matrices and fail-closed evidence validators, but no running Web/API/Worker product source. T115 adds functional Python standard-library code under `product/`, expressly scoped to a local loopback development system. The Terraform HCL and prior audit data remain untouched. HCL maturity remains 83/100 (independent HCL rating; not overall percent built).

## Separate application processes

1. **Web:** localhost browser UI, synthetic actor selection, HttpOnly session, CSRF checks and BFF to private loopback API.
2. **API:** localhost JSON HTTP server, actor lookup from local signed token, document-scoped read ACL and same-department RBAC, upload/search/delete/audit.
3. **Worker:** SQLite-backed queue poller, transactional outbox row, leases, fencing tokens, version checks, retry/DLQ, quarantine marker and extractive previews.

Storage is SQLite plus its WAL on a single local filesystem. The code uses Python 3 standard-library modules (`http.server`, `urllib`, `sqlite3`, `hmac`, `hashlib`, `secrets`, `unittest`, etc.). The synthetic test actors are `ACT-01` through `ACT-42` mapped to 14 departments and 3 provisional roles. **They are not user accounts and cannot be used for actual Entra or ST certification.**

## Provisional access-control rules

- `VIEWER`: read a document only with explicit document ACL grant, cannot upload or delete.
- `REGISTRAR`: upload and read own documents, read other documents only with ACL grant, cannot delete or manage ACL.
- `DEPARTMENT_MANAGER`: inspect/delete/manage ACL for documents in own department. Cross-department visibility and grants are denied.
- Revoked grants take effect on the next direct lookup and search. Existing previously seen bytes, browser caches and external indexes are **not** guaranteed to be revoked by this local demonstration.
- This is a **proposed** deny-by-default model pending business approval of REQ-072/073.

## Test coverage map, not an implementation completion assertion

| Requirement range | Product baseline | Acceptance status |
|---|---|---|
| REQ-001–012 ingestion | One text document upload, duplicate SHA, logical delete; no batch, ZIP, real malware scan or enterprise purge | PARTIAL_DEV_ONLY |
| REQ-013–022 randomized storage paths | Opaque UUID identifiers in SQLite, no real randomized Blob paths/mapping/migration | NOT_IMPLEMENTED |
| REQ-023–036 84 summaries | 256/5120-character deterministic extractive previews only; no model inference or department/role variants | NOT_IMPLEMENTED |
| REQ-037–048 batch/queue | Local transactional outbox row, retries, fencing, DLQ status; no Service Bus, quotas, notifications, cost ledger | PARTIAL_DEV_ONLY |
| REQ-049–060 tags | No tagging engine | NOT_IMPLEMENTED |
| REQ-061–070 NoSQL | SQLite relational store only; no Cosmos partition, backup/replica/search index | NOT_IMPLEMENTED |
| REQ-071–078 security | Synthetic dev bearer, department RBAC, provisional document ACL and audit; no Entra, ABAC approval, encryption or real ST | PARTIAL_DEV_ONLY |

## Test results and gates

`python3 -m unittest discover -s product/tests -v` from a configured PYTHONPATH (or run from `product/`) validates the local code and loopback HTTP behavior. The test suite includes actor/department binding, CSRF, cross-department IDOR rejection, ACL revocation, upload size, duplicate detection, source version CAS, stale leases, duplicate ACK, DLQ, tombstone and readiness fail closed. **All tests use synthetic local data; zero Azure calls.**

The new GitHub workflow runs only Python standard-library tests, compile checks and a Bash syntax check of the convenience launcher. It does not deploy images or grant any approval.

## Before an approved production-capable build

- Canonical authorization/ACL rules and approved Entra actor mapping for 42 test personas.
- Document original-source ownership, repository/source commit, reviewed container build process, signed source-to-image digest and T112/T115 provenance link.
- Replace SQLite local transports with genuine durable Azure storage/queue/search controls and secure managed identity operation. Using the standard library is possible in principle via HTTPS REST APIs, but every service API version, Azure RBAC permission and error/retry contract requires specific integration and tests.
- Validate genuine delegated Web-to-API token / claim semantics; dev HMAC auth cannot be reused.
- Add real Defender result authenticity, generation/ETag binding and fail-closed handling; durable idempotent Worker/outbox semantics across distributed components.
- Implement real AI summaries for 14 departments × 3 roles × 2 lengths, grounding and manual review.
- Approve nonproduction architecture and run signed real-system ST/UAT with evidence; Release NO-GO until approved.

**Formal ST: 0/20. No real-sut claim, deployment or release approval.**

# T138 - Durable scan-candidate replay and out-of-order guard (offline only)

**Status:** offline implementation and synthetic evidence only; no Azure environment, no publisher attestation, no document release. Formal Azure ST remains 0/20; PRODUCTION NO-GO; Draft PR #12 stays unmerged.

## Purpose, prior work, and source boundaries

T131 consumes a candidate scan result from a Service Bus Peek-Lock receipt, T132 checks mutable Blob scan tags, T133-T134 corroborate a supplied or mocked Log Analytics result, T135-T136 assess synthetic IAM and Blob tag-writer risks, and T137 binds a synthetic event to source bytes, Blob Version ID, Blob ETag, document/outbox CAS ETags, tag fingerprint, scan time, and audit-log identity.

None is an Azure-authenticated Defender publisher attestation. T137 remains read-only and requires a synthetic Version ID that is **not yet present in the original T129/T131 production schemas**. The existing T136 quarantine Blob content writer is an unresolved design risk. T138 adds a separate single-host **candidate-only replay ledger**, not an additional release gate.

## Protocol and state machine

Python stdlib module: `product/boai/replay_guard.py`.

1. `DurableReplayGuard(absolute_private_path.sqlite3)` creates permission-0600 SQLite and flock files and rejects symlink/hardlink journal targets. This is *single-host* serialization, not a distributed lease, authenticated persistence, or tamper-proof audit trail.
2. `activate(CasePin)` registers a caller-supplied active Blob Version ID and a SHA-256 fingerprint of the full frozen T137 CasePin. This is **not** a validated live Cosmos active-version lookup. A changed pin at an unchanged version is HOLD; a numerically older/same-time version is HOLD. Switching to a newer version retains the old candidate ledger and is prohibited while a PREPARED record exists.
3. `observe(pin,snapshot,now,quarantine_hcl)` first requires the **active** version and complete pin fingerprint to match. It then invokes T137 `reconcile_case`; only `EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD` can be recorded as an **untrusted candidate**. Any changed bytes, ETag, tag fingerprint, log, malformed event or staleness is HOLD.
4. A scan candidate has globally unique canonical lowercased Event Grid event ID, Service Bus MessageId, plus a unique `(document_id,blob_version_id)` pair. The ledger stores the raw-event SHA-256 and pin SHA-256, not the original bytes. A second exactly identical delivery returns `DUPLICATE_ALREADY_RECORDED_NO_REPROCESS`; any identifier reuse with different source/message/version/digest returns HOLD.
5. The first candidate is durably committed as `PREPARED_UNATTESTED` **before** final local record marking. A crash (fault-injected after PREPARE) leaves `HOLD_UNCERTAIN_PREPARE_NO_RETRY` across restart. Automatic resumption is explicitly forbidden; manual operator triage is required. A successful second SQLite transaction advances only to `RECORDED_UNATTESTED`.
6. No broker `Complete`, Abandon, DeadLetter, automatic redrive, event publication, Cosmos mutation, Blob move, search indexing, document release or antivirus clearance is performed. All outputs retain `publisher_attested=false`, `defender_verified_clean=false`, `document_release_authorized=false`, `document_state=PENDING_SCAN`, `automatic_settlement=false`, `azure_environment_verified=false`.

Important nuance: **Event Grid delivery is at least once and not ordered**; **Service Bus duplicate detection is bounded by its configured window**. This local ledger persists candidate IDs beyond that broker window, but it is not a substitute for a distributed durable inbox/outbox, broker lock handling or source-authenticated replay defense. It rejects older evidence *based on the offline caller-supplied active version*. An attacker able to forge the pin or modify SQLite has not been eliminated.

## Deterministic fault and regression tests

Test module: `product/tests/test_t138_replay_guard.py`. Test scenarios include:

- duplicate delivery on the same process and after process restart;
- older and future version ordering; active-version advancement and immutable candidate history;
- same-version pin changes, replayed event IDs, reused message IDs across documents, event-ID letter-case normalization;
- altered Blob HEAD ETag, changed scan result with unchanged ETag, stale log/event and unapproved HCL design;
- crash immediately after durable PREPARE, restart HOLD without automatic retry, future-version advancement blocked while PREPARED;
- SQLite candidate-state tamper detection, symlink/hardlink/permissive journal refusal, boolean/NaN clock and malformed input rejection.

Run from a GitHub checkout:

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t138_replay_guard.py' -v
python3 -m unittest discover -s tests -q
```

The standalone portable T133-T138 suite has **409/409 tests passing locally**, including **50 T138 tests**. The canonical repository's full product suite must be verified by the new GitHub workflow; no count is assumed until its job log confirms it.

## Known blockers and next work

- T138 is not wired into T131 live Service Bus receive/settlement, T137 T129/T131 schema migration, or T118 Web/API/Worker; no external side effect is attempted in this reference.
- The single-host, unsigned SQLite ledger is not append-only in a cryptographic or adversarial filesystem sense. It requires separate authorization, replicated store and external audit integrity before production use.
- Source pin activation is currently synthetic and can be forged. Formal Azure environment identity and malware-scanning authenticity cannot be proven without a real Azure environment.
- T136 quarantine-Blob Data Contributor design risk is still OPEN and must not be bypassed.
- Next priority T139 (ranking #7): broaden negative fault matrices for every chain stage and prove **fail closed** with zero document index/publication effects under a mocked integrated runtime. Until implemented, no offline-ready declaration.

## Microsoft documentation

- Event Grid delivery and retry: https://learn.microsoft.com/en-us/azure/event-grid/delivery-and-retry
- Azure Service Bus duplicate detection: https://learn.microsoft.com/en-us/azure/service-bus-messaging/duplicate-detection
- Service Bus duplicate processing and lock behavior: https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-message-loss-and-duplicates
- Service Bus message settlement: https://learn.microsoft.com/en-us/azure/service-bus-messaging/message-transfers-locks-settlement

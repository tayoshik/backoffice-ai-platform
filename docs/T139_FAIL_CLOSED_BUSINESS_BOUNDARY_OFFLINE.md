# T139 -- Fail-Closed Business Action Boundary (offline reference)

**T139 status:** independent synthetic contract tests; NOT production integration, NOT a real Defender attestation. Azure formal ST: 0/20. All documents remain PENDING_SCAN. PRODUCTION RELEASE: NO_GO. PR #12 remains Draft and unmerged.

## Goal and prior independent evidence

The prior T133-T136 WSL2 replay succeeded on the user's local machine (reported exit code 0, six independent replays). T137 pins source bytes, SHA-256, Blob Version ID, Blob ETag, Cosmos Document/Outbox, candidate event, Blob tags and mock Monitor log. T138 stores one untrusted scan candidate per document version in a single-host SQLite replay ledger, with a durable PREPARED state and no automatic recovery. These tests do not authenticate Microsoft's actual Defender scanner, validate live Azure RBAC, or create a trustworthy production release authority.

The highest-priority unresolved defect remains the T136 quarantine-container API content-write permission, classified as `HOLD_DESIGN_CONTENT_WRITER`. T137 and T138 are not wired into the T118 Web/API/Worker. The T137 synthetic Blob Version ID is absent from earlier T129/T131 durable schemas. No actual end-to-end application integration is claimed.

## Implementation

`product/boai/fail_closed_boundary.py` implements `OfflineFailClosedBoundary`, using **actual code calls** into T137 `reconcile_case` and T138 `DurableReplayGuard.activate/observe`, with nine *injected fake* read-only probes: source, Blob HEAD, Blob content, Cosmos Document, Cosmos Outbox, scan candidate, Blob tags, Monitor log, and identity. Probes are not Azure requests or signed attestations. A `ProbeContract` requires a complete set; a synthetic readback must match the pinned document ID, Blob version, source digest, ETag, and `CORRELATED_UNATTESTED`. Unknown fields, omitted probes, incorrect identities, failures, and fabricated verified/clean flags are rejected. This input comparison is not a trust anchor because callers can forge the entire fixture.

After an initial complete readback pass, the boundary calls T137's real synthetic evidence binding. It accepts only `EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD` as a *candidate eligible for local recording*, not as proof of safety. A local T138 ledger activates/pins the candidate and attempts `observe`. Duplicates, future/older versions, replay conflicts, corrupted journal, lock contention, and PREPARED crash ambiguity are held. After recording a candidate, the nine probes are reread to catch mocked time-of-check/time-of-use changes. This may leave a recorded **candidate** in local SQLite, but no business action is attempted.

`attempt_business_action(action, executor, ...)` runs the above checks and always denies. The supplied executor is **never invoked** even for a fully consistent case or caller-supplied claims of `signed`, `Owner`, or `verified_clean`. This reference denies all publication-sensitive operations: document release, copy to processed storage, search indexing, AI summary creation, ready notification, mark scan clean, Service Bus Complete, automatic DLQ redrive, and download exposure. This is a **synthetic action boundary**, not yet an installed gateway inside the T118 runtime.

All output states preserve `publisher_attested=false`, `defender_verified_clean=false`, `document_release_authorized=false`, `document_state=PENDING_SCAN`, `search_index_authorized=false`, `summarization_authorized=false`, `business_action_authorized=false`, `broker_settlement_authorized=false`, `automatic_dlq_redrive=false`, `azure_environment_verified=false`.

**Expected output for a fully matching synthetic candidate:** `HOLD_AUTHENTICITY_UNAVAILABLE`; never `CLEAN` or `GO`. The T138 durable SQLite journal can contain a candidate, but no search document, copied Blob, or released file is produced by this stage.

## Verification scope

`product/tests/test_t139_fail_closed_boundary.py` introduces 186 deterministic discovered unit tests, including 9 readback stages multiplied by 12 independent failure kinds; nine post-readback race mutations; nine protected action denials; T137 bad evidence, T138 duplicate and injected crash/restart; fake authorization; SQLite tampering, lock contention, and fail-safe output flags. Each invocation uses a poison `Mock` executor which raises if reached, proving no business executor is called within the test fixture.

Commands in the checkout:

    cd product
    python3 -m unittest discover -s tests -p 'test_t139_fail_closed_boundary.py' -v
    python3 -m unittest discover -s tests -q

A portable carry-forward ZIP includes frozen T138 plus source/tests for T133-T139. Its read-only SHA/CRC manifest and two independent replays are checked outside the repository; GitHub CI is independently required for the full product suite.

## Limitations / STOP conditions

- Not wired to the T118 HTTP/API/Worker code; no actual publish/index/summarize/search path was exercised.
- No signed Defender attestations, reliable remote authorization, genuine Azure topology, live Cosmos CAS, live blob versioning, network fault injection against real Azure services, or distributed leases.
- T138 SQLite has single-host integrity checks but is not an append-only tamper-resistant distributed record.
- Fake readback contract is necessarily forgeable. Matching it proves only software behavior under synthetic inputs.
- No automatic publication, threat clearance, broker settle or DLQ replay; no Azure environment or Azure login is needed.
- T136 `HOLD_DESIGN_CONTENT_WRITER` remains OPEN, as do Version ID schema migration and real Web/API/Worker wiring.

## Next priority (ranking #8): T140

Define a cross-source evidence aggregator/decision engine with explicit mock-evidence provenance, source collision rules, and conservative handling of missing/contradictory independent channels. Do **not** transform correlated simulated claims into authenticated Defender clearance. Then integrate the deny-by-default action adapter into the real offline T118 runtime as a separately gated follow-up.

## References

- Event Grid at-least-once and out-of-order delivery: https://learn.microsoft.com/en-us/azure/event-grid/delivery-and-retry
- Service Bus message settlement: https://learn.microsoft.com/en-us/azure/service-bus-messaging/message-transfers-locks-settlement
- Blob index tags / ETag caveat: https://learn.microsoft.com/en-us/rest/api/storageservices/set-blob-tags

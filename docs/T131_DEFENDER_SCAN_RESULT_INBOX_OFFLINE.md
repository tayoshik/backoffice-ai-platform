# T131 — Defender for Storage Scan-Result Candidate Inbox (Offline Reference)

**Release status: NO-GO. Formal ST: 0/20. Real Azure calls: NOT EXECUTED.** Draft PR #12 stays open and unmerged. T131 remains disconnected from the T118 SQLite Web/API/Worker product.

## Purpose

T130 durably dispatched a `SCAN_REQUESTED` Cosmos Outbox item to Service Bus `document-jobs`. T131 adds a **separate** consumer reference for the Terraform `scan-results` queue and for the Event Grid schema `Microsoft.Security.MalwareScanningResult`. It does not treat an event claiming `No threats found` as verified antivirus attestation or authorize document access.

Official protocol references:

- Defender for Storage scan-result Event Grid schema: https://learn.microsoft.com/en-us/azure/defender-for-cloud/defender-for-storage-configure-malware-scan
- Event Grid system-assigned delivery identity: https://learn.microsoft.com/en-us/azure/event-grid/deliver-events-using-managed-identity
- Service Bus Peek-Lock protocol: https://learn.microsoft.com/en-us/rest/api/servicebus/peek-lock-message-non-destructive-read
- Service Bus Complete (HTTP 200): https://learn.microsoft.com/en-us/rest/api/servicebus/delete-message
- Lock loss, duplicate deliveries and DeadLetter: https://learn.microsoft.com/en-us/azure/service-bus-messaging/message-transfers-locks-settlement

## Exact implemented boundary

`product/boai/scan_results.py` offers `DurableScanResultInbox` and `classify_event` using **only Python stdlib**.

1. Require a T130 `DISPATCHED_VERIFIED` case. Re-read Cosmos Document+Outbox; require pending scan / dispatched outbox; rerun T129 full-blob SHA-256 readback and verify Blob HEAD ETag. No source byte payload is placed in the journal.
2. Restrict broker source to `scan-results` queue and exact expected Event Grid topic ARM resource ID. Use non-destructive HTTP `POST .../messages/head`; recognize 204 as empty and 201 as one locked message. Reject malformed BrokerProperties, expired lock, invalid lock token or delivery count outside configured 10. Ignore any untrusted Location URL; `ServiceBusRest.complete` constructs a queue-local locked message path.
3. Validate one strictly parsed Event Grid record (single element array or object): event type, supported schema version, topic, subject, Blob URI with no query/SAS, Blob ETag against the HEAD response, bounded UTC timestamps, 64-hex SHA-256 against the immutable source hash for scanned-result branches, scan-result detail types, and unique event ID. `Not Scanned` requires a reason; it cannot be classified as clean.
4. Distinguish `NO_THREATS_CANDIDATE`, `MALICIOUS_CANDIDATE`, `NOT_SCANNED_CANDIDATE`, `SCAN_ERROR_CANDIDATE`. **All four are untrusted candidate observations**. The contents of an Event Grid JSON message, a configured topic string, a matching ETag, and a Service Bus delivery are **not cryptographic evidence of the original Defender publisher**.
5. Save immutable candidate metadata (source case, event/message ID, SHA-256 of raw JSON and classification) in a 0600-permission local SQLite journal; the raw payload is not stored. State `EVIDENCE_SAVED` is committed before `SETTLEMENT_INTENT`, which is committed **before** a broker `DELETE`/Complete. Only an HTTP **200** can mark `SETTLED_EVIDENCE_UNATTESTED`. Lost Complete acknowledgement or a crash leads to `SETTLEMENT_INTENT` and **no automated retry**.
6. A redelivery with an identical event or a competing scan event is treated as duplicate or conflict. No further Complete is attempted automatically. For malformed, stale, contradictory, unbound or unauthorized events, the item is left unsettled for broker redelivery and operator investigation, **never** silently marked safe.
7. `scan_clean`, `publisher_attested`, `document_release_authorized` and `automatic_dlq_redrive` are always `false`; the Cosmos document is deliberately retained in `PENDING_SCAN`. No UI release, `processed` Blob move, index update, antivirus clearance, DLQ redrive, cloud deployment, or Azure ST is performed.

## Interpretation warnings

- This is **local single-host** SQLite serialization with `flock`, not a multi-replica coordinator or Azure Change Feed listener. A privileged attacker may alter the unsigned local journal; production evidence must be protected independently.
- This module assumes a separate approved Azure Event Grid publication path and a scoped Service Bus receiver. **Those identities, network exceptions, Defender settings and real events have not been attested in this turn.** A true production clean verdict requires an independently verified publisher identity and data-plane result (for example, appropriately authorized Blob scan-result tags with version checks), plus formally approved policy.
- Retaining invalid messages without settling can cause repeated deliveries and eventually DLQ under `max_delivery_count`; operators must monitor DLQ and investigate. **No automatic DeadLetter operation** is implemented.
- The timestamp policy is intentionally fail-closed: reject events older than 24 h or future by more than 2 min. Very delayed genuine events will require manual review.
- Race conditions across distributed workers and event replay after the seven-day broker duplicate-detection window remain open. At-least-once delivery is expected.
- `No threats found` is merely the **payload's claim** and is explicitly distinct from “Defender authenticity verified”.

## Offline validation

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t131_scan_results.py' -v
python3 -m unittest discover -s tests -q
PYTHONPATH=. python3 - <<'PY'
from boai.azure_rest import azure_readiness
s=azure_readiness()
assert s['defender_scan_evidence_inbox']=='OFFLINE_CANDIDATE_ONLY_NOT_CONNECTED'
assert s['defender_verified_clean']=='NOT_IMPLEMENTED'
assert s['signed_st']=='0/20' and s['release']=='NO_GO'
print('SCAN_RESULT_CANDIDATE_ONLY_NO_GO=PASS')
PY
```

T131 adds **65 synthetic tests**; cumulative full product suite is **449/449 PASS** in the local offline execution. All network transports and scanned results are deterministic fakes; no real Azure credentials or resources were accessed.

## Next priority (T132)

Establish **independent origin and scan evidence attestation** using an actual Defender-enabled Azure account, with approved Event Grid publication identity and an independently authorized Blob tag/index read, then separately implement a safe document transition using Cosmos ETag CAS, explicit authorization and a bounded replay ledger. A real Service Bus receiver and secured deployment would require an authenticated runtime, permission review and controlled Azure test. Do not count local tests as formal ST.

### T118 inherited regression fixture correction

The earlier T118 HTTP ZIP replay test intermittently returned 409 when a ZIP fixture was regenerated across the DOS/ZIP two-second local timestamp boundary. The bytes were no longer identical, so the idempotency guard correctly refused a replay. The **test fixture only** now pins each ZIP entry timestamp to a fixed 2024 value; no production idempotency logic was weakened or changed. One new regression checks stable bytes and timestamps. Total offline tests: **449** (T131 65, preexisting 383, deterministic fixture 1).

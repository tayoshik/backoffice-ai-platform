# T130 — Durable Outbox-to-Service-Bus Dispatch, Offline Protocol Reference

**Status: OFFLINE REFERENCE ONLY.** No live Azure, Defender or end-user identity operations took place. T118 Web/API/Worker is not wired to this module. Formal system acceptance **ST 0/20**; release **NO-GO**. Keep Draft PR #12 unmerged.

## 1. Purpose and source lineage

T127 added one Cosmos DB NoSQL same-partition Document+Outbox creation batch; T128 added staged Block Blob upload and complete SHA-256 readback; T129 combined their outcomes via a durable single-host SQLite journal. T130 accepts **only a verified T129 case**, then attempts to send its pending `SCAN_REQUESTED` Outbox record to the Terraform-provisioned Service Bus `document-jobs` queue. The queue already has duplicate detection enabled and a seven-day detection history. **Duplicate detection is time-limited and does not provide a durable exactly-once guarantee.**

References (official Microsoft documentation):
- https://learn.microsoft.com/en-us/azure/architecture/databases/guide/transactional-out-box-cosmos
- https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-rest-send-entra-token-how-to
- https://learn.microsoft.com/en-us/azure/service-bus-messaging/duplicate-detection
- https://learn.microsoft.com/en-us/azure/service-bus-messaging/message-transfers-locks-settlement
- https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-dead-letter-queues

The existing infrastructure contract is `infra/terraform/workload/data_services.tf`: Cosmos database `backoffice`, container `document-outbox`, partition key `/partitionKey`, and Service Bus `document-jobs` queue. The existing `scan-results` queue and Defender Event Grid path are *not* implemented in this module.

## 2. What is implemented

1. T129 `DurableIntakeSaga.verified_binding()` checks a `COMMITTED_VERIFIED` journal state, all immutable binding fields, **actual Blob readback SHA-256**, and both Cosmos records. It returns metadata, never source bytes or scan approval.
2. T130 `DurableOutboxDispatcher.register(dispatch_id, source_case_id)` validates an identity, reserves the outbox row in a local 0600 SQLite journal and rejects a duplicate claim or source rebind. The queue is restricted to `document-jobs`; this is only a local single-host uniqueness guard, **not** a distributed lease.
3. On the first eligible `resume()`, both records are read and compared to immutable IDs, partition, source hash and Blob identifiers. `Document.status` must be `PENDING_SCAN`, `Outbox.status` must be `PENDING_DISPATCH`, and neither delivery marker nor payload content may claim a clean scan. The journal commits `SEND_INTENT` with `PRAGMA synchronous=FULL` **before** a broker POST.
4. Send via `ServiceBusRest.send()` with stable `BrokerProperties.MessageId = outbox.id` and a bounded structured `SCAN_REQUESTED` payload containing IDs and SHA-256 only. **An exact HTTP 201** is required to persist `BROKER_ACK`. Broker acceptance is **not consumer completion**.
5. After broker acceptance, re-read the records and require an ETag. Journal `CAS_INTENT` **before** the Cosmos `replace_if_match` (HTTP `PUT` with `If-Match`). Write `status: DISPATCHED`, `dispatchedMessageId`, `dispatcherCaseId`, and `deliveryEvidence: BROKER_SEND_ACK_ONLY`. Read the fixed-ID pair again; only a matching marker advances to local `DISPATCHED_VERIFIED`.
6. On a lost broker response, process crash immediately after `SEND_INTENT`, rejected broker acknowledgement, or missing evidence, **never perform a second broker POST automatically**. On an unknown Cosmos CAS response, read-only recovery can establish an existing marker, otherwise remain in manual review; **no second conditional PUT automatically**.
7. `classify_scan_or_dlq_observation()` provides a pure, passive classification of caller-supplied delivery counts and scan-result/DLQ labels, **always** returning `scan_clean: false`, `document_release_authorized: false`, and `dlq_redrive_authorized: false`. This does not authenticate event origin, read a DLQ, settle, re-drive, or release a quarantined Blob.

The state sequence is: `REGISTERED -> SEND_INTENT -> BROKER_ACK -> CAS_INTENT -> DISPATCHED_VERIFIED`. `SEND_INTENT` and `CAS_INTENT` are durable no-blind-retry barriers: a power loss *before* issuing the call can still result in a deliberate false-unknown case, requiring explicit external review. A broker ACK can precede an unsuccessful Cosmos marking step: such an outbox may remain `PENDING_DISPATCH` and requires an operator-approved recovery protocol before other senders attempt it.

## 3. Security and safety invariants

- No plaintext source-document bytes are placed in the Service Bus JSON body.
- `MessageId` equals the immutable Outbox ID, but duplicate detection is only a **bounded broker convenience**, not a replacement for an idempotent consumer or indefinite deduplication.
- A malicious or accidental change to the Cosmos partition key, content hash, document/outbox reference, Blob identity, event type, status or case marker is rejected or put into manual review before new sending.
- There is **no Service Bus consumer**, message `Complete`, authenticated Defender scan-result processor, cryptographic event attestation, scan clearance, `processed` Blob move, automatic DLQ replay, or approved end-user access in T130.
- Journal 0600 permissions, no-follow creation, exclusive flock and immutable hash evidence are local safeguards only. The journal is **not signed**, not protected against a privileged administrator rewriting content plus digest, and cannot coordinate multiple hosts.
- In all test outputs, `release=NO_GO`, `scan_clean=false`, `consumer_processed=false`; the `DISPATCHED` Cosmos status names **send acceptance**, not downstream delivery or successful malware inspection.

## 4. Offline reproduction

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t130_outbox_dispatch.py' -v
python3 -m unittest discover -s tests -q
PYTHONPATH=. python3 - <<'PY'
from boai.azure_rest import azure_readiness
state = azure_readiness()
assert state['servicebus_outbox_dispatch'] == 'OFFLINE_PROTOCOL_ONLY_NOT_CONNECTED'
assert state['signed_st'] == '0/20' and state['release'] == 'NO_GO'
print('T130_OFFLINE_ONLY_NO_GO=PASS')
PY
```

T130 adds **65 tests** for source verification, immutable binding, stable IDs, full restart after ACK or CAS, loss-before/loss-after-send, false-positive broker status, missing ETag, ETag compare-and-swap, partial Cosmos records, concurrent local lease, tamper detection, pre-accepted/changed scan states, outbox message marker conflict, DLQ and scan-result triage, and continued release guard. **No credentials or cloud calls are used.** Total cumulative local suite: **383** tests.

## 5. Remaining work, prioritized

**P0:** Build an Azure-deployed distributed lease/change-feed dispatcher (or another durable distributed coordinator), with idempotent consumer and time-independent message deduplication. Prove the Cosmos ETag lifecycle, actual 201 Broker acknowledgement, Event Grid/Defender provenance and the `scan-results` flow in a controlled Azure environment. Confirm network and Managed Identity RBAC without `az login` on the user device.

**P0:** Separate `SCAN_REQUESTED` (an outgoing work request) from *verified Defender scan result* (incoming evidence). Implement a fully authenticated, replay-resistant scan-result chain; only that chain may move a document out of quarantine.

**P1:** Service Bus Peek-Lock consumer with explicit Complete/Abandon/DeadLetter, poison-message operations and signed, retention-aware DLQ handling. Add concurrency, retry delay and deduplication window tests plus real failure injection.

**P1:** Integrate the actual T118 Web/API/Worker with T128/T127/T129/T130. Add end-to-end telemetry and correlation IDs; formal ST signoffs remain 0/20 until real acceptance tests run.

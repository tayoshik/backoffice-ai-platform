# T113 — Actor matrix integrity and Worker fault-injection reference contract

**Status: DESIGN / OFFLINE SYNTHETIC TESTS ONLY / NO REAL SUT TESTS / RELEASE NO-GO**

## 1. Purpose, baseline, and provenance

T113 is stacked after the T112 source binding readiness branch, not on `main` and not in the T111 HCL branch directly. No existing T97/T106/T107 test matrix, source files, or Terraform definitions are edited or replaced.

The T112 baseline commit is `4de01ddf8e16c0963f970b307234d958e5509f45`, in Draft PR #6 (based on Draft PR #5). Original product Web/API/Worker implementation has **not** been located or authenticated; the repository contains Terraform definitions and design-only actor scenarios. No test account, real bearer token, Azure subscription, physical iPhone/Android, real source manifest, or approval signoff is supplied.

The project has 78 requirements, 14 departments × three provisional roles = 42 synthetic actors, three browser emulation profiles, and 84 summary variants. REQ-072/073 access policy and its classification scheme are **not approved**. The 83/100 HCL maturity score is unchanged; the release decision stays **NO-GO** and formally approved real-product ST remains **0/20**.

## 2. Reuse historical design cases; distinguish coverage from execution

| Existing source | Contract grid | Design IDs | Real-product evidence |
|---|---|---:|---|
| `assurance/actor_tdd/actor_cases.mjs` | 42 × 9 | 378 | `NOT_EXECUTED` |
| `assurance/actor_tdd/web_sso_scenarios.mjs` | 42 × 3 profiles × 3 operations | 378 | `NOT_EXECUTED` |
| `assurance/actor_tdd/api_delegation_scenarios.mjs` | 42 × 3 profiles × 4 operations | 504 | `NOT_EXECUTED` |
| **Total distinct case IDs** | Three different design catalogs | **1,260** | **zero real-product results** |

`assurance/t113_actor_readiness.mjs` checks the **existing** definitions for exact complete grid, unique actor/case ID, departmental roles, denial expectations and unexecuted/unapproved markers. It fails if the source claims an unauthorized 200 for a foreign-document IDOR case, silently upgrades a test status to PASS, or removes mandatory approval/evidence terms. This is a **design integrity gate**, not execution of 1,260 requests.

Tests check both correct inputs and deliberate catalog manipulation: 12 Node built-in test cases, no new runtime package.

### Evidence obligations for eventual Web/API and signed ST tests

1. Approved canonical REQ-072/073 role+department+document ACL policy; approved classification and rights semantics (provisional roles are not accepted as policy).
2. Independently verified mapping of each ACT-ID to an authorized Entra test principal; mapping is confidential, **not** committed to the repository.
3. Authenticated client identity and `iss`, `aud`, `scp`, `azp`, `sub` (and appropriate tenant/subject checks), verified at the API authorization boundary, not only through UI redirects.
4. For `NO_API_BEARER_DENIED`, 401 with no data. For foreign and revoked IDOR, 403/404 with no body, count, facet, existence hint or reusable cursor leakage. `OWN_DOCUMENT_USER_DELEGATED` returns 200 only when currently authorized.
5. Real API events correlated to sanitized browser traces, document classification, explicit authorization outcomes, zero unauthorized side effects, signed reviewer approval, and actual device/browser details. Emulation is not a physical mobile device test.
6. No raw access/refresh tokens, user identifiers, production endpoints, private IPs, tenant IDs, or classified document excerpts in GitHub/CI evidence.

## 3. Worker reference model — what it does and does not demonstrate

`assurance/t113_worker_reference.py` is deliberately named **reference**, not production implementation. It defines a minimal proposed single-process state machine; 24 Python unit tests exercise synthetic failure injection. The model refuses processing without clean source-attested scan state, correct Blob version/ETag/digest, a fictional verified publisher, current lease epoch, expected CAS revision, and a non-deleted document.

The proposed transition path is:

```text
NEW / QUARANTINED
   -> VERIFIED_CLEAN_SCAN (trusted publisher + exact source version / ETag / digest)
   -> FENCED_WORKER_CAS_COMMIT (atomic document update + outbox row)
   -> IDEMPOTENT_OUTBOX_DISPATCH
   -> SEARCH_VISIBLE_ONLY_WHILE_CLEAN_AND_NOT_DELETED
```

Safety branches: fake/missing scan -> DENY; malicious/conflicting scan -> QUARANTINE; stale epoch / CAS mismatch -> REJECT; crash **before** atomic commit -> retry with no side effects; crash **after** commit before Service Bus settlement -> safe redelivery; duplicate message/scan -> idempotent; source mutation -> re-scan required; deletion -> tombstone; repeated poison messages -> DLQ; manual DLQ replay -> approval and current epoch required.

This exercise does **not** implement Azure Service Bus locks/settlement, Cosmos DB partition/transaction semantics, an authenticated Defender publisher, Event Grid delivery, Search ACL epoch, real application source, or actual distributed atomicity. It does not prove the proposed model matches the application, which remains unprovided. All synthetic tests must be reported as `REFERENCE_MODEL_PASS`, **never** `REAL_SUT_PASS`.

### Individual fault-injection acceptance obligations for a future real implementation

| Fault class | Failure to inject | Required proof in authorized nonproduction environment |
|---|---|---|
| Scan | missing/malicious/conflicting or untrusted scan | no OCR/AI/summary/index side effect; verified scan and Blob version/ETag must match |
| Replays | duplicate `MessageId` / redelivered scan result | one business output per logical document generation; no double-cost/notification |
| CAS | two workers race with the same `_etag`/revision | exactly one winning conditional commit, loser rejected and retried safely |
| Fencing | worker lease lost during processing | old epoch cannot commit, even when a stale message is redelivered |
| Crash A | crash before durable state+outbox commit | no partial output; correct redelivery and retry |
| Crash B | crash after commit but before `Complete` | redelivery cannot duplicate downstream effect |
| Dispatch | send succeeded but ACK/settlement lost | idempotent target or compensating durable dedupe; preserve causal trace |
| Poison / DLQ | repeated failure + operator-authorized replay | DLQ visible + alerted; no automatic unsafe replay; repeatable approval trail |
| Change/delete | Blob edited or tombstoned during processing | old scan invalid, stale index results/metadata hidden, tombstone cannot resurrect |

**Important:** Service Bus Peek-Lock can redeliver; duplicate-detection windows cannot substitute for consumer-side idempotence. Cosmos ETags support optimistic concurrency but do not provide a cross-Service-Bus distributed transaction. See official Microsoft guidance:

- https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-message-loss-and-duplicates
- https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-dead-letter-queues
- https://learn.microsoft.com/en-us/azure/cosmos-db/database-transactions-optimistic-concurrency

## 4. Deterministic offline commands (no Azure, identity, or dependencies)

```bash
node --test tests/test_t113_actor_readiness.mjs
python3 -m unittest discover -s tests -p 'test_t113_worker_reference.py' -v
node scripts/check_t113_actor_readiness.mjs > /tmp/t113_actor_design_audit.json
python3 scripts/check_t113_worker_reference.py > /tmp/t113_worker_reference_scope.json
```

Both JSON outputs explicitly state `NOT_EXECUTED`, `0/20` or `NO_GO` and do **not** permit execution or approval. No `terraform plan/apply/destroy`, auth to Azure, production access, or external service is executed.

## 5. T114 entry conditions and user-input dependency

**No user action is necessary to review this PR or reproduce its synthetic tests.** For the next real-product stage, the application owner must supply an authorized source repository/ZIP and signed source-to-build mapping. A reviewer must approve the canonical REQ-072/073 policy and synthetic actor-to-Entra bindings. After authorized nonproduction services are available, test runner adaptors can capture redacted actual Web→API/Worker evidence, with no intentional unapproved attempts to access production or other-user data.

Follow-on work without product access may strengthen the evidence schema and test adapter, but must remain labeled design/offline. Do not merge stacked Draft PRs or assert release readiness based solely on these checks.

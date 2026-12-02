# T149 — Synthetic summary scheduling, rate limits and cost reservations (offline)

**Scope: DENY ONLY / Python stdlib / 100% synthetic inputs.** The implementation is **not** a production summarization Worker, not a model gateway, not a price-list calculator, not an authenticated quota service, and not an Azure resource. All resulting records remain `PENDING_SCAN`, release `NO_GO`, Azure system test `0/20`.

## Baseline

T147 defines 14 department × 3 audience × 2 maximum-character variants (84 in total). T148 compares source-line SHA and text from an explicitly marked synthetic test source against a deterministic extractive reference; it cannot measure LLM hallucination, real privacy leakage or document grounding. T149 **reuses the actual T147 Variant and T148 generate_and_review functions**, and never calls a model or touches user documents. T148's local WSL full run was reported as completed on 2026-11-27, exit code zero, with its full inherited suite and two independent 259-case runs. The reported Windows JSON file is not accessible through this runtime; those results are recorded as a user-provided assertion rather than newly inspected JSON.

## Durable scheduler and controls

`product/boai/offline_summary_scheduler.py` implements `DryRunLimits` and `OfflineSummaryScheduler` with atomic SQLite `BEGIN IMMEDIATE`, durable metadata-only jobs, a monotone injected synthetic clock, replay-safe request IDs, lease fencing and idempotent retries.

| Control | Default synthetic threshold | Behavior |
|---|---:|---|
| Outstanding jobs across departments | 12 | `HOLD_BACKPRESSURE` at ceiling |
| Outstanding jobs per department | 4 | `HOLD_BACKPRESSURE` at ceiling |
| Dispatch starts per rolling 60s, total | 6 | `HOLD_GLOBAL_RATE_LIMIT` |
| Dispatch starts per rolling 60s, department | 2 | `HOLD_DEPARTMENT_RATE_LIMIT`; other departments can proceed |
| Hypothetical global committed reservation | 120,000 micro-units | `HOLD_PROJECTED_BUDGET` |
| Hypothetical department reservation | 20,000 micro-units | `HOLD_PROJECTED_BUDGET` |
| Maximum attempts | 3 | `SIMULATED_DLQ`; **no automatic redrive** |
| Lease validity | 30 injected-clock seconds | Expired / superseded token rejected |

The integer estimate uses an intentionally rough formula: `ceil(source_bytes/4) + ceil(summary_limit/4)` multiplied by a configured integer micro-unit factor. **These units are not currency, tokens, Azure prices or billing evidence.** Reservations count queued, leased and simulated-done work and are not double-counted on replay. Abandoned or terminal DLQ items no longer consume the hypothetical reservation; there is no live charge/refund settlement. Rate-limit dispatch attempts are counted on acquisition. A simulated failure reschedules with bounded exponential delay.

Only 14 eligible department heads are retrieved per claim, rather than materializing the entire runnable queue. This bounds memory during dispatch, but SQLite query cost and real multi-process throughput have not been load tested. The local file is created with mode 0600, and symlinks/hardlinks/unsafe permissions are rejected. This is **not** a distributed lease or a signature-backed audit ledger; its clock can be forged by the local operator and a privileged writer can tamper with the SQLite store.

## Explicit denied effects

Every response sets `model_invoked=false`, `actual_cloud_cost_measured=false`, `actual_tokens_billed=false`, `authorization_granted=false`, `summarization_authorized=false`, `document_release_authorized=false`, `business_policy_approved=false`, `defender_verified_clean=false`, `azure_environment_verified=false`, `document_state=PENDING_SCAN`, `formal_st=0/20` and `release=NO_GO`. The durable table stores only source SHA-256 and metadata; no document bytes, candidate summary text, token/secret, prompt or credentials. A source must pass T148 synthetic marker, SHA and citation checks before entering a queue.

Crash testing uses injectable `before_commit` and `after_commit` exceptions. These are **not a true process-kill or power-loss experiment**. Duplicate request replay is idempotent; the same request ID with altered source hash, audience, class or owner is rejected. An expired lease cannot complete, fail or publish a synthetic summary. Clearing all states is not performed automatically. No model executor is provided.

## Tests and counts

`product/tests/test_t149_offline_summary_scheduler.py` has **159 tests**: **84** independently named T147 variant jobs and **75** focused checks including restart, hard quota/rate ceilings, cross-department fairness, spoofed actor, invalid data, canary marker, budget replay, stale leases, retry backoff, DLQ and SQLite metadata integrity. Together with T147's 101 and T148's 158 tests, the **T147–T149 portable differential suite has 418 cases**. The T149 159 cases are not requirements, not real UAT users, and not billable LLM calls.

Commands for this local isolated tree:

```bash
cd product
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -q
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_t149_offline_summary_scheduler.py' -q
```

## Remaining blocking requirements

1. Approved quotas, provider-specific live token counting, real spending/cost monitors, authenticated clocks, tenant-wide distributed admission controls, and operational alerts.
2. Authenticated Entra identities, real T118 Web/API/Worker submission and cancellation integration, T148 quality acceptance and business-approved REQ-073 classification.
3. T136 quarantine Blob content-writer design HOLD, real Defender evidence, safe release CAS, and publication/index/summary effect authorization.
4. Azure full ST 0/20 and production `NO_GO`; no physical-device UAT claimed.

**Next priority T150 (rank 18)**: ACL-change and policy-revision invalidation propagation across search/summary/tag caches and API session boundaries; keep the integration/approval blockers visible.
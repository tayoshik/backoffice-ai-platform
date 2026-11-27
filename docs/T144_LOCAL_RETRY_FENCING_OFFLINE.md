# T144 — Local T118 retry fairness, lease fencing and crash recovery (offline)

**Scope:** Python stdlib / local SQLite only. Azure, Entra, Defender, real scanning, release authorization, RBAC policy approval, and actual distributed broker coordination remain **UNVERIFIED**. Formal ST **0/20**, document `PENDING_SCAN`, Production Release **NO_GO**. Work is added to the existing Draft PR #12; the PR stays unmerged.

## Pinned starting point

GitHub Draft PR #12 T143 head `4d6a347c8c33829432bf47c9d018bdace62c3c5e`. The actual `product/boai/core.py` and `product/boai/bulk.py` implementations were inspected directly. T118 local state `PENDING_DEV_SCAN` is a synthetic preview workflow, **not** authenticated Defender status; the security evidence reference state is `PENDING_SCAN`. These two values are never equated.

## Two correctness gaps and direct source changes

1. **Head-of-queue exhaustion starvation.** Before T144, `core.claim_job` and `bulk.claim_item` selected one eligible head, discovered that attempts had already reached the limit, marked that head terminal and returned `None` without considering any subsequent eligible row. A client interpreting `None` as idle could stop or defer work unnecessarily. Both functions now atomically retire **all currently eligible** exhausted rows in the existing SQLite `BEGIN IMMEDIATE` transaction **before** selecting the earliest eligible row with remaining attempts. Delayed items and non-expired leases are untouched. This is a single-host fairness/correctness improvement, not a distributed or liveness guarantee.
2. **Expired-token failure accepted.** Before T144, `core.fail_job` and `bulk.fail_item` checked status and token but did not check the lease deadline. T144 also checks `lease_until > now` before permitting a failure to requeue or terminally fail an item. An expired worker cannot alter the state even before a replacement has claimed it; reclaim after timeout still follows the existing normal claim path.

The two *existing* modified files are `core.py` and `bulk.py`; additional tests, workflow, and documentation are added separately. Unrelated business/authorization and scan gates remain unchanged.

## New independent read-only recovery state audit

The **portable-only** `product/boai/retry_recovery_audit.py` (distributed in the accompanying ZIP; **not yet committed to GitHub**) inspects the actual local T118 SQL schema and checks basic record coherence: SQLite `quick_check`, known states, source hashes, deleted-byte purging, single job per document, staged-file digests, imported links, lease token invariants, attempt bounds and expired/exhausted work candidates. The output contains counts and reason codes only, not source bytes, filenames, actor IDs or document identifiers. It never updates SQLite, claims a job, repairs a row, settles a broker message, or releases a document. A coherent snapshot yields `RECOVERY_METADATA_CONSISTENT_UNATTESTED`, which is **not** permission to do anything.

The tool is a bounded, single-host offline reference. A snapshot that changes concurrently is not transactionally pinned by this read-only inspector. Its hashes are **not signatures**; a database operator able to rewrite both bytes and digests could forge a self-consistent snapshot. Azure and production APIs are not tested.

## Tests and success criteria

- `product/tests/test_t144_recovery_audit.py` (portable ZIP only): **79 portable tests**, including 61 individually named mutations against a realistic SQLite fixture. These run offline with T133–T143 portable source files and no Azure/T118 checkout.
- `product/tests/test_t144_runtime_fencing.py`: **18 repository-based integration tests** directly exercising the actual T118 `core.py`, `bulk.py` and `formats.py`. These run in GitHub CI and are not falsely claimed to run from the portable ZIP.
- All previously shipped T143 tests remain unchanged. Local portable tests have 5 pre-existing explicit T118-source SKIPs, which remain 5, not resolved by T144.
- New GitHub Action checks the 18 real-runtime tests and the complete product `unittest` suite; other workflows must also pass. An offline PASS never closes the formal Azure 20-test acceptance program.

## Limits / next step

This stage does not fix the unapproved REQ-073 classification model, the T136 quarantine content-writer threat, missing authoritative Defender identity, real T118 Web/API/Worker security gate wiring, production retry orchestration, or Cosmos/Service Bus exactly-once delivery. Next: **T145, priority 13 — no-release publication gate / CAS enforcement at the real local application boundary**, without granting a release where attestation is missing.
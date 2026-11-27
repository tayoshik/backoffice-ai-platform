# T140 -- Multi-evidence reconciliation and local receipt chaining (offline)

**Result scope: OFFLINE SYNTHETIC ONLY.** No actual Defender publisher attestation; no live Azure, no signed audit anchor, no real Web/API/Worker integration. Formal Azure ST 0/20; `PENDING_SCAN` invariant; **PRODUCTION NO_GO**. Draft PR #12 remains unmerged.

## Priority and inherited source

This addresses unresolved priority 8 from the previously ranked 100 issues. The previous T139 source baseline is Git commit `20a5627359e2c08e792d6f3c299bdbfac982df81`. T133--T139 remain untouched. T139 alone checked nine readback stages, invoked T137's binding and T138's durable one-candidate replay gate, and withheld all nine business actions. T140 calls the prior real Python reference functions rather than trusting arbitrary stage names:

- **T135** `audit_delivery_route` checks exact-scoped Event Grid and Service Bus IAM snapshots;
- **T136** `audit_tag_rights` checks quarantine Blob tag/content writer and Shared Key/SAS claims;
- **T137** `reconcile_case` compares source bytes, Blob Version ID and ETag, Cosmos Document/Outbox, event, tag and independent mock log;
- **T139** `OfflineFailClosedBoundary.inspect` invokes T137 again and the **T138** durable replay journal, withholding business actions even for corroborated records.

The stage contracts are checked before appending a receipt. If any stage is missing, confused with another document, escalates its own `publisher_attested`/`release`/`search`/`tags_immutable` claims, is stale, malformed or fails, T140 returns `HOLD_*` and does not append a *T140* receipt. T138 may have already recorded a local candidate at the post-readback stage; this is still **not** a business action. T136's actual HCL `HOLD_DESIGN_CONTENT_WRITER` is explicitly preserved: a synthetic policy claiming that post-upload access is well-scoped does **not** cancel the observed Terraform content-write risk.

A cross-source pin checks that the T137 topic/subscription equals the T135 route, the T136 quarantine Storage Account ARM ID has the same account/subscription, the T136 tag observation matches T137's original SHA-256 and Blob ETag, and the candidate remains `PENDING_SCAN`. Untrusted source claims cannot promote a document to `CLEAN` or `RELEASED`.

## Tamper-evident *local* receipts, not tamper-proof logs

`product/boai/evidence_chain.py` implements `OfflineEvidenceChain` and `OfflineReceiptChain`. A successful *synthetic correlation* returns only `EVIDENCE_CHAINED_UNATTESTED_DESIGN_HOLD` and appends a metadata-only SHA-256 receipt. The receipt stores eight source-family digests (source, Blob, scan candidate, tags, Monitor, route IAM, tag-rights IAM and case metadata), exact stage statuses, T136 design risk, source case digest, document ID and Blob Version ID. No file bytes, Azure tokens, raw logs or user document content are written in receipts.

Each canonical JSON receipt is chained as `SHA256("T140-RECEIPT-v1\\0" + sequence + "\\0" + previous_hash + "\\0" + payload)`, with the genesis SHA represented by 64 zeros. A SQLite metadata head is committed atomically with each receipt. On every open/read/append, chain consistency, sequence continuity, stored columns, canonical JSON schema, and SQLite integrity are checked. A missing or modified local row, conflicting duplicate, invalid schema, unsafe file permission, symlink/hardlink, lock conflict or a mismatching separately supplied expected head rejects the operation. `before_commit` faults roll back; `after_commit` faults produce an uncertain result, and a repeat of the same document version cannot silently append another receipt.

**Critical trust limitation:** an attacker with database write access can rewrite the entire chain **and its local head** consistently. The local chain alone cannot authenticate or prevent that. An exported head pinned *independently under separate custody* can detect rollback/rewriting, but the demonstration has no real independent custodian, HMAC signing key, immutable storage or authenticated external anchor. The returned SHA-256 is an auditable consistency value, **not a security signature**. Acknowledging this limitation is mandatory. The synthetic T135/T136 inventory may also be spoofed or incomplete.

Only one host/process-at-a-time SQLite with advisory filesystem locks is covered. No distributed coordination, remote lease, Event Grid/Service Bus settlement or Azure authorization is implemented.

## Failure injection and tests

The new standalone T140 test suite covers SHA-chain generation and reopening, explicit external anchor matching, metadata/receipt tampering, deletion/truncation, full wipe versus independently retained head, symlinks, filesystem modes, concurrent lock contention, injected crashes before/after commit, T138 restart/replay, loss or corruption in every one of nine readback sources, forged IAM/rights/case flags, conflicting source-account/topic/subscription/Blob versions, missing or malicious scan evidence, deliberately unsafe public/local keys, and denial of each business effect.

To run in the repository checkout:

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t140_evidence_chain.py' -v
python3 -m unittest discover -s tests -q
```

These are offline Python stdlib tests with deterministic synthetic inputs and no Azure credentials. The full GitHub CI and independently re-extracted ZIP results must be reported separately from actual system testing.

## Remaining risk and next priority

The user-approved target is OFFLINE-READY; there is no Azure live environment for this project. **T136 quarantine content writer remains a documented DESIGN HOLD**, T137 Version ID fields have not been integrated into older T129/T131 production schemas, and T139/T140 reference gates are not yet wired to actual T118 Web/API/Worker routes. T140 cannot close formal ST, authorization or approval gates and cannot make production release GO.

Next highest priority **9**: freeze the REQ-072/REQ-073 confidentiality taxonomy and an offline enforceable role/department/classification policy, with explicit **business-owner approval still unverified**. Then priority 10: cross-surface ABAC and revocation, priority 11: T118/T127--T140 mock integration. Do not repeat T133--T139 already successful offline research.

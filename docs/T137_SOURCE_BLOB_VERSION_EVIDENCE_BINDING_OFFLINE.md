# T137: Source, Blob Version, Cosmos and scan-evidence binding (offline reference)

**Target:** OFFLINE-READY, with real Azure environment excluded. **Formal ST 0/20. Production NO-GO.** Draft PR #12 must remain unmerged. Only synthetic case records and mock observations are evaluated.

## Objective

Extend T129-T136's offline contracts so one immutable *test* case identifies original source bytes and digest, a specific Blob Version ID and ETag, Cosmos Document and Outbox records, a T131 candidate event, a T132 index-tag observation, and a T133/T134 independent log claim. The reconciler must fail closed on changed bytes, wrong Blob version, stale events, tampered tags despite unchanged ETag, mismatched Cosmos _etag/dispatch or cross-document evidence.

The module `product/boai/source_version_gate.py` is **pure, read-only Python stdlib**. It does not contact Azure, obtain Managed Identity credentials, sign attestations, persist durable journals, write Cosmos, move blobs, publish a document, or approve a scan.

## Evidence and constraints

- `CasePin` carries a source and dispatch case ID, a document and outbox ID, a partition key, a unique Blob URI, the original SHA-256 and size, the Blob ETag and **Blob Version ID**, frozen Cosmos Document/Outbox ETags, event/message IDs, scan time and correlation ID, a frozen tag fingerprint and expected audit source IDs. It is immutable as a Python dataclass, **not cryptographically protected or independently stored**.
- `reconcile_case` demands separate source and Blob *bytes* and hashes them. Both must equal the pin; a quoted ETag alone does not prove content identity. This is capped at 2 MiB for test-fixture safety, **not the real product's upload ceiling**.
- Two HEAD snapshots must identify the same URI, Blob Version ID, ETag and length. A replacement that keeps a matching source SHA but changes Version ID is a HOLD. Without versioning and a returned Version ID, the test refuses to infer one. Existing T129/T132 did not pin the Blob Version ID; schema/adapter integration remains pending.
- Cosmos Document and Outbox are separately checked for the same partition, Blob ID, version and source digest. The Document must remain `PENDING_SCAN`; the Outbox must be `DISPATCHED`, have its fixed dispatched message ID and preserve its pinned `_etag`. This models conditional-update observations, not an actual Cosmos CAS.
- A strict JSON Event Grid claim is compared to the topic, subject, Blob URI, ETag, original SHA, scanner result and correlation ID. Event JSON does **not** include a reliable Blob Version ID in the T131 schema. It must be bound through other independent source and Blob observations; Event Grid payload equality **does not authenticate a Defender publisher**.
- The mock settled T131 inbox must store the same raw-event SHA-256 and event/message/case identity. T137 models an *additional* `blob_version_id` journal field, which T131's real reference journal has not yet been migrated to carry.
- Two bounded, already-parsed tag read snapshots must have the original Blob Version ID, exact result/time tags, and match the **externally pinned test fingerprint**. `Set Blob Tags` changes neither Blob ETag nor Last-Modified; two identical ETags cannot prove tags were not forged. The pin itself is an untrusted test input; a privileged actor who rewrites both pin and tags can evade synthetic corroboration.
- Independently supplied T132 and T134 results must remain `MATCHED_UNATTESTED` and `CORROBORATED_UNATTESTED`. The T133 `evaluate_origin` function is called on exactly one synthetic log claim; any missing/duplicated/contradictory log holds. The existing Log Analytics result does not contain a Blob Version ID and cannot by itself attest that version.
- The frozen current Terraform's `api_blob_contributor` grants Blob content write on `quarantine`. `audit_quarantine_hcl` therefore returns `HOLD_DESIGN_CONTENT_WRITER`. On fully matching synthetic data, the final state is deliberately **`EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD`**, *not* a clean/approved scan. Unrecognized HCL is also a HOLD.

## Never-release invariants

For every branch: `publisher_attested=false`, `defender_verified_clean=false`, `document_release_authorized=false`, `document_state=PENDING_SCAN`, `azure_environment_verified=false`, `tags_immutable=false`, `etag_proves_tag_integrity=false`.

The only "consistent" conclusion concerns user-supplied fixture consistency. Real identity, authentic Defender scans, actual Azure versioning, end-to-end Web/API/Worker integration, external tamper-resistant evidence anchoring and a safe post-upload sealing mechanism are **not verified**.

## Tests and verification

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t137_source_version_gate.py' -v
python3 -m unittest discover -s tests -q
```

T137 adds 106 deterministic fixture tests covering source/Blob byte replacement, missing/wrong Blob version, changed ContentLength, Cosmos ID, partition, `_etag`, outbox dispatch, replay/stale/future/mismatched events, malformed JSON, inbox SHA mismatch, tag mutation with unchanged ETag, false publisher attestation and log contradictions.

## Priority after T137

- T138: cross-case replay, causal ordering and durable deduplication semantics, with crash/retry and response-loss injection.
- T139: consistent fail-closed behavior across asynchronous components.
- Remaining T136 design hold: post-upload sealing and restricted content writer are not yet implemented in the live product or Terraform; preserve HOLD.

## Official Azure Storage references

- https://learn.microsoft.com/en-us/azure/storage/blobs/storage-manage-find-blobs
- https://learn.microsoft.com/en-us/azure/storage/blobs/versioning-overview
- https://learn.microsoft.com/en-us/rest/api/storageservices/get-blob-properties
- https://learn.microsoft.com/en-us/rest/api/storageservices/get-blob
- https://learn.microsoft.com/en-us/rest/api/storageservices/set-blob-tags

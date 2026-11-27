# T132 — Independent Blob Scan-Tag Corroboration (Offline Reference)

**Release: NO-GO. Formal ST: 0/20. Real Azure: NOT EXECUTED.**

## Goal and inherited state

T131 safely saves Event Grid Defender scan-result **claims** received through Service Bus. A matching event is not authenticated publisher evidence. T132 adds an independently obtained Azure Storage Blob Index Tag **corroboration** step. It does **not** convert tags into a trusted Defender signature, and it does not implement document release.

The reference uses T131 `DurableScanResultInbox` and the existing T129/T130 immutable binding. It remains separate from the T118 local Web/API/Worker runtime.

## Implemented protocol

1. The T131 evidence must have settled its `scan-results` broker message and remain in `SETTLED_EVIDENCE_UNATTESTED`. A response lost at settlement, malformed event, conflict, or absent event blocks further action.
2. Re-read the canonical Cosmos Document and Outbox. Verify `PENDING_SCAN`, verified dispatch state, original source content SHA-256 using the T129 Blob byte-readback mechanism, plus Blob HEAD ETag.
3. Issue an independent, identity-authorized read to a **fixed** Azure Storage account/container and blob ID: `GET /quarantine/<blobId>?comp=tags`. The injected `AzureRest` uses the Blob-specific Managed Identity token audience. No SAS URL, client-provided destination, or redirect is used.
4. Parse only a bounded, DTD-free `Tags/TagSet/Tag/Key/Value` XML grammar. Reject duplicate keys, unknown nesting, invalid encoding, oversized responses, missing tags, and unexpected statuses.
5. Require the Defender scan-result and scan-time tags, check the UTC time within the configured window, and compare the scan-result claim against T131's immutable event classification. Re-HEAD the exact Blob after the tag read; changed ETag blocks evaluation.
6. Store the event and tag-content SHA-256 (not the raw event or tag XML) in an owner-only `0600` SQLite journal under a file lock. Identical re-observations are idempotent; any later contradictory tag evidence is blocked, not overwritten.
7. For a consistent claim and tag, record `MATCHED_UNATTESTED`. For Malicious, Not Scanned, Error, unknown, stale, or conflicting results, record a `HOLD_*` state. All response fields `publisher_attested`, `defender_verified_clean`, `document_release_authorized` remain `false`; the Cosmos document remains `PENDING_SCAN`.

## Security and authenticity warning

Azure Blob Index Tags **are mutable**. A principal authorized to modify Blob tags can forge a `No threats found` tag even when no Defender scan occurred. Neither a managed-identity read of tags nor agreement between an Event Grid JSON event and tags proves the original publisher. These tags are merely corroborating signals.

Before production document release, implement a **separately authenticated origin trust chain** (e.g. Azure IAM restrictions on Event Grid publishers, approved identity-bound delivery and independently protected Defender Log Analytics evidence), controlled RBAC/ABAC authorization, time-bound and version-bound release decisions, and Cosmos ETag compare-and-swap with appropriate rollback and audit. **Do not implement automatic release solely based on T132.**

The `GET ?comp=tags` reader requires `Microsoft.Storage/storageAccounts/blobServices/containers/blobs/tags/read`, a scoped identity authorization and private network access. Use independent review of tag **write** permissions; built-in `Storage Blob Data Owner` includes modification rights. The T132 timestamp and exact index-tag key naming must be checked against the live storage account and scan configuration before changing this reference to an integrated component.

## Verification

- **65 new deterministic tests**, covering successful corroboration without release, non-clean tags, stale/missing tags, forged/mutated tags, ETag races, unknown/malformed broker evidence, request URL restriction, authenticated token audience, XML parser DTD/duplicate limits, journal tamper and restart behavior.
- Total: **514/514 offline tests PASS** in the local environment.
- Dedicated CI: `T132 independent Defender Blob scan-tag corroboration (offline only)`.
- No Azure CLI, credentials, real scanning, Entra SSO, native Azure security alerts, proof of publisher origin, live receiver, real Azure Blob tag read, or actual change of document visibility was tested.

## Further work (T133)

Independently verify authenticated Defender source using approved Azure Defender/Log Analytics evidence and restricted identities. Validate IAM paths with the owner, then design a replay-safe human-authorized release gate as **a separate** CAS operation, with concrete Azure UAT evidence. Formal ST remains **0/20**, Release **NO-GO**.

## Microsoft documentation

- Introduction to Defender for Storage malware scanning: https://learn.microsoft.com/en-us/azure/defender-for-cloud/introduction-malware-scanning
- Get Blob Tags REST API: https://learn.microsoft.com/en-us/rest/api/storageservices/get-blob-tags
- Set Blob Tags and access control: https://learn.microsoft.com/en-us/rest/api/storageservices/set-blob-tags
- Azure Blob index tags permissions: https://learn.microsoft.com/en-us/azure/storage/blobs/storage-manage-find-blobs

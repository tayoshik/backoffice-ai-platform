# T128 — Restartable Azure Blob Block Upload over Python stdlib HTTPS REST (offline)

**Classification: offline protocol implementation, not integrated or deployed. Release NO-GO.**

## Existing evidence and deployment alignment

T127 introduced a Cosmos DB `Document` + `Outbox` same-partition REST batch in `boai/azure_rest.py`; that adapter remains disconnected from the SQLite Web/API/Worker. T128 introduces a separate bounded Azure Blob staging protocol in `boai/blob_blocks.py`, also not wired to the running product. The Terraform workload defines the private `quarantine` Blob container alongside `processed` and `audit-evidence`. These are approved architectural intentions, not deployed configuration evidence.

The T127 source snapshot is SHA-256 pinned in the portable T128 ZIP. Existing T127 atomic-outbox tests remain intact and the new module adds 57 independent synthetic tests. Source/tests were never run against live Azure endpoints and no user credentials were acquired.

## REST operations and safety boundaries

`BlobBlockUpload(AzureRest(managed_identity), account, 'quarantine')` uses a restricted account/container/blob-name grammar and the Blob Managed Identity audience `https://storage.azure.com/`. Storage account and container names use Azure-specific DNS naming restrictions; metadata keys use the Azure-valid identifiers `sourcesha256` and `uploadid`. The host is constructed from the validated account name; no caller-provided full URL, SAS, proxy, arbitrary redirect, or authorization-header override is permitted. Transport uses the existing redirect-denying, TLS-verifying `UrlLibTransport`. Request bodies and responses are limited; all tests inject in-memory protocol doubles instead of sending actual HTTPS traffic.

| Phase | Azure Blob REST method | Control |
|---|---|---|
| Plan | Local regular file read | Per-file SHA-256 + Content-MD5, SHA-256 + MD5 per block; 64 MiB / 256 blocks upper bounds |
| Freeze | `save_plan` / `load_plan` | Manifest created once with `0600` permissions, exclusive create, no overwrite; symlinks denied |
| Preflight | `HEAD /quarantine/{id}` | If a blob is committed, verify fixed metadata, ETag, block list and **all bytes** by ranged GET; mismatched blobs block writes |
| Resume | `GET ?comp=blocklist&blocklisttype=all` | Determine staged block IDs and sizes; unknown/mismatched blocks fail closed |
| Stage | `PUT ?comp=block&blockid={base64}` | Deterministic equal-size block IDs, Content-MD5 for transport, immutable source-hash check |
| Commit | `PUT ?comp=blocklist` | Ordered Uncommitted XML entries, `If-None-Match: *`, full-file MD5 property, source SHA-256 and upload ID metadata using Azure-valid keys `sourcesha256` and `uploadid` |
| Verify | `HEAD`, `GET` with `x-ms-range` and `If-Match`, then `HEAD` | Match size, metadata, ordered block list, per-block and full-content SHA-256, stable ETag |

The content checksum is SHA-256. MD5 is used only for Azure transport integrity and metadata compatibility and is *not* treated as collision-resistant authenticity. The server-supplied metadata is not accepted as proof of content: final readback checks actual bytes. A completed upload is idempotent: a fresh process uses the same fixed ID and manifest to verify the already committed blob, issuing no new PUT requests.

## Recovery and unavoidable caveats

- A lost Put Block response leaves an *uncertain staged block*. Re-running with the immutable manifest reads the uncommitted block list and stages only absent blocks; uncertain outcomes do not become success claims.
- A lost Put Block List response means the commit might already exist. The adapter returns `BLOB_COMMIT_OUTCOME_UNKNOWN_RECONCILE_REQUIRED`. An explicit later restart reads the committed blob with SHA-256 verification and returns `ALREADY_COMMITTED...` if it really exists; no blind commit retry occurs in the same call.
- A conflicting committed blob remains untouched. If an uncommitted block is poisoned or races with another writer, readback detects changed bytes, but the bad committed blob cannot be silently overwritten: operator-led quarantine repair is required.
- A source file may be changed between calls, but the file hash is checked before network access, each staged chunk is checked against its manifest, and the full source is checked again before commit.
- The 64-MiB prototype limit and 256-KiB blocks are local development limits. **This does not implement browser-to-server chunked uploads**, streaming directly from a browser, multiple concurrent writers with durable coordination, credential lifecycle, Defender malware scanning, Azure service-plane deployment or Cosmos transaction connection.
- Azure Blob block commitment and Cosmos outbox creation **are not an atomic cross-service transaction**. A compensating/orphan reconciliation process is needed before production onboarding.
- `If-None-Match: *` prevents deliberate overwriting of an existing committed blob; it does not reserve an uncommitted name against other writers. Names must be generated and owned under the application's document state machine.

### Restart procedure (operator-initiated future integration)

```python
from boai.azure_rest import AzureRest, ManagedIdentity
from boai.blob_blocks import BlobBlockUpload, create_plan, save_plan, load_plan

file_path = "/secure/quarantine/uploaded-source.bin"  # approved local source snapshot
manifest_path = "/secure/ledger/doc001.json"            # not a repository file
plan = create_plan(file_path, "doc001")
save_plan(plan, manifest_path)  # once only; O_EXCL protects an existing plan
uploader = BlobBlockUpload(AzureRest(ManagedIdentity()), "approvedstore", "quarantine")
result = uploader.resume_upload(file_path, load_plan(manifest_path))
# On restart, load the same manifest and invoke resume_upload again after reviewing errors.
```

This sample **cannot be executed successfully without an authorized Managed Identity, private network path and deployed Azure container**. It is shown to document the proposed calling contract, not as evidence of successful live upload. Do not upload real confidential documents during prototype validation.

## Test and review

```bash
cd product
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s tests -p 'test_t128_blob_blocks.py' -v
```

T128 adds 57 tests for immutable plans, path safety, source mutation, lost stage and lost commit acknowledgments, restart, wrong blobs, 401/403/409/429, malformed block lists, poison/stale chunks, wrong range responses, full SHA, ETag changes and maximum file size. Total local tests: **261/261**. All transport is synthetic. GitHub Actions separately re-runs the same tests after the PR push.

## Next engineering gates

1. Connect the authenticated API to persistent per-file upload intake and durable manifests. The browser/API path still has an 8-MiB whole-file limit; upload streaming is not delivered by this module.
2. Bind a verified `quarantine` Blob reference to Cosmos Document+Outbox while preserving idempotency across cross-service failure windows and cleaning up orphans.
3. Enforce real Defender scan-result verification and authorization before exposing content or publishing to Search.
4. Run live private-network Managed Identity integration tests including 429 backoff, ETag races, multi-process concurrency, lifecycle/TTL and storage cost controls.
5. Complete formal ST/UAT (currently 0/20); release remains **NO-GO**.

## Microsoft REST references (verified 2026-11-27)

- https://learn.microsoft.com/en-us/rest/api/storageservices/put-block
- https://learn.microsoft.com/en-us/rest/api/storageservices/put-block-list
- https://learn.microsoft.com/en-us/rest/api/storageservices/get-block-list
- https://learn.microsoft.com/en-us/rest/api/storageservices/get-blob-properties
- https://learn.microsoft.com/en-us/rest/api/storageservices/get-blob
- https://learn.microsoft.com/en-us/rest/api/storageservices/naming-and-referencing-containers--blobs--and-metadata

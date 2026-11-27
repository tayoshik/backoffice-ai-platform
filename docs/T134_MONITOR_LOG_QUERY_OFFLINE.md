# T134 — Offline Azure Monitor Logs Query Adapter (Defender corroboration)

**Release boundary: OFFLINE ONLY; Defender publisher attestation NOT IMPLEMENTED; document release DENIED; formal Azure ST 0/20; PRODUCTION NO-GO.**

## Why

T131 records an untrusted Event Grid scan-result claim from Service Bus. T132 independently reads mutable Blob Index Tags but retains `MATCHED_UNATTESTED`. T133 compares a *supplied* synthetic `StorageMalwareScanningResults` row and IAM snapshot and returns at most `CORROBORATED_UNATTESTED`. T134 adds the missing **bounded Azure Monitor REST request/response contract** as a separate standalone adapter, without real Azure access or signing.

## What is implemented

`product/boai/monitor_log_adapter.py` is a Python-stdlib-only offline protocol. Its `OfflineMonitorLogQuery` receives a pinned `OriginBinding` and previously checked T132 status. A caller injects a fake token provider and fake transport; there is deliberately **no actual network client** or actual Managed Identity acquisition. It:

1. Enforces a pinned workspace GUID that matches the document's pinned workspace identity and checks the prior `MATCHED_UNATTESTED`/`PENDING_SCAN` evidence before any token acquisition.
2. Builds an exclusively internal KQL grammar against `StorageMalwareScanningResults`, filtering by tightly validated correlation ID and storage account, projecting eleven explicit evidence columns, and taking at most nine rows to detect ambiguity.
3. Uses only `POST https://api.loganalytics.azure.com/v1/workspaces/{workspace_id}/query` with `Content-Type: application/json`, exactly `query` and `timespan: PT24H` in the body. No arbitrary URL, additional workspace, user-supplied KQL or redirect.
4. Calls an injected token provider with audience `https://api.loganalytics.io/` (OAuth scope equivalent `https://api.loganalytics.io/.default`); only synthetic tokens are used in tests. Tokens are not persisted or echoed in results.
5. Requires one HTTP 200 response containing exactly one `PrimaryResult` table and complete ordered/typed columns, at most eight rows, bounded 128-KiB JSON body. Rejects duplicate JSON keys, invalid UTF-8, duplicated/missing columns, wrong column types, non-string cells, errors and HTTP 200 `PartialError` replies.
6. Passes parsed rows into the T133 `evaluate_origin` function to compare ETag, Blob URI, CorrelationId, scan time, workspace, subscription, expected resource and scan-result claim. No rows, duplicates, non-clean results or different identities enter HOLD.
7. **Never sets `publisher_attested`, `defender_verified_clean`, or `document_release_authorized` true.** `document_state` always remains `PENDING_SCAN`. Even a successful result is `CORROBORATED_UNATTESTED` (offline simulated claim consistency).

## Evidence and limitations

- The `StorageMalwareScanningResults` table uses `No Threat Found` (log), distinct from Event Grid/tag string `No threats found`. It includes `ScannedObjectUri`, `ScannedObjectEtag`, `CorrelationId`, `ScanFinishedTimeUtc`, `ScanResultType`, `TimeGenerated`, `_ResourceId`, `_SubscriptionId`, `TenantId` (workspace GUID), and `StorageAccountName`.
- Actual authorization, identity binding, inherited/conditional RBAC, Azure diagnostic settings, immutable audit proof, Azure service availability, private network accessibility, log retention and genuine Defender scan results **cannot** be verified without an Azure environment.
- A simulated valid log row is **not** a signed source attestation. No document state transition or availability assertion is made.
- This module is not yet wired into the T118 Web/API/Worker or a source-pinned journal. Avoid deploying it or using it as a production virus-clean gate.
- The requested strict schema rejects partial responses even if some matching rows are present. This is intentional to favor safety over availability.

## Offline verification

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t134_monitor_log_adapter.py' -v
python3 -m unittest discover -s tests -q
```

T134 adds 60 deterministic tests. The T133+T134 self-contained replay runs 96/96 tests. The full product regression is evaluated in GitHub CI after publishing the T134 files.

## Next priority

T135: Review Event Grid custom-topic publisher privilege and Service Bus sender/receiver identity assignments and their possible inherited roles, using a deterministic **offline policy evidence** model. Real authorization remains unverified. Continue T136 with Blob tag writers and T137 with source/ETag/scan-time binding; no actual Azure operations.

## Source documentation (Microsoft Learn)

- https://learn.microsoft.com/en-us/azure/azure-monitor/logs/api/request-format
- https://learn.microsoft.com/en-us/azure/azure-monitor/logs/api/response-format
- https://learn.microsoft.com/en-us/azure/azure-monitor/reference/tables/storagemalwarescanningresults
- https://learn.microsoft.com/en-us/rest/api/logsquery/query/execute

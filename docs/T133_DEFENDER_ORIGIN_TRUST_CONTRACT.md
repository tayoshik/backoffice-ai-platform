# T133 — Defender scan-origin trust contract (offline reference)

**Status: T133 offline evidence contract only. Formal ST: 0/20. Real Azure: NOT EXECUTED. Release: NO-GO.** Draft PR #12 remains Draft and unmerged.

## Purpose and inherited guarantees

T131 received a Service Bus candidate Event Grid scan result and stored a SHA-256/settlement journal; T132 independently compared mutable Blob Index Tags with the candidate, resulting at most in MATCHED_UNATTESTED. No event/body, Blob tag, or self-reported log row can authenticate Microsoft's Defender scanner or the Event Grid publisher.

T133 begins the next priority with an offline-only log-origin corroboration reference and an exact-scope IAM policy *snapshot* analyzer. These are separate components, **not integrated into the T118 Web/API/Worker**. Never promote a consistent synthetic record into a genuine clean result.

## Identity and evidence trust chain

1. **Actual publisher path:** Defender for Storage service -> approved Event Grid custom topic, authorized to publish -> Event Grid delivery identity -> scoped Service Bus scan-results sender -> scoped worker/receiver.
2. **Event claim path:** T131 immutable candidate claim + Blob/Cosmos/outbox readback and original source SHA-256/ETag proof. These compare payload properties; do not authenticate publisher.
3. **Tag claim path:** T132 uses independent Blob tag GET. A Storage Blob Data Owner or other authorized tag writer can change values, so tags are not an immutable signature.
4. **Independent audit path:** trusted, separately authorized Log Analytics query of StorageMalwareScanningResults. T133 compares StorageAccountName, ScannedObjectUri, ScannedObjectEtag, CorrelationId, ScanFinishedTimeUtc, ScanResultType, TimeGenerated, _ResourceId, _SubscriptionId, TenantId (workspace GUID). A queried row may be delayed, missing, tampered, or injected outside this offline test. Treat matches only as corroboration.
5. **IAM path:** T133 assesses a *supplied* static role snapshot with exact queue/topic/storage scopes and named worker, delivery, publisher, scanner principals. Any unexpected, broad, duplicate, unknown/custom assignment or absent required assignment results in HOLD. The offline program cannot enumerate inherited grants, Azure RBAC conditions, role definitions, disabled identities, live Defender settings, or the trusted origin of the snapshot itself.

### Critical implementation detail

The Log Analytics table currently documents ScanResultType "No Threat Found" (capital T/F and singular Threat), while the Defender Event Grid JSON and Blob tag use "No threats found". The adapter deliberately accepts the table's exact documented string; arbitrary normalization is not permitted. Older BlobUri/BlobEtag log columns are deprecated in favor of ScannedObjectUri/ScannedObjectEtag.

Current implementation: product/boai/defender_origin_gate.py with OriginBinding, evaluate_origin and audit_iam_snapshot. It models a **single exact case** and **a single matching log row**. It does not call Azure, query Log Analytics, read real IAM assignments, verify credentials, or persist a signed attestation. All results preserve publisher_attested=false, defender_verified_clean=false, document_release_authorized=false and document_state=PENDING_SCAN. A matched record is CORROBORATED_UNATTESTED. A matching static IAM fixture is STATIC_IAM_CONSISTENT_UNATTESTED.

## Fail-closed tests

Tests include missing/duplicate rows, malicious/not-scanned/error results, wrong storage/blob URI (including added SAS query), ETag, correlation ID, resource/workspace/subscription, malformed timestamps, stale records, identity escalation attempts, malicious extra tag writer, broad scope, duplicate and custom-role grants. All are deterministic offline fixtures.

Run:

    cd product
    python3 -m unittest discover -s tests -p 'test_t133_origin_gate.py' -v
    python3 -m unittest discover -s tests -q

## Scope to complete in following priority stages

- Connect the pinned T131/T132 journals to the T133 case binding; preserve immutable raw event provenance without exposing payloads. Source of trusted case data must be independently reviewable.
- Add an offline Azure Monitor REST query contract with fixed workspace ID, Managed Identity audience, restricted KQL and bounded result envelopes; do not infer source authenticity from transport alone.
- Expand role analysis to include effective inherited scopes, custom role actions/dataActions, conditions, diagnostic settings and SecurityOperator/StorageDataScanner service identities.
- Review Event Grid source authorization and private-network exception: Defender scan-result delivery requires a custom topic capable of accepting Defender publishing, not an assumed fully private ingress.
- Authenticate any future real source only with separately protected, independently governed audit evidence and operator policy. No such real check can be completed without an Azure environment.
- Document release must be a distinct, human-authorized version-bound Cosmos CAS operation; T133 must never release anything.

## Official references

- Microsoft scan log schema: https://learn.microsoft.com/en-us/azure/azure-monitor/reference/tables/storagemalwarescanningresults
- Microsoft malware scanning configuration: https://learn.microsoft.com/en-us/azure/defender-for-cloud/advanced-configurations-for-malware-scanning
- Defender scan-result delivery: https://learn.microsoft.com/en-us/azure/defender-for-cloud/defender-for-storage-configure-malware-scan
- Defender for Storage overview: https://learn.microsoft.com/en-us/azure/defender-for-cloud/introduction-malware-scanning

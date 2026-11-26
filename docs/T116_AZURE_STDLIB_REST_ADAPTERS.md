# T116 — User-confirmed document ACL and Python stdlib Azure REST adapter contracts

**Status:** OFFLINE CODE + TESTS ONLY / AZURE NOT CALLED / NOT DEPLOYED / RELEASE NO-GO.

## 1. User decisions (2026-11-27)

- Document read policy: uploader (owner) and same-department manager can read; another actor in the same department requires an explicit READ grant from that department's manager; cross-department reads and grants are denied. This is the **user-approved product direction**; it is NOT a substitute for signed organization-wide REQ-072/073 policy, classification exceptions and human ST signoff.
- Production target: Azure Blob Storage, Cosmos DB for NoSQL, Service Bus, AI Search with Python **standard-library** HTTPS REST and Managed Identity. This is an architecture decision; actual runtime connectivity, provider support, API policies and Azure authorization have NOT been tested.

The T115 SQLite-only development build remains unchanged, loopback-only, and usable for its earlier 46 tests. The T116 module is *not plugged into* that application. The T115 synthetic actor login MUST NOT be promoted to real Entra identity. No Azure credentials, tokens, deployment values, real customer documents, or tenant identifiers are in this PR.

## 2. Adapter inventory (all protocol/unit simulation, not an Azure test)

| Module | Work performed | Safety boundary |
|---|---|---|
| `ManagedIdentity` | Acquires audience-specific tokens using trusted local `IDENTITY_ENDPOINT`/`IDENTITY_HEADER`, caches until near expiry; optional UAMI `AZURE_CLIENT_ID`. | No client secrets, no CLI, no global HTTP fallback; local broker only; never follow redirects. |
| `AzureRest` | Creates HTTPS-only requests to strictly defined `.blob.core.windows.net`, `.documents.azure.com`, `.servicebus.windows.net`, `.search.windows.net` suffixes. | No arbitrary endpoints, cross-service bearer reuse, redirects or secrets in exception messages; bounded payload and response. |
| `BlobRest` | `PUT` new quarantine blob with `If-None-Match: *`. | **Not malware scanning**; no read/publish operations exposed. Real Defender event and pinned blob version/generation are still needed. |
| `CosmosRest` | Create/get metadata in Terraform container partitioned by `/partitionKey`; ETag `If-Match` replace. | `atomic_document_outbox()` explicitly **BLOCKED**; two separate REST writes are not a Cosmos transactional batch. |
| `ServiceBusRest` | Send with `BrokerProperties.MessageId`, Peek-Lock receive, explicit lock-token complete. | Completion must happen **only after verified durable commit**; this is a raw protocol API, not a crash-safe Worker. No client-side retry that could claim exactly-once. |
| `SearchRest` | Query only candidate IDs, coarse department filter. | **Never expose candidates directly to the user**; recheck every result through authoritative Cosmos ACL. Search index schema, indexing and revocation propagation still missing. |

### Azure REST facts and sources

- App Service identity endpoint uses runtime `IDENTITY_ENDPOINT` and `IDENTITY_HEADER`: https://learn.microsoft.com/en-us/azure/app-service/overview-managed-identity
- Cosmos RBAC REST uses URL-encoded `type=aad&ver=1.0&sig=...`; the Terraform container partition key is `/partitionKey`: https://learn.microsoft.com/en-us/rest/api/cosmos-db/access-control-on-cosmosdb-resources
- Blob REST supports Entra bearer tokens with `x-ms-version`, `x-ms-blob-type`: https://learn.microsoft.com/en-us/rest/api/storageservices/authorize-with-azure-active-directory
- Service Bus supports OAuth REST Send and Peek-Lock / settlement, with at-least-once delivery: https://learn.microsoft.com/en-us/rest/api/servicebus/peek-lock-message-non-destructive-read and https://learn.microsoft.com/en-us/rest/api/servicebus/delete-message
- Azure AI Search REST uses token-based RBAC and index document queries: https://learn.microsoft.com/en-us/azure/search/search-security-rbac

## 3. How to verify (WSL, offline)

```bash
cd product
python3 -m unittest discover -s tests -p 'test_azure_rest.py' -v
python3 -m py_compile boai/azure_rest.py
```

No `pip install`, no Azure login, no Internet, and no Azure calls. A mocked transport and fake broker response are injected in all tests. The 46 original T115 local tests are also rerun on the unchanged source to verify regressions.

## 4. P0 blockers before any real nonproduction execution

1. Cosmos REST transactional batch requires a correct **atomic** document + outbox implementation and failure injection within one `/partitionKey` logical partition. The current module deliberately rejects this operation.
2. Authentic Defender for Storage scan result delivery: publisher principal, Event Grid transport, Blob generation/version/ETag and quarantine/processed policy must be independently proven. The current quarantine put is not approval to access or summarize the file.
3. Real Web→API delegated Entra user token, audience/issuer/scopes/sub validation, signed ACT-ID mapping and authoritative REQ-072/073 data classification/ACL policy; local HMAC synthetic tokens cannot replace this.
4. Cosmos authoritative authorization AND Search index authorization design, denial without hit counts/facets/cursors, ACL revocation propagation and independent audit.
5. Outbox dispatcher, Worker lease renewal, delivery-count processing, CAS fencing, post-commit/pre-ACK crash recovery, DLQ triage, source tombstone and search invalidate must be implemented and tested against an authorized environment.
6. Secure runtime deployment architecture, PRIVATE DNS/firewall endpoints, managed identity data-plane RBAC and real image digest/source attestation; approved nonproduction environment and independently signed Plan remain unavailable.
7. Cloud storage and Cosmos write sequencing, API authorization, search schema and role-sensitive 84 AI summaries must not be marked complete on the basis of these method-level mocks.

**Formal ST 0/20, HCL maturity 83/100 unchanged, release NO-GO.**

## 5. T117 entry

Next stage: implement a testable **Cosmos transactional-batch and durable outbox dispatcher** or, if the Cosmos REST surface does not provide the needed atomicity under approved constraints, keep the deployment blocked and review an alternate infrastructure integration. Do not expose the Azure adapters through Web/API/Worker until these P0 gates are resolved. Human approval for REQ-072/073 and Azure nonproduction testing is still required.

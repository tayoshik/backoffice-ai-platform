# Terraform dependency proposal - no infrastructure created

Priority order: Entra ID / RBAC; private Web/API with TLS; quarantined
Blob Storage with verified Defender/Event Grid events; Cosmos DB
document and outbox partition design; Service Bus queues and DLQ;
Container Apps worker with fencing epoch; AI Search with ACL-epoch
revalidation; Azure Monitor; independently authorized QA Observer.

Application-side security invariants, not satisfied by Terraform alone:
- Only current, trusted Clean scan results can start OCR/LLM/indexing.
- A trusted scan binds origin, blob version, ETag, digest and scan ID.
- Outbox replay never creates duplicate logical jobs.
- Expired workers cannot commit after their fencing token changes.
- ACL-revoked and deleted documents cannot reappear through retries,
  range reads, stale indexes, cursor totals, facets or snippets.
- Department and role come from verified identity claims, never from
  a browser-provided header.

fmt / validate / plan / apply / destroy: NOT EXECUTED.

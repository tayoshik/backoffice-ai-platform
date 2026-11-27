# T136 -- Blob Index Tag Writer Rights and Mutation Threat Audit (Offline)

**Scope:** static/synthetic audit only. No authenticated Azure, no real Defender scans, no document release. Formal ST 0/20; Production Release NO-GO. Draft PR #12 is retained as Draft.

## Baseline, rationale, and critical corrected assumption

T132 reads Blob Index Tags separately from the T131 scan-result event, compares source content SHA-256 and Blob HEAD ETag and returns at most `MATCHED_UNATTESTED`. T133-T135 add only synthetic audit corroboration and IAM-route checks. **Set Blob Tags does not update the Blob ETag or Last-Modified-Time.** An attacker with the ability to change tags may preserve the ETag and source SHA-256. A stable ETag around a tag read therefore proves neither tag immutability nor Defender authenticity. This limitation is included in new tests. T132 is not bypassed or changed.

Microsoft documents separate `Microsoft.Storage/storageAccounts/blobServices/containers/blobs/tags/write` data-plane authorization, Storage Blob Data Owner and custom roles, Shared Key, and SAS with `t` permission as relevant tag-write paths. Storage Blob Data Contributor is **not equivalent** to Storage Blob Data Owner for direct Set Blob Tags; however, it grants Blob content write permissions, which can permit content replacement and tag parameters on supported write operations. It remains a separate source-integrity exposure. With `allowSharedKeyAccess=false`, service and account SAS based on Shared Key are denied, but **user delegation SAS may still be valid**. Avoid claiming the SAS attack surface is eliminated.

## Implemented, strictly limited offline audit

`product/boai/blob_tag_rights_audit.py` implements a pure-Python `TagRightsPolicy`, `audit_tag_rights`, and `audit_quarantine_hcl` reference. Inputs are injected *synthetic* snapshots, never fetched from Azure. It pins the storage account ARM ID, quarantine container ARM ID, four distinct roles (uploader, worker, scanner, auditor) and management-group ancestry. Its supplied evidence records must enumerate every listed ancestor scope, principal, role definition/assignment, group/PIM/deny/delegation/SAS uncertainties, and storage credential settings.

It rejects unknown/custom role grants, expected role IDs presented with malicious permissions, owner/tag writer assigned to other actors, contributor/content writer grants, shared keys, account/service SAS, unaudited user-delegation SAS, conditional grants, inherited broad permissions, missing scope coverage, unknown identities, mismatched source hashes, and changed Blob ETags. The module cannot check **actual** User Delegation SAS tokens, role effectiveness, future policy changes or true Defender scanner identity. A seemingly consistent post-upload fixture yields only `STATIC_TAG_RIGHTS_CONSISTENT_UNATTESTED` and never Defender attestation.

### Confirmed repository design risk (not a deployed finding)

At T135 baseline commit `435ca99a8f2707f1c3cdebcdfe6df783b613ff4a`, the exact Terraform file `infra/terraform/workload/rbac.tf` has the `api_blob_contributor` role-assignment targeting `azurerm_storage_container.quarantine.id` with role `Storage Blob Data Contributor`. This is a **content-write privilege**, not proof of direct `tags/write`. `audit_quarantine_hcl` marks it as `HOLD_DESIGN_CONTENT_WRITER`. This does **not** assert that the API has actually written malicious tags or that the Azure resources exist. It suggests implementing a separately approved post-upload sealing/version-pinning handoff before any future release gate; this is a future design item, not a request to grant permissions or deploy Azure resources.

Also present: `worker_blob_reader` scoped to quarantine and `worker_processed_writer` scoped to processed. This is static configuration evidence only. The synthetic positive example models a **post-upload sealed** read-only uploader/worker and narrowly scoped scanner writer; this positive fixture **does not describe the current unmodified Terraform configuration**.

## Fail-closed guarantees

Every result has `publisher_attested=false`, `defender_verified_clean=false`, `document_release_authorized=false`, `azure_environment_verified=false`, `tags_immutable=false`, `etag_proves_tag_integrity=false`, and `document_state=PENDING_SCAN`. This is consistent even when an attacker changes tags without a detectable ETag change. Local data and synthetic credentials only; no network access. No state transition or document release operation exists in this module.

## Verification

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t136_blob_tag_rights_audit.py' -v
python3 -m unittest discover -s tests -q
```

76 deterministic new tests; independent standalone T133-T136 subset 253/253 PASS. CI verifies inherited HCL source Git blobs and executes the whole offline product test suite. Neither static Terraform verification nor CI success is an Azure-backed security approval.

## Remaining risks for T137 and later work

- T137: Verify immutable Blob/document/version identities, detect replacement, handle tag mutation independently of Blob ETag and source SHA-256.
- Review live-style IAM ancestry/group/PIM/custom role/user delegation SAS contracts and route stale-evidence behavior through a single fail-closed gate.
- Integrate the T131-T136 reference modules with the local T118 Web/API/Worker only after version-control, access-policy and operator-approval design is frozen.
- Real Azure and approved independent Defender audit attestation remain untested and **out of scope** for OFFLINE-READY.

## Microsoft references

- https://learn.microsoft.com/en-us/azure/storage/blobs/storage-manage-find-blobs
- https://learn.microsoft.com/en-us/rest/api/storageservices/set-blob-tags
- https://learn.microsoft.com/en-us/azure/storage/common/shared-key-authorization-prevent
- https://learn.microsoft.com/en-us/azure/storage/blobs/storage-auth-abac-security
- https://learn.microsoft.com/en-us/azure/role-based-access-control/built-in-roles/storage

# T141: Provisional confidentiality taxonomy and synthetic ABAC decision contract

**STATUS: OFFLINE REFERENCE PASSED / BUSINESS APPROVAL OPEN / T118 INTEGRATION OPEN / PRODUCTION NO_GO.**

No Azure/Entra/Defender interaction, no actual authorization, no signed corporate policy. The final project goal is OFFLINE-READY, not Azure production readiness; formal system tests are 0/20 and release is blocked. Draft PR #12 must remain unmerged until separately reviewed.

## Grounded source and limits

The source at Git commit `2b8250668fa9fe9fc6ed26ddc5b1e773f3424ad7` has `product/boai/core.py` Git blob `d7cf02148b9efd3ba8df2874300fa5f7666efc12` and `product/boai/auth.py` Git blob `2ed5ab56aea2882bcfb59b09d0371c086cd90b8a`. The local T118 `core.DEPARTMENTS` lists **14 departments**, `ROLES` lists **VIEWER, REGISTRAR, DEPARTMENT_MANAGER**, and initialisation seeds exactly **42 synthetic actor identities**. `document_acl` stores only READ, and the local `documents` table does **not** store approved confidentiality or approval metadata. `core._visible` permits same-department managers broad read access and grants via owner/READ ACL; there is no classification barrier. `docs/STATUS.md` explicitly says **REQ-073 canonical confidentiality scheme NOT APPROVED**, and historical T35 mock labels must not be automatically mapped to later draft labels. The exact canonical owner-approved requirement-level text for REQ-072 was not independently available here; do not invent it.

T140's `OfflineEvidenceChain` never provides Defender attestation or authorization. The T136 quarantine Blob content writer issue remains an unresolved DESIGN HOLD. This T141 reference does not change T118, T140, or Azure Terraform source.

## Draft-only classification, NEVER a canonical mapping

The new Python standard-library module `product/boai/provisional_classification.py` defines explicit **T141-only** labels:

| Synthetic label | Hypothetical modeling rule | Governance |
|---|---|---|
| `T141_DRAFT_INTERNAL` | Same department, per-document owner/manager/explicit metadata ACL; only non-content metadata, upload, and manager actions may *match* | **Unapproved**; never enforce |
| `T141_DRAFT_CONFIDENTIAL` | No implicit manager/owner exception; hold until a business-owned confidential workflow is approved | **Unapproved**; deny |
| `T141_DRAFT_RESTRICTED` | Complete hold; requires separate high-sensitivity signoff | **Unapproved**; deny |

There is **no** mapping from T35 labels, v0.7 drafts or any external information-classification standard, and no claim that these three labels are correct for the organization.

## Synthetic ABAC subject/object/action/environment contract

- **Subject:** Exact T118 roster ID (`ACT-01` ... `ACT-42`), immutable mapped department and role, active state, synthetic provenance and actor epoch. Caller-provided escalation of a role, department, tenant identity or epoch is held.
- **Object:** Explicit document ID, matching department/owner, draft classification, `PENDING_SCAN`, object version, ACL epoch and explicit read-grant tuples. Unrecognized/duplicate/cross-department ACL rows are held.
- **Action:** Closed operation vocabulary: `VIEW_METADATA`, `READ_CONTENT`, `SEARCH`, `SUMMARIZE`, `VIEW_TAGS`, `EDIT_TAGS`, `DELETE`, `MANAGE_ACL`, `UPLOAD`, `DOWNLOAD`.
- **Environment:** Revision 1 of the synthetic policy, matching actor/document/ACL epochs, draft classification source, `PENDING_BUSINESS_OWNER` approval status, and `scan_attested=false`. Forged approval or scan clearance is held.

A positive provisional match is named `POLICY_MATCH_DRAFT_ONLY` and is **NOT** permission to view, upload, delete, index or summarize. All decision branches have `authorization_granted=false`, `classification_canonical=false`, `business_policy_approved=false`, `document_release_authorized=false`, `document_state=PENDING_SCAN`, and `release=NO_GO`.

For draft-internal objects, `VIEW_METADATA` and `VIEW_TAGS` require the same department **and** owner, department manager, or matching explicit ACL; a viewer/registrar does not get a blanket department-wide grant. `UPLOAD` is only a candidate for registrar/manager. `DELETE` and `MANAGE_ACL` require a department manager (candidate only). All content reads, search, summarize, and download are held because no authenticated clean scan is available. `EDIT_TAGS` is held due to T136 risk. Confidential and Restricted always HOLD regardless of synthetically forged grants/roles.

The pure helper `remove_grant` increases the ACL epoch; a cached decision context is rejected until it is refreshed, and a refreshed context respects revocation. This does **not** mutate T118's SQLite ACL, Web/API sessions, search documents, worker, or audit ledger; cross-surface enforcement is later priority T142.

## Tests and traceability

- **882** direct matrix scenarios = 42 actors x 3 draft classes x 7 representative actions.
- **42** independent cross-department identity scenarios.
- **60** individually named tests covering role and department forgery, unapproved classification, invalid metadata/grant structures, session and ACL epoch changes, actor disable, tag-write denial, unauthorized upload/delete, scan attestation forgery, and executor non-invocation.
- **984** new offline tests; this is coverage of *synthetic input combinations*, **not 984 independent requirements, user devices, actual UAT participants or production assertions**.

T141 CI also loads the unchanged T118 `core` module from the actual repository and verifies its department/role tuple and missing classification fields in SQLite. The check records `HOLD_T118_CLASSIFICATION_NOT_INTEGRATED`. This is the next target, not an implementation success claim.

Standalone:

```bash
cd product
python3 -m unittest discover -s tests -p 'test_t141_provisional_classification.py' -q
python3 -m unittest discover -s tests -q
```

## Not implemented / approval blockers

1. Organization-approved classification taxonomy, mapping from historical T35 classifications, definitions of document ownership and delegation, and named business-owner approval.
2. Authentic subject identity and Entra token validation, group membership/HR joiners-movers-leavers, confidentiality clearances, and service principals.
3. Actual T118 Web/API/Worker, search, summary, tag and delete integration, server-enforced ABAC on every object and route, and revocation propagation.
4. Authorized Defender scan result and multi-evidence proof, T136 write-permission design risk, protected policy record custody, and all formal Azure system/UAT gates.

**Current max outcome:** `T141_PROVISIONAL_POLICY_TESTED_OFFLINE`; **REQ-073 business-policy approval remains OPEN**. Do not publish or promote a document.

## Next priority

T142 (rank 10): enforce an approved-simulation authorization interface consistently at Web/API/Worker/search/summary/tag/delete boundaries, and test ACL revocation / cached result invalidation without assuming the organization approved the T141 taxonomy. T143 (rank 11): integrate the T118 local app with Azure mock adapters T127-T140, preserving design HOLD and NO_GO.

## Reference principles (external, distinct from project policy)

- NIST SP 800-162 ABAC: https://csrc.nist.gov/pubs/sp/800/162/upd2/final
- OWASP Authorization Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html

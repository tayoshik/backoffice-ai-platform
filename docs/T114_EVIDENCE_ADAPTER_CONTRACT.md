# T114 — Fail-closed offline evidence intake for 42-actor API authorization and Worker faults

**State:** OFFLINE REFERENCE CONTRACT ONLY. **Product source: NOT VERIFIED. Real SUT: NOT EXECUTED. Formal ST: 0/20. Release: NO-GO.**

## 1. Objective, frozen inputs, and limits

T114 follows the T113 stacked Draft PR #7 at commit `48df2303cff72fe34a328d31398fe7f8eddf14d6`, itself stacked on T112 PR #6 and Terraform PR #5. The main branch, Terraform HCL, existing actor catalogs, T112 gate, and T113 Worker reference model remain unchanged. The target continues to be 78 requirements, 14 departments × three provisional roles (42 synthetic actors), three browser profiles, and 84 summary variants. REQ-072/REQ-073 rights and confidentiality labels are **not approved**. HCL maturity remains the previously reported 83/100 (not deployment percentage).

The actual Web/API/Worker application source and source-to-build mapping are not available in this checked GitHub repository. T112's source byte check and T113's synthetic reference tests must not be reinterpreted as product passes. This stage establishes a **strict serialized record format**, never performs HTTP calls or creates Azure resources.

## 2. Re-use of 1,260 design cases, without retesting them as real cases

The new Node registry generator imports and invokes the existing T113 design-grid audit:

| Design source | Cases | Meaning |
|---|---:|---|
| T97 | 378 | Actor × 9 synthetic security scenarios |
| T106 | 378 | Actor × 3 emulated browser profiles × 3 Web scenarios |
| T107 | 504 | Actor × 3 emulated browser profiles × 4 API scenarios |
| **Unique IDs** | **1,260** | Source-derived **design identities**; 0 real SUT passes |

The registry exports all 1,260 identifiers and an SHA-256 of the deterministic catalog JSON. The SHA is **not** a signed inventory and **not** an identity attestation. The evidence validator only interprets **T107 explicit API status expectations** (401 missing bearer; 403/404 with no restricted data for foreign/revoked; own-document 200 only with presently authorized actor). T97 and T106 remain design cases. It refuses to invent HTTP acceptance criteria for them.

## 3. Offline evidence envelope

Required top-level fields (all required, no unknown fields):

```
schema, origin, run_id, case_catalog_sha256, source_commit,
source_binding, policy_approval, actor_mapping_approval,
environment_approval, events
```

- `origin`: `SYNTHETIC_REFERENCE` or `NONPROD_OBSERVATION_CLAIM`; the latter is an **unverified assertion**, not proof of actual execution.
- `source_binding`: synthetic `NOT_VERIFIED`; for a nonprod claim, `SOURCE_BYTES_VERIFIED_OFFLINE` — T112's limited byte check, not an owner signature.
- `policy_approval`, `actor_mapping_approval`, `environment_approval`: synthetic `NOT_APPROVED`; for a nonprod claim, `APPROVED_CLAIM` only. Self-declared string fields are **never sufficient** to authorize a real run or release.
- `run_id`: `SYN-...` for synthetic or `OBS-...` for unverified observation; avoid user, tenant, or ticket identifiers in this public-facing file.
- `source_commit`: `null` in synthetic runs; 40 lowercase hexadecimal Git SHA in observation claims.
- `case_catalog_sha256`: exact currently generated source catalog digest; no manual substitutions.
- `events`: one or more sanitized structured records, each with one unique case ID.

Each event requires exactly `case_id`, `category`, `result`, `http_status`, `currently_authorized`, `restricted_content_bytes`, `metadata_items`, `side_effect_count`, `existence_hint`, `cursor_exposed`, `duplicate_business_outputs`, and `trace_sha256`. Raw JWTs, actor-to-Entra mappings, documents, response bodies, tenant IDs, user emails, personal data, IP/FQDNs, API URLs, and secret fields are **not allowed**. Unknown keys are rejected, duplicate JSON keys and non-finite numbers are rejected, JSON input is capped at 3 MB. SHA strings show only syntax/declared digest; they do not prove that raw evidence exists or is genuine.

In unauthorized T107 events, the validator requires the expected HTTP status, no claimed restricted content, metadata, cursor, existence hints, unauthorized side effects or duplicate outputs. A legitimate 403 response can contain a generic error message; `restricted_content_bytes` concerns forbidden document material, not all HTTP body bytes. For own-document 200 the event must explicitly claim current authorization, which still needs independent verification.

Worker event IDs are a separate **12-scenario proposed reference vocabulary** (scan authenticity, source mismatch, malware, CAS conflict, stale epoch, pre/post-commit crash, duplicate message, unapproved DLQ replay, source mutation, tombstone, unsafe dispatch). These are not production MessageIds. Matching a self-reported reference outcome proves only format and consistency, not Cosmos/Service Bus atomicity, Defender authenticity, or Search ACL correctness.

## 4. Results and hard acceptance boundary

| Input | Result | Real SUT claim | Release |
|---|---|---|---|
| No evidence | `BLOCKED` | `NOT_VERIFIED` | NO-GO |
| Well-formed synthetic fixture | `SYNTHETIC_ENVELOPE_CONSISTENT` | `NOT_EXECUTED` | NO-GO |
| Structurally valid nonprod observation claim | `INDEPENDENT_ATTESTATION_AND_ST_REVIEW_REQUIRED` | `UNVERIFIED_CLAIM` | NO-GO |
| Unauthorized data / metadata / cursor / duplicates | `BLOCKED` | `NOT_VERIFIED` | NO-GO |

`--enforce` **always exits code 2**, even when the synthetic schema check succeeds. This tool has **no pathway to issue formal ST PASS or authorize production release**. Signed, independently checked approvals, source→build/image binding, authorized actor mapping and policy, nonprod runner/operator identity, actual read-only logs and trace files, and accountable human signoff must be separately reviewed outside the repo.

## 5. Executable commands (no Azure, no credentials, no network)

```bash
node --test tests/test_t114_registry.mjs
python3 -m unittest discover -s tests -p 'test_t114_evidence_gate.py' -v
node scripts/export_t114_case_registry.mjs > /tmp/t114_case_catalog.json
python3 scripts/check_t114_evidence.py --evidence fixtures/t114_synthetic_reference.json
python3 scripts/check_t114_evidence.py --enforce  # EXPECTED exit 2, BLOCKED
```

These tests can run without Terraform or external packages; they require Python 3.10+ and Node.js with built-in test support. Do **not** commit `/tmp/t114_case_catalog.json` as real-evidence material.

## 6. Future approved nonproduction adapter procedure (not executed)

1. Identify the complete product Web/API/Worker Git source and binary/image digest (source-to-build signed provenance); run T112 gate; obtain independent source-owner attestation. A source SHA alone cannot establish which image is deployed.
2. Obtain formally approved REQ-072/073 policy, actor-to-Entra bindings for all 42 ACT-IDs and explicit security test authorization. Store identity bindings and tokens only in the authorized private test vault.
3. Record operator, change request, environment boundaries, consent and observer roles in a **private, signed run authorization**. Never run test HTTP requests or inject queue faults on production services.
4. Execute the existing T107 matrix against the authorized real API: no bearer→401; cross-department and revoked ACL→403/404 with zero forbidden material, hit counts, facets, cursors and side effects; own record→200 only when currently authorized. Capture anonymized correlation IDs and digest-only trace references; independently validate JWT issuer/audience/scopes/subject/client and actual API authorization decisions.
5. Execute T113 Worker fault obligations only in isolated nonprod with rollback: scan publisher validation; Blob generation pinning; CAS compare-and-swap races; expired lease epoch; crash before commit and after commit/before ACK; replay/duplication; DLQ controlled replay and tombstone/search invalidation. Correlate durable source/queue/Cosmos/search/outbox evidence with independent observer. A synthetic Worker model pass is insufficient.
6. Feed the **sanitized** envelope to this offline structural checker for preliminary triage. Validate trace hashes against actual private evidence, verify signers and source-to-build pins, review each failed/blocked case and complete separate authorized ST/UAT approval. Only that independent process can change formal acceptance state.

## 7. Known issues and T115 priority

P0: actual product repository/build provenance unavailable; REQ-072/073 policy and actor-to-principal mapping unsigned; no approved nonprod environment or actual JWT/API/Worker/Defender logs; formal ST 0/20. P1: physical iPhone/Android UAT, WORM/retention, AMPLS, DR and DLQ alarm. Do not work around absence of product access by generating simulated evidence and presenting it as a real pass.

**T115 entry**: obtain source owner/build digest and approval documentation for an authorized nonprod test runner. If still absent, improve evidence review checklists and test adapters only; do not repeat broad source searches unless new identifiers or access appear.

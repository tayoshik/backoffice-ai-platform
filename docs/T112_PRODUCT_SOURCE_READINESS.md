# T112 — Product-source binding and actor acceptance readiness

**Status: OFFLINE ASSURANCE ONLY / REAL PRODUCT TESTS NOT EXECUTED / RELEASE NO-GO**

## Source baseline

- Draft PR #5 head: `6d3d954e5842199f5c8cf7cfb535fcd501a68e98`.
- The audited Git tree has Terraform Web/API/Worker resources, the synthetic T97/T106/T107 actor test definitions, and skipped Playwright cases. It does **not** contain identifiable Web, API, or Worker product application implementation.
- The connected GitHub account's repository listing did not establish a second approved BackOffice AI product-code repository.
- `docs/STATUS.md` records the historical selected T35 mock result as 1,097 PASS. It is **not** real-system approval.

## Reuse instead of duplicating prior tests

| Existing design | Scope | Real SUT result |
| --- | ---: | --- |
| T97 `actor_cases.mjs` | 42 actors x 9 operations = 378 | NOT_EXECUTED |
| T106 `web_sso_scenarios.mjs` | 42 actors x 3 emulated devices x 3 operations = 378 | NOT_EXECUTED |
| T107 `api_delegation_scenarios.mjs` | 42 actors x 3 emulated devices x 4 operations = 504 | NOT_EXECUTED |
| T106/T107 Playwright specs | All test cases declared with `test.skip` | SKIPPED / NOT_EXECUTED |

Roles (`VIEWER`, `REGISTRAR`, `DEPARTMENT_MANAGER`) and the REQ-073 authorization/classification policy are provisional pending formal approval. The T107 denial expectation is 401 for missing bearer, and 403 or 404 without data for foreign/revoked documents. A permitted own-document read is conditional on current authorization; UI-denial alone is insufficient.

## T112 executable gate

`assurance/t112_source_binding.py` and `scripts/check_t112_source_binding.py` perform **offline source-byte checks only**. An operator must supply a separate authorized local Git checkout plus a manifest that pins the source commit, three components and SHA-256 of tracked product files. The gate verifies:

1. Exact Git HEAD and clean local worktree.
2. One or more tracked implementation entry files per Web, API, Worker (not HCL, docs, tests or assurance scripts).
3. File SHA-256, safe relative paths, no duplicate entries or symlink-based substitutions.
4. Required manifest structure and denial on missing/mismatching evidence.

Passing the gate means `SOURCE_BYTES_VERIFIED_OFFLINE`, **not** independent source ownership, signature validation, real SSO, API security, worker reliability, UAT or deployment approval. No credentials, network access, Terraform plan/apply or production operation is performed.

### Commands

Run the negative/positive **synthetic-only** unit tests:

```bash
python3 -m unittest discover -s tests -p 'test_t112_source_binding.py' -v
python3 scripts/check_t112_source_binding.py --enforce  # expected exit code 2: no product source
```

A product owner may later provide a nonproduction checkout, reviewed commit, and manifest. Example **shape only**, no claim that these source files currently exist:

```json
{
  "schema": "T112_SOURCE_BINDING_V1",
  "repository": "https://github.com/example/approved-product-source",
  "commit": "0000000000000000000000000000000000000000",
  "entries": [
    {"component":"web","path":"src/web/entry.py","sha256":"0000000000000000000000000000000000000000000000000000000000000000"},
    {"component":"api","path":"src/api/entry.py","sha256":"0000000000000000000000000000000000000000000000000000000000000000"},
    {"component":"worker","path":"src/worker/entry.py","sha256":"0000000000000000000000000000000000000000000000000000000000000000"}
  ]
}
```

```bash
python3 scripts/check_t112_source_binding.py \
  --source-root /approved/local/sut-checkout \
  --manifest /approved/local/validated-manifest.json \
  --enforce
```

The example is deliberately all-zero, not a valid manifest for a real checkout. **Do not upload secret credentials, raw JWTs, sensitive SUT logs or corporate tenant identifiers to GitHub.**

## P0 completion conditions for T113 and following

1. Acquire a legally accessible, authorized Web/API/Worker product source repository or a signed source archive; prove origin via independent owner attestation rather than just self-declared manifest hashes.
2. Approve canonical REQ-072/073 policy; bind all 42 synthetic ACT-IDs to authorized nonproduction Entra principals outside this repository.
3. Review user-delegated Web→API token forwarding, `iss/aud/scp/azp/sub`, document ACL decision and search metadata non-leakage.
4. Review Worker implementation for CAS, Outbox, Fencing, duplicate deliveries, poison messages, DLQ retries, scan ETag and idempotency; define fail-closed integration tests against nonproduction services.
5. Execute actor tests on approved real infrastructure with redacted, independently attributable results and negative authorization traces; record approved per-case ST decisions and human UAT separately.

If source and environment remain unavailable, the result stays `BLOCKED`, never Green. Product acceptance 0/20 and release NO-GO remain unchanged.

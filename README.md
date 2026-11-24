# BackOffice AI Platform — Azure architecture & assurance baseline

**Status: DESIGN CANDIDATE / NOT DEPLOYED / NOT FORMALLY APPROVED**
Initial version: 2026-11-24 (JST)

バックオフィスAI文書管理・要約基盤のAzure構成案と試験受入ゲートを、バージョン管理するための非公開リポジトリです。

## Scope

- 78 requirements; 14 departments × 3 roles = 42 personas
- PC, iPhone-equivalent, Android-equivalent browser emulation
- 84 summary variants
- REQ-073 authorization/classification specification remains **pending canonical approval**
- REQ-074 encryption/TLS/access audit is **design-only**; Azure acceptance has not been executed

## Baseline design

Private client connectivity → Application Gateway WAF → App Service (web/API) → Blob, Cosmos DB, AI Search, Service Bus → Container Apps worker → Document Intelligence & Azure OpenAI. All supporting private connectivity, identity, key management and observability are conditional upon deployment decisions. See [`docs/ARCHITECTURE_JA.md`](docs/ARCHITECTURE_JA.md).

This repository does **not** contain the T35 app source, real UAT evidence, credentials, Terraform state, or an Azure deployable build. Do not conflate local test results with Azure acceptance.

## Confirmed offline tests (user-provided WSL evidence)

On 2026-11-24, isolated, patched T35 copy: selected UI 6 tests per device emulation (18 total) and API 1,079 tests passed, **1,097 passed total, 0 failed/skipped/errors**. UI collection had 12 deselected per device. R62 evidence audit passed; exact cross-device unique test selection remains unverified until R63 runs against the real source. Original T35 and runner SHAs were matched. These results are **not** production/UAT signoff.

## Repo checks

```bash
python3 scripts/validate_inventory.py
python3 -m unittest discover -s tests -v
```

## Operational gates

See [`docs/STATUS_JA.md`](docs/STATUS_JA.md) and [`docs/SECURITY_JA.md`](docs/SECURITY_JA.md). No `terraform apply`, deployment, or publication should be attempted without approved target subscription, networking, region, role model, and change control.

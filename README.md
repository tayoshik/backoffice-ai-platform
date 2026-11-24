# BackOffice AI Platform — Azure Architecture and Assurance Baseline

**Status: DESIGN CANDIDATE / NOT DEPLOYED / NOT FORMALLY APPROVED**  
Initial version: 2026-11-24 (JST) | Documentation language: **English only**

This private repository maintains the proposed Azure architecture, test acceptance gates, and initial infrastructure-as-code for the BackOffice AI document management and summarization system.

## Scope

- 78 requirements; 14 departments x 3 roles = 42 test personas
- PC, iPhone-equivalent, and Android-equivalent browser emulation
- 84 summary variants
- REQ-073 authorization and confidentiality classification remain **pending canonical approval**
- REQ-074 encryption, TLS, and access audit are **design-only**; Azure acceptance has not been performed

## Proposed Architecture

Private client connectivity -> Application Gateway WAF -> App Service (web and API) -> Blob Storage, Cosmos DB, AI Search, Service Bus -> Container Apps worker -> Document Intelligence and Azure OpenAI.

Supporting private connectivity, identity, key management, and monitoring require individual design decisions and approval.

See [Architecture](docs/ARCHITECTURE.md), [Test Plan](docs/TEST_PLAN.md), [Manual UAT Procedures](docs/MANUAL_TEST_PROCEDURES.md), [Current Status](docs/STATUS.md), and [Security and Repository Rules](docs/SECURITY.md).

## Confirmed Offline Test Evidence

On 2026-11-24, the user reported a controlled replay against an isolated, patched T35 copy:
- UI: 6 selected tests passed per PC/iPhone/Android emulation, 18 in total; 12 tests were deselected per device.
- API: 1,079 tests passed.
- **1,097 selected tests passed; 0 failed, skipped, or errored.**
- R62 evidence attestation passed; the original T35 and runner SHA-256 values were checked.
- Unique cross-device test-ID coverage is not proven by counts alone; R63 remains open.

These outcomes are **not** end-user UAT approval or Azure deployment evidence. The original T35 application source, real UAT evidence, credentials, and Terraform state are **not** stored here.

## Repository Checks

~~~bash
python3 scripts/validate_inventory.py
python3 scripts/check_english_repository.py
python3 -m unittest discover -s tests -v
~~~

The Terraform foundation remains under review in [Draft PR #1](https://github.com/tayoshik/backoffice-ai-platform/pull/1) and has **not** been merged or deployed. Azure-authenticated plan/apply and production publication are expressly out of scope.

## Language Policy and Change Control

Every currently tracked file, documentation page, commit message, and newly submitted Pull Request should use **English**. The CI language gate rejects Japanese characters in tracked paths and text. Existing Git history is preserved without rewriting already-published commits.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the English-only policy and [docs/SECURITY.md](docs/SECURITY.md) for release safeguards. No Terraform apply, deployment, or publication is authorized without approved subscription, network, region, role model, and change control.

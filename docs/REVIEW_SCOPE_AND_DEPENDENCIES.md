# Publication Readiness - Source Recovery and Review Dependencies

**State:** Documentation-only Draft PR authorized for review. Raw source distribution and production release remain DO_NOT_PUSH / BLOCKED.

## Repository boundary

Private repository: tayoshik/backoffice-ai-platform. Pinned main: 7fac1c1c0090d5caf7ad07df4849f58983e6caa6 (15 files). Separate Terraform Draft PR #1 head: 8956e0de07ad770c8ca94150c78f22056ea70b57 (25 files). The Terraform PR is not modified by this documentation change. Existing history is not rewritten.

## Source reconciliation

On 2026-11-24, user-provided WSL JSON reports indicated one T35 ZIP with CRC PASS, 830 members, 26/26 required paths present, and an identical outer SHA-256 across inventory and content-risk reports: 7bf4fe9690851cc125accac6fd4ca736666f2de6d73cfb598ffd609d8b3ddc48. This is evidence about the ZIP metadata, not formal authorization to publish its contents.

Only 30 candidate paths were evaluated in the content-risk scan, and 799 other archive members remained unclassified by that scan. A separate SHA256SUMS.txt member was reported present but its content was not independently attested by the historic T35 runner. No T36 independent WSL report was supplied.

## Required gates before source publication

1. Provenance: verify original ZIP identity, complete member inventory, applicable canonical source and owner signoff.
2. Security: manually inspect all indicated credential-like assignments, internal addresses, personal data, screenshots, logs, dependencies, and source files; classification by automated pattern alone is insufficient.
3. Rights: verify code authorship and license/distribution permission, including third-party dependencies.
4. Language: preserve stable REQ and test IDs, but use English tracked paths, prose, comments, commits and PR descriptions.
5. Reproducibility: replay exact pinned synthetic fixtures and separate static mapping, mock HTTP, browser-emulated, real-device and Azure acceptance.
6. Change control: obtain security and two-person reviews before merging; no Terraform authenticated plan/apply without specific approval.

## Excluded from this PR

Original application source ZIPs, R-series evidence archives, raw test logs, real/individual user manuals, secrets, internal network identifiers, production credentials, populated Terraform variables and state, and unverified fixtures.

## Decision

Only these English review documents are proposed. No raw source release, security acceptance, canonical policy approval, full UAT PASS or production deployment is claimed. The source-publication gate stays DO_NOT_PUSH.

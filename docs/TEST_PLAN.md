# System Test and User Acceptance Test Plan — Working Draft

**Status: DESIGN-ONLY / NOT APPROVED / REAL-SYSTEM TEST EXECUTION NOT VERIFIED**  
Baseline: 2026-11-24. This plan consolidates prior project test design; it does not replace the original, versioned test ledgers.

## 1. Purpose and Scope

Validate the BackOffice AI document management and summarization system against 78 system requirements, 14 departments, and three test roles per department (42 test personas). Include PC, iPhone and Android where those devices are approved, and 84 summary variants. Test security, document ingestion, authorization, summarization, search, audit, retention, and failure recovery.

Do not confuse three distinct results:
1. Static test plan and script quality checks.
2. Isolated T35 mock functional replay and its audit evidence.
3. Real Azure environment integration tests and human UAT acceptance.

Only (1) and selected parts of (2) have recorded successful evidence as of this baseline.

## 2. Source Artifacts and Traceability

Earlier project artifacts include requirement-specific ST/UAT ledgers, a UAT delivery and acceptance guide, an ACT-01 human-executable Word manual, and a manual-to-requirement mapping report. The prior draft mapping identified:
- 78 out of 78 requirement IDs connected to a manual operation or an internal-processing check.
- 30 defined manual operation flows; their UI labels and navigation were **provisional**.
- 34 manual-linked UAT procedures designed but not executed in the historical T03 mapping.
- 42 intended persona-specific procedure booklets; completeness of all 42 source files is **not attested by this repository**.

A single requirement-specific ledger may contain 600 **planned verdict units**, such as 96 ST cases, 168 specialized checks, 252 UAT units, and 84 summary regressions. These are not 600 passed tests, and totals from different ledgers must not be summed indiscriminately.

The separate R60 design includes 378 additional security-transition checks. All remain unexecuted as real-system UAT. The 1,097 R62-attested results concern selected mock/API tests only.

## 3. Preconditions

- Approved UAT environment address, accessible client devices and supported browser/OS versions.
- Approved test account and role assignment for each ACT-ID; test only with synthetic documents.
- Agreed REQ-072/REQ-073 authorization model, classification policy and role-based access rules.
- Stable, identifiable document fixtures; one permitted in-department document and one forbidden cross-department document per scenario.
- Approved test data disposal and sanitized evidence repository.
- Explicit ownership of environment failures and security incidents.

An absent environment, blocked network, or unapproved device means **BLOCKED**, never PASS.

## 4. Test Levels

| Level | Example coverage | Acceptance evidence |
|---|---|---|
| Static checks | Requirement mapping, script syntax, IaC formatting, test-data definitions | Versioned review record |
| System integration | Authentication, upload, metadata, search, queue, summary, ACL and audit | API traces, logs, UI captures (redacted), expected vs actual |
| Security negative tests | Direct URL, forbidden department, revoked ACL, logged-out session, no-hit leakage | Explicit DENY plus event correlation; not merely missing fixtures |
| Summary regressions | 84 variants, 256/5120-length rules, source-grounded claims, role/department context | Original document vs output evidence and evaluator verdict |
| Human UAT | 42 persona accounts across approved PC/mobile devices | Signed per-case results and defect IDs |
| Azure configuration | Private Endpoints, DNS, TLS, encryption, Key Vault, identities, alerts | Azure configuration snapshots and controlled network probes |

## 5. Manual Execution and Result Recording

Use [Manual UAT Procedures](MANUAL_TEST_PROCEDURES.md) as a readable draft. Each final test case must include:

- Requirement ID; operation/manual ID; case ID; priority; environment; test persona; OS/browser.
- Prerequisites and seeded synthetic test data; reversible setup and teardown.
- Numbered actions with actual UI labels and navigation validated against the target build.
- Expected response for every step, including negative and boundary behavior.
- Observed response; timestamp; sanitized screenshots and API/diagnostic correlation IDs.
- PASS / FAIL / BLOCKED / PENDING / NOT RUN; owner; defect ID; reviewer and approver.

For P0 information protection, any unauthorized data disclosure or privilege escalation must be treated as a release-blocking failure. Actual UAT passes and signoff require accountable business owners.

## 6. Current Gates and Next Steps

1. Confirm current UI against the manual; provisional navigation labels are not approved.
2. Confirm REQ-073 canonical security labels and ACL/role model.
3. Pin source T35 artifacts and complete R63 unique-test-ID and R64 real-log integrity checks.
4. Preserve the separation between mock/browser emulation and physical-device execution.
5. Execute approved system tests and UAT in real, controlled environments with tracked evidence.
6. Close open security defects and collect formal signoff before changing RELEASE_GATE=BLOCKED.

No claim of Azure deployment, full 78-requirement acceptance, or completed 42-person UAT is made in this document.

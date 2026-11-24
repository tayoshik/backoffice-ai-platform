# BackOffice AI - Offline Mock Execution DAG v3.6

**Status:** Documentation-only Draft PR candidate. Historical mock claims are not new test results. Source code and evidence publication remain blocked.
**Provenance:** Historical offline DAG v3.6, recorded 2026-11-23. This is an English review summary, not an Azure deployment record.

## Objective and boundaries

Track 78 requirements, 14 departments, three synthetic roles per department (42 personas), and PC/iPhone/Android browser emulation. The 9,828 requirement-persona-device combinations are static applicability mappings, not 9,828 functional acceptances. No real Azure/Entra deployment or physical-device UAT is evidenced.

## W1 - Inputs and infrastructure mock

| Node | Historical scope | State |
|---|---|---|
| N00 | Freeze requirements, departments and synthetic personas | Historical MOCK-CLOSED |
| N01 | Check synthetic Terraform/ARM structures | Historical MOCK-CLOSED |
| N02 | Verify and unpack mock ZIP, diagnose WSL Chromium | Historical MOCK-CLOSED; not rerun by this document |

## W2 - Function-level mock implementation

| Node | Requirement(s) | Scope | Historical state |
|---|---|---|---|
| N11.1 | REQ-043 | Checkpoint and partial restart | MOCK-CLOSED |
| N11.2 | REQ-037/038 | SQLite queue, replay and dead-letter handling | MOCK-CLOSED |
| N11.3 | REQ-075/034 | Limited fixed-format summary grounding | MOCK-CLOSED in bounded synthetic cases only |
| N11.4 | REQ-061/070 | Storage consistency and quarantine | MOCK-CLOSED |
| N11.5.1 | REQ-001 | Upload flow | MOCK-CLOSED |
| N11.5.2 | REQ-071 | Simulated SSO | MOCK-CLOSED |
| N11.5.3 | REQ-072 | Department/role authorization | MOCK-CLOSED |
| N11.5.4 | REQ-073 | Mock classification and document ACL | MOCK-CLOSED; production policy NOT APPROVED |
| N11.5.5 | REQ-017 | Opaque URLs and ID-enumeration resistance | MOCK-CLOSED |
| N11.5.6 | REQ-075 | Prompt-injection and confidential-data leak defenses | NEXT / OPEN, distinct from N11.3 |
| N11.5.7 | REQ-011 | Malicious file scanning | OPEN |
| N11.5.8 | REQ-074 | Encryption in transit and at rest | OPEN |
| N11.5.9 | REQ-076 | Audit trace integrity | OPEN |

Historical REQ-017 implementation paths included app/url_guard.py, app/url_guard.html, app/server.py and tests/test_url_guard_*; these files are NOT part of this documentation-only PR. Reported checks included 426 URL-guard API cases, 126 URL-guard UI sessions across emulated devices, 36 older UI checks, 5,861 business API checks, 2,030 auth/RBAC checks, and 1,079 confidentiality checks. Some counts represent overlapping or different test units and must not be added blindly.

Mock expectations included 404 non-disclosure, 429 detection, current authorization re-evaluation, and rejection of deleted or inconsistent content. Known gaps: old raw-ID routes, ephemeral link keys, distributed throttling, and physical-device execution.

## W3 - Quality and acceptance

| Node | Description | State |
|---|---|---|
| N08 | 78 x 42 x 3 static mappings | CLOSED for static mapping only |
| N09 | 2,226 legacy items requiring review | OPEN |
| N12 | Physical-device, distribution and high-load fault injection | OPEN |
| N13 | All 78 features independently accepted | BLOCKED |

## W4 - Evidence and delivery

Historical N14 lists 19,278 JUnit verdict units, an Excel workbook, 42 persona-specific DOCX guides, and integrity-checked ZIP artifacts. This document does not independently replay that release. A resumable/scheduled client remains design-only, depending on REQ-001/037/043 and data-handling approval.

## Acceptance distinction

- Historical mock verdicts must not be conflated with real-device UAT, live Azure security checks, or production approval.
- Browser runs used Chromium emulation and fetch stubs; business API HTTP verification is separate.
- Current repository STATUS records a narrower 1,097 selected-test R62/H-02 replay; R63 coverage and R64 pinned-log WSL verification were still open in that baseline.
- All source release, rights, security review, and merge approvals remain open; this Draft PR contains documentation only.

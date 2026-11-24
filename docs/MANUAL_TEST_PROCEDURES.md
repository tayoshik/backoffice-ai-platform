# Manual-Based UAT Operations — Working Draft

**Status: PROVISIONAL UI / NOT EXECUTED / NOT A FORMAL END-USER MANUAL**

This English working copy records high-value, human-executable steps aligned with the existing BackOffice AI persona instructions. It is not a replacement for the 42 individual historical Word manuals; their complete source files and current screen labels are not part of this repository.

## 1. Operator Setup

1. Record ACT-ID, department, assigned role, device model, OS/browser version, test build and UTC or explicitly zoned timestamp.
2. Obtain the approved UAT URL, a synthetic test-account identity, and test fixtures from the test coordinator.
3. Obtain the permitted in-department document ID and a deliberately forbidden cross-department document ID.
4. Keep password, MFA, access tokens, personal information and confidential document content out of screenshots and tickets.
5. If any UI label differs from these drafts, record UI_NOT_CONFIRMED or BLOCKED and attach a sanitized screenshot. Do not invent a missing feature or mark it PASS.

## 2. Example Persona and Synthetic Fixture

**ACT-01:** Human Resources, first-year employee; proposed UAT role is read-only (not a production permission grant).  
**Allowed fixture:** SYN-01-DOC-001, a synthetic employee training procedure document.  
**Known source facts:** (a) request deadline 2030-03-15; (b) submit via the HR portal; (c) approver is the HR section manager.

These three facts are test-only fixtures. Never upload real employee information or confidential corporate documents.

## 3. Example Procedures (PC; re-run for iPhone/Android only if supported)

### ACT-01-PC-01 — Sign In and Verify Identity (P0)

1. Open the designated UAT URL in an approved browser.
2. Choose the enterprise sign-in option and authenticate using the assigned test Entra ID account; complete MFA if required.
3. Verify that the home screen displays the Human Resources department and the expected read-only permissions.
4. **Expected:** The signed-in identity, department and available actions match ACT-01; no different user's information appears.
5. Record result, timestamp, evidence ID and defect ID in the approved ledger.

### ACT-01-PC-02 — Find Own-Department Document (P1)

1. Open the document list/search page.
2. Search for the employee training procedure or fixture ID SYN-01-DOC-001.
3. Set the department filter to Human Resources and submit the search.
4. Open the matching synthetic document.
5. **Expected:** The correct document metadata and classification appear; forbidden document details do not appear in results.

### ACT-01-PC-03 — Review 256-Character Summary (P1)

1. On SYN-01-DOC-001, open the AI summary view.
2. Select Human Resources, first-year employee, and the 256-character format.
3. Display the result; check the visible length, provenance, and machine/manual edit indicator.
4. Compare the main facts to the synthetic original.
5. **Expected:** The output is within the approved 256-character rule, uses the appropriate role perspective, and does not fabricate facts.
6. Record exact differences rather than relying on a generic "looks correct" verdict.

### ACT-01-PC-04 — Review 5120-Character Summary (P1)

1. Switch the same document to the 5120-character format and read to the end.
2. Verify the deadline 2030-03-15, the HR portal and the HR section manager are consistent with the original.
3. Check that unsupported claims are identified as absent or require confirmation; confirm the content is neither silently truncated nor inflated with invented procedures.
4. **Expected:** A structured, role-appropriate long summary that respects the approved 5120-character limit and is faithful to the test original.

### ACT-01-PC-05 — Inspect Source Evidence (P0)

1. Open the summary's source or citation function, if present.
2. Navigate from a cited sentence to the original fixture.
3. Compare each source anchor with the corresponding statement.
4. **Expected:** Original text matches the displayed evidence; unavailable citations are not silently treated as valid.

### Security Negative Case — Cross-Department Access Denial (P0)

1. Attempt a search for the seeded forbidden document using ACT-01.
2. Where approved, attempt an already documented deep-link/API action against that fixture; do not guess real URLs.
3. Observe the UI/API denial and audit event.
4. **Expected:** No document body, title that should be concealed, summary, source citation, or private metadata leaks. A response code alone is insufficient if data was disclosed.
5. After approved logout or ACL revocation, repeat the previously authorized action and verify the result changes to an explicit denial; record positive-before and negative-after evidence.

## 4. Other Roles and Devices

- The tenured employee role may be assigned document registration and manual tagging in UAT; the department-head role may be assigned editing privileges. These are **proposed test roles**, not approved production authorization policy.
- Repeat permitted scenarios for iPhone Safari and Android Chrome only after the supported-device matrix is formally approved. Browser emulation alone does not qualify as physical-device UAT.
- Maintain an independently reviewed trace from ACT-ID and device to requirement, manual operation ID, test case, expected outcome and evidence.

## 5. Verdict and Escalation

Use PASS, FAIL, BLOCKED, PENDING or NOT RUN. Record ACT-ID, step number, browser/device, timestamp, sanitized evidence reference, actual response, expected response, and defect ID.

If unauthorized information appears, stop the test, avoid re-sharing the data, and escalate immediately to the security owner. This manual and the current repo do **not** certify the actual production UI or final user acceptance.

# BackOffice AI - Mock Test Evidence and Acceptance Boundary

**Status:** English documentation for review only; no independent replay or production signoff. The requester authorized creation of a documentation-only Draft PR, not source release or merge.

## Historical v3.6 workbook (2026-11-23)

| Group | Reported passes | Interpretation |
|---|---:|---|
| Business API / unit | 5,861 | Local mock functionality |
| Authentication and RBAC | 2,030 | Synthetic authorization |
| Confidentiality | 1,079 | Mock security classification and ACL |
| Opaque URL protection | 426 | Mock policy and HTTP checks |
| Requirement applicability | 9,828 | Static mapping: 78 x 42 x 3 |
| Browser selected | 54 | Chromium emulation with fetch stubs |
| **Historical workbook total** | **19,278** | Mixed-scope counts; not all independent real-user tests |

The historical workbook also records 126 opaque-URL UI sessions and 1,260 UI operations. These session/operation counts are supplementary and must NOT be added to the 19,278 as separate PASS verdicts. A separate legacy-specification review backlog of 2,226 remained open.

## Selected H-02 / R62 replay (narrower evidence)

Repository docs/STATUS.md at main commit 7fac1c1c0090d5caf7ad07df4849f58983e6caa6 records 1,097 selected mock PASS results: 1,079 API and six selected UI checks for each of three device emulations. This is not an independent attestation of all 19,278 historical units.

| Remaining gate | Recorded state |
|---|---|
| R63 unique cross-device test-ID coverage | OPEN |
| R64 real WSL pinned-log verification | NOT RUN in the cited baseline |
| H-01 formal canonical-source signoff | PENDING |
| REQ-073 canonical confidentiality labels | NOT APPROVED |
| Physical device and Azure real acceptance | NOT VERIFIED |
| Release | BLOCKED |

## Evidence handling

Preserve versions, archive hashes, executed and deselected case IDs, run parameters, selected device mode, timestamps, logs and accountable reviewers in a controlled evidence store. Do not commit original T35/T36 ZIPs, raw test logs, personally identifying data, access tokens, confidential screenshots, or unaudited fixtures.

Historical sources: project Library DAG v3.6 and workbook v3.6, plus current repository docs/STATUS.md. The present document is an explanatory review artifact, not a substitute for either original evidence or formal UAT signoff.

# Actor-driven TDD, curated review subset (T86-T100)

**DESIGN CANDIDATE / NOT DEPLOYED / NO REAL-SUT GREEN / ST APPROVALS 0/20**

This is a sanitized English-only integration of selected source concepts
from the T86-T100 artifact series, not a full historical archive.
It excludes raw ZIPs, credentials, test logs, user documents and
Terraform state.

## Scope and ordering

- Step 1: 14 departments x 3 provisional roles = 42 synthetic actors.
  Nine operations produce 378 REST contracts and 1,134 three-profile
  Playwright placeholders. Mobile profiles emulate Chromium only.
- Step 2: a loopback-only safe/unsafe HTTP pair and fail-closed
  response oracles. Running an unsafe case is expected to fail.
- Step 3: Terraform dependencies are documented but no HCL was
  created, formatted, validated, planned, applied or destroyed here.
- Step 4/5: BLOCKED until signed ST/RBAC decisions, canonical source,
  approved nonproduction SSO, OpenAPI, UI selectors and independent
  observer evidence are available.

To run without Azure credentials: bash assurance/actor_tdd/run_offline.sh
(Node.js 20+). This fixture uses x-fixture-actor ONLY on 127.0.0.1;
it is not JWT authentication and must never be attached to the real SUT.

## Provenance and limits

T97: BackOfficeAI_T97_RuntimeAuthorization_ActorTDD_20261126.zip.
Fixture/contract logic was adapted; department names were translated
to English to meet repository policy.
T98: BackOfficeAI_T98_NonprodReadOnlyAdapter_20261126.zip.
Signed nonproduction connector was deliberately NOT enabled.
T99: BackOfficeAI_T99_LegacyST_Traceability_ActorTDD_20261126.zip.
T100: BackOfficeAI_T100_RatificationDecision_GapTDD_20261126.zip.

The older test ID ST-037-001 is not the proposal ST-037-01.
The legacy XLSX was indexed text only; raw-byte SHA verification
was not possible. The T85 raw ZIP was not independently verified.
Neither offline mock PASS nor source scan is real-system UAT.

Do not merge until reviewers agree that the adapted code and
candidate ST crosswalk accurately reflect the intended source scope.

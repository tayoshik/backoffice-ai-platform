# T148: Synthetic summary grounding, provenance and canary-rule audit

**Scope:** Offline fixture-only exact-reference verifier, **NOT** a real model factuality test, privacy certification, malware clearance, summary approval, access-control integration, Azure ST or release permission. Document stays `PENDING_SCAN`; formal ST `0/20`; production `NO_GO`. Existing T136 Blob content-writer risk and REQ-073 formal approval remain OPEN. GitHub Draft PR #12 must remain unmerged.

## Provenance of requirements and inherited source

T147 provides the actual 14 departments × 3 target *audiences* (`YEAR_1`, `YEAR_10`, `DEPARTMENT_HEAD`) × 2 Unicode character caps (256, 5120) = 84 provisional variants. These audiences are **not** authentication roles. T147 `summary_variants.simulate_variant` is a deterministic extractive simulation for SHA-pinned, marker-prefixed synthetic UTF-8 fixtures, not a model. Its line citations do not themselves certify factuality. T148 consumes the **real T147 module**, without reimplementing the summary ranking or changing T118 applications.

## Gate contract

`product/boai/summary_quality_gate.py` defines `review`, `generate_and_review`, and `exercise_synthetic_matrix`. The contract requires exact fixture marker, bounded bytes, full source SHA-256, valid UTF-8, absence of NUL, explicit `PENDING_SCAN`, complete `candidate_text` schema, unmodified denial flags, valid citation numbers and SHA-256 of normalized source lines, no duplicate/out-of-range citations and an exact comparison with the deterministic T147 reference candidate.

Only `SYNTHETIC_REFERENCE_FIDELITY_HOLD` is returned for a valid fixture. This says **the candidate equals the T147 extractor for this fixture**, not that a generative model produced correct statements, or that all material source facts are present. Any altered text, numeric token, negation, source pin, cited line, false claim of authorization, or unknown candidate field produces a `HOLD_*` result. **All** results forbid effect executors, download, indexing, summarization, and publication and assert `release=NO_GO`.

The pre-generation rule rejects synthetic `T148_SENSITIVE_CANARY_...` substrings anywhere in input before even constructing an extractive candidate. This is a **specific fake test-marker detector**, not an enterprise-grade secrets detector, redaction service, privacy/leakage test, data loss prevention tool or guarantee against incidental sensitive data. The marker itself is forgeable. Caller-provided `synthetic_fixture=True`, local SHA-256 or metadata do not authenticate document identity or Defender results. The review API returns metadata only; it does **not** return source text, candidate text or a canary sample.

## Measurements and limits

- **84/84** synthetic reference-fidelity test combinations and **158** additional T148 local tests (40 baseline cases, 34 mutated flag/text cases, 84 variant cases). Together with inherited **101** T147 tests, the portable offline stage has **259/259 PASS**.
- Counted `HOLD_*` detections on deliberately injected mutations are **unit test outcomes**, not calibrated true-positive/false-positive rates on a real adversarial text corpus.
- `model_hallucination_rate`, `real_model_accuracy` and `real_data_leakage_rate` are explicitly `NOT_MEASURED` everywhere. Do not substitute the percentage of passing synthetic unit tests for real accuracy/recall.
- For real document summaries, the remaining scope includes trusted extraction of every supported format, authenticated malware scan and version binding, source-span alignment, clinical/legal/financial critical claims, negation/numerical consistency, expert judgment by department and tenure, multilingual samples, non-disclosure/PII policies, false-positive/negative measurement, and real LLM deployment/inference.

T148 does not control `T118/Worker` execution, add security classification to the production schema or remediate T136. The existing T147 deterministic simulator can still be called directly by other code, so the canary preflight is guaranteed **only when callers use the new T148 `generate_and_review` API**. T148's output must never be treated as a positive authorization. Future production gates require authenticated and approved controls.

## Offline commands

```bash
cd product
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_t148_summary_quality_gate.py' -q
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -q
```

See the T148 WSL single-archive package and SHA manifest for independently re-extracted checks. GitHub CI checks the fully populated product tree, whereas portable ZIP checks only the inherited mock archive and new T147/T148 synthetic tests; never add the two test counts as if they were independent test identities.

## Next priority

T149: priority 17, Worker-level rate/budget/cost controls for the future 84-variant generation queue; **not** a real Azure OpenAI billing or rate-limit attestation. Highest-priority OPEN items also include T136 storage writer threat, T118 integration of actual T139/T145 gates, REQ-073 approval, Azure ST `0/20`, user-device acceptance, and production `NO_GO`.
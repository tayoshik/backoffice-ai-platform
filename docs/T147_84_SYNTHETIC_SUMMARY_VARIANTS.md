# T147 — 84 department × tenure-audience × length summary specifications

**Status:** Offline synthetic fixture and prompt-plan tests only. No Azure/Defender, Entra identity, real document summaries, model inference, T118 Worker integration, or approved REQ-073 policy. Source remains `PENDING_SCAN`; formal ST 0/20 and release `NO_GO`.

## Contract and data isolation

There are exactly **14 departments × 3 tenure/management audiences × 2 character caps = 84 independent variant IDs**. These audiences are `YEAR_1`, `YEAR_10`, and `DEPARTMENT_HEAD`, and MUST NOT be confused with T118 authorization roles (`VIEWER`, `REGISTRAR`, `DEPARTMENT_MANAGER`). Caps of 256 or 5120 are Unicode character ceilings, not model token caps or guaranteed exact-length output. Each variant has a distinct source-grounded prompt instruction and department key terms. Neither draft prompts nor simulated outputs are business-approved.

The pure `summary_variants.py` module never reads a real file, sends a request, queries a model, writes an index, or authorizes a business action. Its only generation function is a reproducible **extractive fixture simulation**, gated on the exact synthetic marker `BOAI_SYNTHETIC_FIXTURE_V1\n`, a matching SHA-256, and document status `PENDING_SCAN`. This marker is a **test fixture convention, not authentication or a security boundary**. No user document may be processed by this simulated path. When such data appears, the correct result is `HOLD_REAL_OR_INVALID_SOURCE`. Prompt strings contain no user-provided text.

Simulated excerpts are length-capped, require a matching source SHA, and carry original source-line numbers and SHA-256 line digests. Citations are source-location hints only, not a factuality, completeness, quality or legal approval certification. Department-keyword ordering is a test algorithm, **not an LLM**; it does not paraphrase, calculate confidence, infer new facts or guarantee a useful summary. Every result has all access, safety, publish and summarization authorization fields set to false.

## Related T146 integration

A distinct T147 runtime change uses the T146 strict OPC/OOXML parser in the **existing T118 Worker text-preview route** (`formats.extract_preview`) for `.docx` and `.xlsx`. Visible worksheet relationships are now authoritative; hidden sheets, external relations, unsupported package structures and formula caches must not be silently included. Existing deliberately simplistic OOXML fixtures were updated to relationship-correct synthetic fixtures so they validate the stricter contract. This is **not** an enterprise-wide parser: PDF and binary DOC/XLS remain archive-only, upload staging still uses T118 preliminary admission, and true malware clearance, end-to-end authorization and 84 real summaries are absent.

## Completion and next work

- Verify all 84 combinations, role separation, 256/5120 character caps, hash pinning, invalid UTF-8, hidden text and forged source-state denials via offline Python tests.
- Full GitHub CI verifies the actual T118 runtime change and its original HTTP/Worker regressions. Keep the Draft PR unmerged.
- **Next priority:** real AI summary generation and grounding/privacy/cost evaluation still require approved classification, authenticated scan and approved prompt/catalog design. The offline mock is **NOT** completion of 84 real summaries.
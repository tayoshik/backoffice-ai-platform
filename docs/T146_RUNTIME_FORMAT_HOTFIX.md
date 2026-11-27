# T146: T118 XLSX / ZIP runtime safety hotfix (offline)

**State:** Static Python stdlib runtime hardening and synthetic regression only. No Azure, Defender, OCR, production authorization, real-world Office compatibility approval, or document release. `PENDING_SCAN`, Azure ST 0/20 and Production NO_GO remain.

- `product/boai/formats.py` now rejects ZIP compression codecs other than STORED/DEFLATED, preventing unintended decompressor invocation in the T118 ingestion path.
- XLSX preview now rejects negative/out-of-range/non-integer shared-string references; previously Python negative indexing could silently select another shared string.
- Excel formula cached result cells are omitted; Excel error cells are held. This does not evaluate formulas.
- `product/tests/test_t146_runtime_format_hotfix.py` exercises 12 real T118 parser cases with deterministic in-memory fixtures.

**Not closed:** The existing T118 parser still selects Excel worksheet parts by filename convention, rather than workbook relationships, and can expose hidden sheets in its local synthetic preview. New independently tested T146 strict OOXML candidate module is available only in the T146 WSL bundle; it is not wired to T118 and does not attest Defender or grant access. PDF and binary DOC/XLS are archive-only, with no OCR or production parser. Independent business review, hidden-sheet fix, authenticated document version, REQ-073 approval and real-system tests are OPEN.

Run: `cd product && python3 -m unittest discover -s tests -p 'test_t146_runtime_format_hotfix.py' -q && python3 -m unittest discover -s tests -q`.

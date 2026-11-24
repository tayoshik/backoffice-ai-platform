# Contributing: English-Only GitHub Repository

All **current tracked content and all future GitHub contributions** must be in English:
- Markdown text, tables, code comments, JSON descriptive values, sample instructions and test reports.
- File and directory names, branch names, commit messages, issues and Pull Request descriptions.
- Source system requirement IDs (for example, REQ-073) and approved identifiers are preserved unchanged.

## Language Gate

Run locally:

~~~bash
python3 scripts/check_english_repository.py
python3 -m unittest discover -s tests -v
~~~

CI rejects Japanese characters in tracked paths and UTF-8 text using a deterministic Unicode-range guard. This is a **character-level safety net, not a semantic language translation verifier**; review must still confirm the prose is English.

## Change Control

- Preserve previous Git commit history, even when past commits contain Japanese text. Avoid rewriting or force-pushing history.
- Do not push raw user manuals, historical ZIPs, logs, secrets, internal endpoints or UAT evidence without a content/security review.
- Use a Draft PR and two-person review for infrastructure and security changes; static CI PASS does not authorize Azure apply.
- Never represent unperformed UAT or Azure tests as complete.

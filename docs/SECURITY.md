# Data Protection Before Publishing to GitHub

## Permitted Commit Scope

Only reviewed architectural Markdown, hypothetical resource inventories, static validators, minimal unit tests, sample-only IaC files, and CI definitions may be committed.

## Content That Must Never Be Committed

- Original T35 ZIP archives, R-series evidence ZIP archives, detailed pytest logs, user-specific usage histories, internal contracts, or evidence screenshots without individual review.
- Azure or GitHub tokens, passwords, certificate private keys, connection strings, .env files, filled-in .tfvars, or Terraform state.
- Production subscription and tenant IDs, internal FQDNs and IP addresses, personally identifying information, or environment-specific confidential configuration.

The .gitignore file is only a protective default; **it does not replace reviewing file contents**. Inspect git status --short and git diff --cached --check before pushing. Stop if unexpected files or values appear.

## GitHub Controls

- The repository is **Private** by default; publishing it publicly requires separate approval.
- Prefer Pull Requests and two-person review for changes to main.
- Use GitHub Actions permission contents: read unless a workflow has a separately reviewed reason to need more.
- Do not deploy production infrastructure from the initial CI workflow.
- Never configure Azure long-lived client secrets in GitHub Actions.
- Require explicit human approval for sensitive changes and maintain evidence of review.

## Initial GitHub Repository Setup

The original private repository was created via GitHub CLI (gh) from WSL. The connected GitHub integration supports subsequent repository updates and PR creation, but did not expose an initial repository-creation action for this project. The original initialization script remains available as historical, **non-repeatable** bootstrap material.

## Language and Historical Integrity

Current repository content and all future GitHub contributions must be in English. Earlier Japanese-language commits remain preserved as immutable history; do not force-push or rewrite history just to translate them. See CONTRIBUTING.md.

#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
REPO="${REPO:-tayoshik/backoffice-ai-platform}"

if [[ "$REPO" != "tayoshik/backoffice-ai-platform" ]]; then
  echo "ERROR: unexpected repo name (override not enabled for this first release)" >&2
  exit 2
fi

for x in git gh python3; do
  command -v "$x" >/dev/null || { echo "MISSING_COMMAND=$x" >&2; exit 3; }
done
if ! gh auth status -h github.com >/dev/null 2>&1; then
  echo "GITHUB_AUTH=NOT_CONFIGURED" >&2
  echo "Run: gh auth login -h github.com -p https -w" >&2
  exit 4
fi
LOGIN="$(gh api user --jq '.login')"
ID="$(gh api user --jq '.id')"
if [[ "$LOGIN" != 'tayoshik' || ! "$ID" =~ ^[0-9]+$ ]]; then
  echo "GITHUB_ACCOUNT_MISMATCH_EXPECTED_TAYOSHIK" >&2
  exit 5
fi

if [[ -e "$ROOT/.git" ]]; then
  echo "GIT_ALREADY_INITIALIZED: inspect the repository before proceeding" >&2
  exit 6
fi
if gh repo view "$REPO" --json name >/dev/null 2>&1; then
  echo "REPOSITORY_ALREADY_EXISTS: refusing to overwrite or push" >&2
  exit 7
fi

# Explicit allowlist, no whole-directory git add. No ZIPs, logs, credentials or real UAT.
FILES=(
  .gitignore README.md
  docs/ARCHITECTURE_JA.md docs/STATUS_JA.md docs/SECURITY_JA.md
  infra/azure-resource-inventory.json
  scripts/validate_inventory.py scripts/publish_github_wsl.sh
  tests/test_inventory.py .github/workflows/validate.yml
)
for f in "${FILES[@]}"; do
  [[ -f "$ROOT/$f" && ! -L "$ROOT/$f" ]] || { echo "MISSING_OR_SYMLINK=$f" >&2; exit 8; }
done
if find "$ROOT" -type l -print -quit | grep -q .; then
  echo "SYMLINK_FOUND: refusing initial push" >&2
  exit 9
fi
python3 "$ROOT/scripts/validate_inventory.py"
python3 -m unittest discover -s "$ROOT/tests" -v

SCAN_FILES=()
for f in "${FILES[@]}"; do SCAN_FILES+=("$ROOT/$f"); done
PATTERN='-----BEGIN (OPENSSH |RSA )?PRIVATE '"KEY-----"'|ghp_[A-Za-z0-9]{20}|AZURE_CLIENT_'"SECRET="
if grep -nE -- "$PATTERN" "${SCAN_FILES[@]}" 2>/dev/null; then
  echo "POSSIBLE_SECRET_FOUND" >&2
  exit 10
fi

# Commit only the allowlisted files. Repo creation is private and deliberately fails for a name conflict.
git -C "$ROOT" init -b main
GIT_CONFIG_NOSYSTEM=1 git -C "$ROOT" add -- "${FILES[@]}"
git -C "$ROOT" diff --cached --check

git -C "$ROOT" -c user.name="$LOGIN" \
  -c user.email="${ID}+${LOGIN}@users.noreply.github.com" \
  commit -m 'chore: add BackOffice AI Azure design baseline'

printf 'INITIAL_COMMIT=%s\n' "$(git -C "$ROOT" rev-parse HEAD)"
echo "CREATING_PRIVATE_REPOSITORY=$REPO"
gh repo create "$REPO" --private --source "$ROOT" --remote origin --push

gh repo view "$REPO" --json nameWithOwner,visibility,url
echo "GITHUB_PUSH_ATTEMPT=COMPLETED_CHECK_REMOTE"
git -C "$ROOT" ls-remote --heads origin main

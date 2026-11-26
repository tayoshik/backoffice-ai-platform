#!/usr/bin/env bash
# Validate the dependency graph without accessing the approved remote backend.
# This helper operates on an ephemeral copy; never edit the real root/state.
set -Eeuo pipefail
umask 077
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TEMP="$(mktemp -d)"
trap 'rm -rf "$TEMP"' EXIT
cp "$ROOT"/infra/terraform/workload/*.tf "$TEMP"/
cp "$ROOT"/infra/terraform/workload/.terraform.lock.hcl "$TEMP"/.terraform.lock.hcl
python3 - "$TEMP/versions.tf" <<'PY'
from pathlib import Path
import sys
f = Path(sys.argv[1])
s = f.read_text(encoding="utf-8")
needle = 'backend "azurerm" {}'
assert s.count(needle) == 1, "Backend block not uniquely identified"
f.write_text(s.replace(needle, ""), encoding="utf-8")
PY
terraform -chdir="$TEMP" init -backend=false -input=false -lockfile=readonly -no-color > "$TEMP/terraform-init.log"
terraform -chdir="$TEMP" validate -no-color
terraform -chdir="$TEMP" graph -type=plan > "$TEMP/workload-graph.dot"
test -s "$TEMP/workload-graph.dot"
grep -Fq 'azurerm_private_endpoint.acr' "$TEMP/workload-graph.dot"
echo "OFFLINE_WORKLOAD_GRAPH=PASS; SOURCE_REMOTE_BACKEND_UNCHANGED=YES"

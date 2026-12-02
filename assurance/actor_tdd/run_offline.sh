#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
node --test case_matrix.test.mjs response_oracles.test.mjs st_crosswalk.test.mjs
ACTOR_TDD_FIXTURE_MODE=safe node --test runtime_authorization.test.mjs >/dev/null
unsafe_log="$(mktemp)"
trap 'rm -f "$unsafe_log"' EXIT
if ACTOR_TDD_FIXTURE_MODE=unsafe node --test runtime_authorization.test.mjs >"$unsafe_log" 2>&1; then
  echo "Unexpected synthetic unsafe fixture PASS" >&2
  exit 1
fi
if ! grep -Eq '^# fail 378$' "$unsafe_log"; then
  echo "Expected 378 unsafe Red cases" >&2
  tail -30 "$unsafe_log" >&2
  exit 1
fi
node --check playwright_actor_operations.spec.mjs
echo "OFFLINE_TDD_GATE=PASS; SAFE=378/378; UNSAFE_RED=378/378"
echo "REAL_SUT_EXECUTED=0; PLAYWRIGHT_BROWSER_EXECUTED=0; ST_APPROVALS=0; RELEASE=NO_GO"

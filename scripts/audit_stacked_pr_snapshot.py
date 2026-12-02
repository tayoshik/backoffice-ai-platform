#!/usr/bin/env python3
"""Read-only audit of pinned stacked-PR ancestry; never approves a merge."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

SCHEMA = "backoffice-stacked-pr-snapshot/v1"
ORDER = (1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12)
PARENTS = {1: None, 2: None, 4: None, 5: 1, 6: 5, 7: 6, 8: 7, 9: 8, 10: 9, 11: 10, 12: 11}
SHA = re.compile(r"[a-f0-9]{40}\Z")
BRANCH = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9/_-]{0,180}\Z")
ACTOR_PATH = "assurance/actor_tdd/actor_cases.mjs"


class Blocked(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def git(root, *args):
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    try:
        p = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                           env=env, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise Blocked("GIT_UNAVAILABLE") from None
    if p.returncode:
        raise Blocked("GIT_OBJECT_OR_REF_UNAVAILABLE")
    return p.stdout.decode("utf-8", errors="strict").strip()


def ensure_record(row):
    if not isinstance(row, dict) or set(row) != {"number", "branch", "head_sha", "base_sha"}:
        raise Blocked("INVALID_MANIFEST")
    if type(row["number"]) is not int or not BRANCH.fullmatch(row["branch"]):
        raise Blocked("INVALID_MANIFEST")
    if not all(isinstance(row[k], str) and SHA.fullmatch(row[k]) for k in ("head_sha", "base_sha")):
        raise Blocked("INVALID_MANIFEST")


def validate_manifest(m):
    if not isinstance(m, dict) or set(m) != {"schema", "repository", "main_sha", "prs"}:
        raise Blocked("INVALID_MANIFEST")
    if m["schema"] != SCHEMA or m["repository"] != "tayoshik/backoffice-ai-platform":
        raise Blocked("INVALID_MANIFEST")
    if not isinstance(m["main_sha"], str) or not SHA.fullmatch(m["main_sha"]):
        raise Blocked("INVALID_MANIFEST")
    prs = m["prs"]
    if not isinstance(prs, list) or len(prs) != len(ORDER):
        raise Blocked("INVALID_MANIFEST")
    for r in prs:
        ensure_record(r)
    if tuple(r["number"] for r in prs) != ORDER:
        raise Blocked("INVALID_MANIFEST")
    by_num = {r["number"]: r for r in prs}
    for r in prs:
        parent = PARENTS[r["number"]]
        expected = m["main_sha"] if parent is None else by_num[parent]["head_sha"]
        if r["base_sha"] != expected:
            raise Blocked("PINNED_PARENT_MISMATCH")
    return prs


def remote_ref(root, branch):
    # No CLI shell expansion or arbitrary Git rev strings from the manifest.
    return git(root, "rev-parse", "--verify", f"refs/remotes/origin/{branch}^{{commit}}")


def changed_paths(root, base, head):
    output = git(root, "diff", "--name-only", "--no-renames", base, head)
    return set(output.splitlines()) if output else set()


def inspect(root, manifest):
    prs = validate_manifest(manifest)
    if remote_ref(root, "main") != manifest["main_sha"]:
        raise Blocked("MAIN_HEAD_DRIFT")
    by_num = {p["number"]: p for p in prs}
    results = []
    paths = {}
    for p in prs:
        number, head, base = p["number"], p["head_sha"], p["base_sha"]
        if remote_ref(root, p["branch"]) != head:
            raise Blocked(f"PR_{number}_HEAD_DRIFT")
        # Validate the actual object graph, not only self-consistent JSON.
        try:
            git(root, "merge-base", "--is-ancestor", base, head)
        except Blocked:
            raise Blocked(f"PR_{number}_ANCESTRY_INVALID") from None
        changed = changed_paths(root, base, head)
        if not changed:
            raise Blocked(f"PR_{number}_EMPTY_CHANGESET")
        paths[number] = changed
        results.append({"pr": number, "head_sha": head, "base_sha": base, "changed_file_count": len(changed)})
    for a, b in ((1, 2), (1, 4), (2, 4)):
        if paths[a] & paths[b]:
            raise Blocked("INDEPENDENT_PR_FILE_OVERLAP")
    overlap = paths[4] & paths[5]
    if overlap != {ACTOR_PATH}:
        raise Blocked("PR_4_5_OVERLAP_DRIFT")
    if git(root, "rev-parse", f"{by_num[4]['head_sha']}:{ACTOR_PATH}") != git(root, "rev-parse", f"{by_num[5]['head_sha']}:{ACTOR_PATH}"):
        raise Blocked("PR_4_5_BLOB_MISMATCH")
    # Deliberately no authorization decision. Human reviews and public approval are external.
    return {"status": "PASS_PINNED_SNAPSHOT_ONLY", "merge_authorized": False,
            "release": "NO_GO", "main_sha": manifest["main_sha"],
            "independent_paths_disjoint": True, "pr_4_5_shared_blob_identical": True,
            "stacked_edges_verified": 8, "pr_count": len(prs), "prs": results,
            "next_action": "INDEPENDENT_REVIEW_AND_POST_SQUASH_DIFF_RECONCILIATION"}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only pinned PR stack audit (NOT merge approval)")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--manifest", default="assurance/stacked_pr_snapshot.json")
    args = ap.parse_args(argv)
    try:
        with open(args.manifest, encoding="utf-8") as f:
            m = json.load(f, object_pairs_hook=_unique_keys)
        result = inspect(Path(args.repo), m)
        code = 0
    except (Blocked, OSError, ValueError, UnicodeError) as exc:
        result = {"status": "BLOCKED", "reason": exc.code if isinstance(exc, Blocked) else "MANIFEST_UNREADABLE",
                  "merge_authorized": False, "release": "NO_GO"}
        code = 3
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return code


def _unique_keys(pairs):
    value = {}
    for k, v in pairs:
        if k in value:
            raise Blocked("DUPLICATE_MANIFEST_KEYS")
        value[k] = v
    return value


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Rehearse squash integration in an isolated local Git clone; never merge PRs."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from audit_stacked_pr_snapshot import Blocked, _unique_keys, inspect


class RehearsalBlocked(Blocked):
    def __init__(self, code, *, conflict_paths=()):
        super().__init__(code)
        self.conflict_paths = tuple(sorted(conflict_paths))


def run(repo, *args, allow_failure=False):
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0",
           "GIT_ALLOW_PROTOCOL": "file"}
    try:
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                           timeout=45, check=False, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise RehearsalBlocked("GIT_REHEARSAL_UNAVAILABLE") from None
    if p.returncode and not allow_failure:
        raise RehearsalBlocked("GIT_REHEARSAL_COMMAND_FAILED")
    return p


def out(repo, *args):
    return run(repo, *args).stdout.decode("utf-8", errors="strict").strip()


def paths(raw):
    return {s.decode("utf-8", errors="strict") for s in raw.split(b"\x00") if s}


def entry(repo, treeish, path):
    result = run(repo, "ls-tree", "-z", treeish, "--", path).stdout
    if not result:
        return None
    # Compare mode/type/object id. Path is checked independently in both trees.
    if result.count(b"\x00") != 1:
        raise RehearsalBlocked("UNEXPECTED_GIT_TREE_ENTRY")
    return result.split(b"\t", 1)[0]


def rehearse(root, manifest):
    # This call checks all pinned refs and their ancestry before any scratch writes.
    baseline = inspect(root, manifest)
    with tempfile.TemporaryDirectory(prefix="boai-squash-rehearsal-") as tmp:
        scratch = Path(tmp) / "scratch"
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "file"}
        try:
            cp = subprocess.run(
                ["git", "clone", "--local", "--no-hardlinks", "--no-checkout",
                 "--quiet", str(Path(root).resolve()), str(scratch)],
                capture_output=True, timeout=90, env=env, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise RehearsalBlocked("SCRATCH_CLONE_UNAVAILABLE") from None
        if cp.returncode:
            raise RehearsalBlocked("SCRATCH_CLONE_FAILED")
        run(scratch, "config", "user.name", "Offline Synthetic Rehearsal")
        run(scratch, "config", "user.email", "offline-squash@example.invalid")
        run(scratch, "checkout", "--quiet", "-B", "scratch-main", manifest["main_sha"])
        stages = []
        for row in manifest["prs"]:
            number, parent, head = row["number"], row["base_sha"], row["head_sha"]
            expected = paths(run(scratch, "diff", "--name-only", "-z",
                                 "--no-renames", parent, head).stdout)
            if not expected:
                raise RehearsalBlocked(f"PR_{number}_EMPTY_INCREMENT")
            before_merge = out(scratch, "rev-parse", "HEAD")
            merge = run(scratch, "merge", "--squash", "--no-commit", head,
                        allow_failure=True)
            scratch_resolved = []
            if merge.returncode:
                unmerged = paths(run(scratch, "diff", "--name-only", "-z",
                                     "--diff-filter=U", allow_failure=True).stdout)
                # Only this independently inspected CI workflow change is
                # eligible for a *scratch-only* fixed-preimage resolution.
                allowed = {
                    (5, ".github/workflows/terraform-validate.yml"),
                    (11, "product/README.md"),
                    (11, "product/boai/core.py"),
                    (11, "product/boai/http_services.py"),
                    (11, "product/run.py"),
                    (11, "product/start_local.sh"),
                    (12, ".github/workflows/t116-python-azure-rest-offline.yml"),
                    (12, "product/README.md"),
                    (12, "product/boai/azure_rest.py"),
                    (12, "product/boai/bulk.py"),
                    (12, "product/boai/core.py"),
                    (12, "product/boai/http_services.py"),
                    (12, "product/tests/test_azure_rest.py"),
                }
                if not unmerged or any((number, path) not in allowed for path in unmerged):
                    raise RehearsalBlocked(
                        f"PR_{number}_SQUASH_CONFLICT" if unmerged
                        else f"PR_{number}_SQUASH_FAILED", conflict_paths=unmerged)
                for path in sorted(unmerged):
                    parent_blob = entry(scratch, parent, path)
                    previous_blob = entry(scratch, before_merge, path)
                    child_blob = entry(scratch, head, path)
                    if (path not in expected or parent_blob is None or
                            child_blob is None or previous_blob != parent_blob):
                        raise RehearsalBlocked(
                            f"PR_{number}_UNSAFE_CONFLICT_PREIMAGE",
                            conflict_paths=unmerged)
                    # Review proposal only: take the exact pinned child blob
                    # in disposable storage, never in the GitHub PR or main.
                    run(scratch, "restore", f"--source={head}",
                        "--staged", "--worktree", "--", path)
                    scratch_resolved.append(path)
                remaining = paths(run(scratch, "diff", "--name-only", "-z",
                                      "--diff-filter=U").stdout)
                if remaining:
                    raise RehearsalBlocked(f"PR_{number}_UNRESOLVED_CONFLICT",
                                           conflict_paths=remaining)
            changed = paths(run(scratch, "diff", "--cached", "--name-only", "-z",
                                "--no-renames").stdout)
            if changed - expected:
                raise RehearsalBlocked(f"PR_{number}_UNEXPECTED_STAGE_PATHS")
            staged_tree = out(scratch, "write-tree")
            for path in expected:
                if entry(scratch, staged_tree, path) != entry(scratch, head, path):
                    raise RehearsalBlocked(f"PR_{number}_INCREMENT_CONTENT_MISMATCH")
            if not changed:
                raise RehearsalBlocked(f"PR_{number}_NO_NEW_CHANGES")
            run(scratch, "commit", "--quiet", "-m", f"SYNTHETIC squash of PR {number}")
            if out(scratch, "rev-parse", "HEAD^{tree}") != staged_tree:
                raise RehearsalBlocked(f"PR_{number}_SCRATCH_TREE_DRIFT")
            stages.append({"pr": number, "increment_paths": len(expected),
                           "applied_paths": len(changed), "unchanged_paths": len(expected - changed),
                           "scratch_conflict_resolution_paths": scratch_resolved,
                           "status": "SYNTHETIC_SQUASH_RECONCILED"})
        return {"status": "PASS_SYNTHETIC_SQUASH_REHEARSAL_ONLY",
                "snapshot": baseline["status"], "stages_reconciled": len(stages),
                "main_modified": False, "existing_prs_modified": False,
                "merge_authorized": False, "release": "NO_GO", "stages": stages,
                "limitations": "No actual GitHub merge or independent review performed"}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline-only squash rehearsal")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--manifest", default="assurance/stacked_pr_snapshot.json")
    args = parser.parse_args(argv)
    try:
        with open(args.manifest, encoding="utf-8") as f:
            manifest = json.load(f, object_pairs_hook=_unique_keys)
        result, rc = rehearse(Path(args.repo), manifest), 0
    except (Blocked, OSError, ValueError, UnicodeError) as error:
        result, rc = {"status": "BLOCKED", "reason": error.code if isinstance(error, Blocked)
                      else "REHEARSAL_INPUT_ERROR", "conflict_paths": list(getattr(error, "conflict_paths", ())),
                      "merge_authorized": False, "release": "NO_GO"}, 3
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return rc


if __name__ == "__main__":
    sys.exit(main())

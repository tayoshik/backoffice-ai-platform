"""Synthetic positive/negative tests for isolated squash rehearsal."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
import unittest

from test_stacked_pr_snapshot import TestSnapshot

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "rehearse_stacked_squash.py"
sys.path.insert(0, str(SCRIPT.parent))  # Allow imported test module to resolve sibling auditor.
spec = importlib.util.spec_from_file_location("rehearse_stacked_squash", SCRIPT)
squash = importlib.util.module_from_spec(spec)
spec.loader.exec_module(squash)


class TestRehearsal(unittest.TestCase):
    def setUp(self):
        self.fixture = TestSnapshot(methodName="test_good_pinned_stack_is_not_merge_approval")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.repo = self.fixture.repo
        self.manifest = self.fixture.manifest

    def test_eleven_synthetic_squashes_match_increments(self):
        receipt = squash.rehearse(self.repo, self.manifest)
        self.assertEqual("PASS_SYNTHETIC_SQUASH_REHEARSAL_ONLY", receipt["status"])
        self.assertEqual(11, receipt["stages_reconciled"])
        self.assertEqual(list(squash_stage["pr"] for squash_stage in receipt["stages"]),
                         [1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12])
        self.assertFalse(receipt["merge_authorized"])
        self.assertEqual("NO_GO", receipt["release"])
        self.assertEqual(1, receipt["stages"][3]["unchanged_paths"])

    def test_original_source_repository_never_modified(self):
        before = self.fixture.g("status", "--porcelain=v1")
        current = self.fixture.g("rev-parse", "HEAD")
        refs = {p["number"]: self.fixture.g("rev-parse",
                "refs/remotes/origin/" + p["branch"]) for p in self.manifest["prs"]}
        squash.rehearse(self.repo, self.manifest)
        self.assertEqual(before, self.fixture.g("status", "--porcelain=v1"))
        self.assertEqual(current, self.fixture.g("rev-parse", "HEAD"))
        for row in self.manifest["prs"]:
            self.assertEqual(refs[row["number"]], self.fixture.g(
                "rev-parse", "refs/remotes/origin/" + row["branch"]))

    def test_add_add_conflict_in_realistic_stack_fails_closed(self):
        # PR #2 (independent from main) now adds a path that PR #9 also adds
        # differently, even though all pinned ancestry is otherwise valid.
        self.fixture.g("checkout", "-q", "-B", "docs/triage", self.fixture.main)
        self.fixture.write("fixtures/pr9.txt", "independent conflicting content\n")
        self.fixture.commit("synthetic conflict introduced by independent PR2")
        new_head = self.fixture.g("rev-parse", "HEAD")
        self.fixture.g("update-ref", "refs/remotes/origin/docs/triage", new_head)
        self.manifest["prs"][1]["head_sha"] = new_head
        with self.assertRaisesRegex(squash.RehearsalBlocked, "PR_9_SQUASH_CONFLICT"):
            squash.rehearse(self.repo, self.manifest)


if __name__ == "__main__":
    unittest.main()

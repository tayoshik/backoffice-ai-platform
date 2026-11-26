"""Offline, fail-closed provenance check for candidate product-source checkouts.

This deliberately does NOT run tests against Azure, an IdP, an API or real users.
Verifying source bytes never grants acceptance or deployment approval.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path, PurePosixPath

COMPONENTS = ("web", "api", "worker")
CODE_EXTENSIONS = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".cs", ".java", ".rs"}
COMMIT_SHA = re.compile(r"[0-9a-f]{40}\Z")
FILE_SHA = re.compile(r"[0-9a-f]{64}\Z")
SCHEMA = "T112_SOURCE_BINDING_V1"


def _fail(reason, details=None):
    return {"schema": SCHEMA, "source_binding": "BLOCKED", "reason": reason,
            "details": details or [], "real_sut_execution": "NOT_EXECUTED",
            "formal_st_approval": "NOT_APPROVED", "release_gate": "NO_GO"}


def _git(root: Path, *args):
    p = subprocess.run(["git", "-C", str(root), *args], text=True, capture_output=True, check=False)
    return p.returncode, p.stdout.strip()


def _relative_code_path(path: object, component: str) -> bool:
    if not isinstance(path, str) or "\\" in path or path.startswith("/"):
        return False
    p = PurePosixPath(path)
    if any(x in ("", ".", "..") for x in path.split("/")) or p.is_absolute():
        return False
    if len(p.parts) < 3 or p.suffix.lower() not in CODE_EXTENSIONS:
        return False
    if p.name.startswith("test_") or p.name.endswith((".test.js", ".spec.js", ".test.ts", ".spec.ts")):
        return False
    return tuple(p.parts[:2]) in {
        ("src", component), ("apps", component), ("services", component),
        (component, "src"), (component, "app")
    }


def evaluate_source_binding(root: Path | None = None, manifest: dict | None = None) -> dict:
    """Require a separately identified, clean Git checkout and pinned product files.

    This is *offline byte provenance only*. In particular an author-controlled
    manifest and repository are not independent proof of production provenance.
    """
    if root is None or manifest is None:
        return _fail("PRODUCT_SOURCE_AND_MANIFEST_NOT_PROVIDED")
    root = Path(root).resolve()
    if not root.is_dir():
        return _fail("SOURCE_ROOT_NOT_FOUND")
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        return _fail("INVALID_MANIFEST_SCHEMA")
    commit = manifest.get("commit")
    if not isinstance(commit, str) or not COMMIT_SHA.fullmatch(commit):
        return _fail("INVALID_SOURCE_COMMIT")
    repo = manifest.get("repository")
    if not isinstance(repo, str) or not repo.startswith("https://github.com/") or " " in repo:
        return _fail("INVALID_REPOSITORY_IDENTITY")
    if len(repo.split("/")) != 5 or not all(repo.split("/")[3:]):
        return _fail("INVALID_REPOSITORY_IDENTITY")
    rc, actual = _git(root, "rev-parse", "--verify", "HEAD")
    if rc or actual != commit:
        return _fail("GIT_HEAD_MISMATCH_OR_UNAVAILABLE")
    rc, status = _git(root, "status", "--porcelain", "--untracked-files=all")
    if rc or status:
        return _fail("SOURCE_WORKTREE_NOT_CLEAN", ["Uncommitted or untracked files exist"])
    entries = manifest.get("entries")
    if not isinstance(entries, list) or len(entries) < len(COMPONENTS):
        return _fail("THREE_COMPONENT_BINDINGS_REQUIRED")
    seen = set()
    covered = set()
    checked = []
    for e in entries:
        if not isinstance(e, dict) or set(e) != {"component", "path", "sha256"}:
            return _fail("MALFORMED_COMPONENT_ENTRY")
        component, path, digest = e["component"], e["path"], e["sha256"]
        if component not in COMPONENTS or not _relative_code_path(path, component):
            return _fail("NON_PRODUCT_OR_UNSAFE_PATH", [str(path)])
        if not isinstance(digest, str) or not FILE_SHA.fullmatch(digest):
            return _fail("INVALID_FILE_SHA256", [path])
        if path in seen:
            return _fail("DUPLICATE_SOURCE_PATH", [path])
        seen.add(path)
        f = root / path
        if not f.is_file() or f.is_symlink() or f.resolve() != (root / path).resolve():
            return _fail("SOURCE_FILE_MISSING_OR_SYMLINK", [path])
        rc, tracked = _git(root, "ls-files", "--error-unmatch", "--", path)
        if rc or not tracked:
            return _fail("SOURCE_FILE_NOT_GIT_TRACKED", [path])
        actual_digest = hashlib.sha256(f.read_bytes()).hexdigest()
        if actual_digest != digest:
            return _fail("SOURCE_SHA256_MISMATCH", [path])
        covered.add(component)
        checked.append({"component": component, "path": path, "sha256": digest})
    if covered != set(COMPONENTS):
        return _fail("THREE_COMPONENT_BINDINGS_REQUIRED", sorted(set(COMPONENTS) - covered))
    return {"schema": SCHEMA, "source_binding": "SOURCE_BYTES_VERIFIED_OFFLINE",
            "source_commit": commit, "repository_claim": repo, "verified_files": checked,
            "real_sut_execution": "NOT_EXECUTED", "formal_st_approval": "NOT_APPROVED",
            "release_gate": "NO_GO",
            "caveat": "Manifest and local Git history are not independent attestation of authentic product origin."}


def load_manifest(path: Path) -> dict:
    def no_duplicate_keys(pairs):
        d = {}
        for key, value in pairs:
            if key in d:
                raise ValueError("duplicate JSON key: " + key)
            d[key] = value
        return d
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=no_duplicate_keys,
                      parse_constant=lambda s: (_ for _ in ()).throw(ValueError("nonfinite JSON value: " + s)))

#!/usr/bin/env python3
"""Prevent Japanese text or path names in Git-tracked files. Offline only."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")
TEXT_SUFFIXES = {".md", ".txt", ".json", ".py", ".tf", ".sh", ".yml", ".yaml", ".hcl", ".example"}
TEXT_NAMES = {".gitignore", ".gitattributes", ".editorconfig"}

def has_japanese(value: str) -> bool:
    return JAPANESE.search(value) is not None

def validate_paths(paths: list[str], root: Path) -> int:
    total = 0
    for name in paths:
        if has_japanese(name):
            raise ValueError("JAPANESE_PATH:" + name)
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise ValueError("MISSING_OR_SYMLINK:" + name)
        if path.suffix in TEXT_SUFFIXES or path.name in TEXT_NAMES:
            content = path.read_text(encoding="utf-8", errors="strict")
            if has_japanese(content):
                raise ValueError("JAPANESE_CONTENT:" + name)
            total += 1
    return total

def main() -> None:
    result = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    paths = [s.decode("utf-8") for s in result.stdout.split(b"\0") if s]
    if not paths:
        raise RuntimeError("EMPTY_GIT_INDEX")
    files = validate_paths(paths, ROOT)
    print(f"ENGLISH_REPOSITORY_GATE=PASS; TEXT_FILES={files}; TRACKED_FILES={len(paths)}")
    print("HISTORICAL_COMMITS_NOT_REWRITTEN=YES")

if __name__ == "__main__":
    main()

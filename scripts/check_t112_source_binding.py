#!/usr/bin/env python3
"""T112 non-destructive offline product-source binding check."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assurance.t112_source_binding import _fail, evaluate_source_binding, load_manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-root', type=Path, help='approved LOCAL checkout of Web/API/Worker product code')
    p.add_argument('--manifest', type=Path, help='JSON with source commit and file hashes')
    p.add_argument('--enforce', action='store_true', help='return 2 unless offline source bytes verified')
    p.add_argument('--out', type=Path, help='optional JSON audit output path (new file only)')
    args = p.parse_args()
    if bool(args.source_root) != bool(args.manifest):
        result = _fail('SOURCE_ROOT_AND_MANIFEST_REQUIRED_TOGETHER')
    elif args.manifest:
        try:
            result = evaluate_source_binding(args.source_root, load_manifest(args.manifest))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            result = _fail('MANIFEST_UNREADABLE_OR_INVALID', [type(exc).__name__])
    else:
        result = evaluate_source_binding()
    rendered = json.dumps(result, ensure_ascii=True, indent=2, sort_keys=True) + '\n'
    print(rendered, end='')
    if args.out:
        try:
            with args.out.open('x', encoding='utf-8') as f:
                f.write(rendered)
        except FileExistsError:
            print('ERROR: output exists; refusing overwrite', file=sys.stderr)
            return 3
    return 2 if args.enforce and result['source_binding'] != 'SOURCE_BYTES_VERIFIED_OFFLINE' else 0


if __name__ == '__main__':
    raise SystemExit(main())

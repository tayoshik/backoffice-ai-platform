#!/usr/bin/env python3
"""Offline-only contract audit; --enforce deliberately returns 2 without approved evidence."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from assurance.t114_evidence_gate import evaluate_envelope, load_json_strict


def main() -> int:
    parser=argparse.ArgumentParser(description='T114 offline evidence shape audit; never executes an API call')
    parser.add_argument('--evidence',type=Path,help='local redacted envelope JSON (never raw tokens)')
    parser.add_argument('--enforce',action='store_true',help='return exit 2 unless real acceptance independently proven (not supported by this tool)')
    args=parser.parse_args()
    p=subprocess.run(['node',str(ROOT/'scripts/export_t114_case_registry.mjs')],capture_output=True,text=True,check=False)
    if p.returncode:
        print(json.dumps({'evidence_gate':'BLOCKED','reason':'SOURCE_REGISTRY_NODE_CHECK_FAILED',
                          'accepted_for_release':False,'release_gate':'NO_GO'})); return 2
    try:
        registry=json.loads(p.stdout)
        evidence=load_json_strict(args.evidence) if args.evidence else None
        result=evaluate_envelope(evidence,registry)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        result={'evidence_gate':'BLOCKED','reason':'INVALID_OR_UNREADABLE_EVIDENCE',
                'accepted_for_release':False,'release_gate':'NO_GO'}
    print(json.dumps(result,sort_keys=True,indent=2))
    if args.enforce or result['evidence_gate']=='BLOCKED':
        return 2
    return 0

if __name__=='__main__':
    sys.exit(main())

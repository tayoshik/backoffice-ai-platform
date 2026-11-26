#!/usr/bin/env python3
"""Print T113 offline worker reference scope without making real-SUT claims."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from assurance.t113_worker_reference import assessment
print(json.dumps(assessment(),indent=2,sort_keys=True))

"""Replays a practice night against a deployed service.

usage: python tests/live.py https://host path/to/night.json
"""
import json
import sys
import time
import uuid
from pathlib import Path

import httpx

GRADED = ("decision", "reason_codes", "matched_rules", "actions", "balance_after",
          "facts", "error")

base, path = sys.argv[1].rstrip("/"), sys.argv[2]
night = json.loads(Path(path).read_text(encoding="utf-8"))
session = f"live-{uuid.uuid4().hex[:8]}"  # a fresh night on every run

failures = 0
with httpx.Client(base_url=base, timeout=100) as client:
    print("health", client.get("/health").json())
    for item in sorted(night["deliveries"], key=lambda d: d["event"]["seq"]):
        event = {**item["event"], "session_id": session}
        started = time.time()
        response = client.post("/decide", json=event)
        took = time.time() - started
        got, want = response.json(), item["body"]
        diffs = [f"{k}: got {got.get(k)!r} want {want.get(k)!r}"
                 for k in GRADED if k in want and got.get(k) != want[k]]
        if response.status_code != item["status"]:
            diffs.insert(0, f"status {response.status_code}: {got}")
        failures += bool(diffs)
        print(f"seq {event['seq']:>3} {event['type']:<16} {took:5.2f}s "
              f"{'ok' if not diffs else 'FAIL'}")
        for diff in diffs:
            print("      ", diff)
print(f"{len(night['deliveries']) - failures}/{len(night['deliveries'])} correct")

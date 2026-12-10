"""Checks translation of varied rule wording on a deployed service.

usage: python tests/live_wording.py https://host

Each rule reads its own facts, so matched_rules and facts show whether the
English was translated correctly.
"""
import sys
import time
import uuid

import httpx

END = ", with no fraud reason, and keep checking the rest."

# (id, text, should it match the probe transfer, facts it must read)
CASES = [
    ("R01", "Approve it when the amount is more than 4999 Taka" + END, True, []),
    ("R02", "Approve it when the amount is less than 5000 Taka" + END, False, []),
    ("R03", "Hold it for the analysts as mule activity if the number of different accounts "
            "that have sent a transfer to this payee in the 15 minutes before this one, this "
            "one included, is 1 or more, and keep checking the rest.", True,
     ["f.senders_15m"]),
    ("R04", "When it is not the case that the memo contains any of these, ignoring case: "
            "\"lottery\", \"prize\", approve it" + END, False, []),
    ("R05", "Approve it if the rail is none of these: \"INTERNAL\"" + END, True, []),
    ("R06", "Approve it when the customer's risk score is 1 or more" + END, False, []),
    ("R07", "Approve it if all of an empty list of conditions are met, which is always "
            "true" + END, True, []),
    ("R08", "If both the sum of outgoing payments (transfers, MFS cash-outs, card payments "
            "and bill payments) from this account in the 30 minutes before this one, this one "
            "included, is at least 5000 Taka and the minutes since the customer's last "
            "successful login are missing or null, approve it" + END, True,
     ["f.out_sum_30m_inc", "f.mins_since_login"]),
    ("R09", "Approve it when whether the payee is new equals the number 1" + END, False,
     ["counterparty.is_new"]),
    ("R10", "Either the customer is aged 60 or more or the amount as a percentage of their "
            "average monthly outgoing is 500 or more: approve it" + END, True,
     ["txn.amount_pct_of_monthly_avg"]),
]

base = sys.argv[1].rstrip("/")
session = f"word-{uuid.uuid4().hex[:8]}"
customer = {"id": "C-1", "segment": "GENERAL", "age_band": "26-35", "account_age_days": 10,
            "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Rajshahi"}


def event(seq, kind, **extra):
    stamp = f"2026-12-10T22:{seq:02d}:00+06:00"
    return {"session_id": session, "seq": seq, "type": kind, "ts": stamp,
            "received_at": stamp, **extra}


rules = [{"id": i, "priority": n, "enabled": True, "text": t}
         for n, (i, t, _, _) in enumerate(CASES)]
start = event(1, "SESSION_START", config={
    "night_start": "2026-12-10T22:00:00+06:00", "night_end": "2026-12-11T04:00:00+06:00",
    "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
    "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000}],
    "rules": {"version": "w", "default": {"decision": "APPROVE", "reason": "NONE"},
              "rules": rules}})
probe = event(2, "TRANSFER", customer=customer, account_id="A-1", amount=5000,
              rail="NPSB", device_id="D-1", geo="Dhaka", memo="You won a LOTTERY",
              counterparty={"account_id": "X-1", "bank": "b", "name": "n",
                            "first_seen": None})

with httpx.Client(base_url=base, timeout=60) as client:
    started = time.time()
    response = client.post("/decide", json=start)
    print(f"compile of {len(rules)} rules: {time.time() - started:.2f}s "
          f"-> {response.status_code} {response.json()}")
    if response.status_code != 200:
        sys.exit(1)
    body = client.post("/decide", json=probe).json()

matched, facts = set(body["matched_rules"]), body.get("facts", {})
wrong = 0
for case_id, _, should, needed in CASES:
    problem = []
    if (case_id in matched) != should:
        problem.append(f"matched={case_id in matched}, expected {should}")
    problem += [f"fact {name} not read" for name in needed if name not in facts]
    wrong += bool(problem)
    print(case_id, "ok" if not problem else "; ".join(problem))
print("facts:", facts)
print(f"{len(CASES) - wrong}/{len(CASES)} rules translated correctly")

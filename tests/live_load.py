"""Several nights at once, each with new rule texts, against a deployed service.

usage: python tests/live_load.py https://host [nights]
"""
import asyncio
import random
import sys
import time
import uuid

import httpx

base = sys.argv[1].rstrip("/")
NIGHTS = int(sys.argv[2]) if len(sys.argv) > 2 else 5
CUSTOMER = {"id": "C-1", "segment": "GENERAL", "age_band": "26-35", "account_age_days": 10,
            "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Rajshahi"}
WORDS = [
    "Decline it as card testing when the amount is {n} Taka or more, and keep checking the rest.",
    "If the amount is less than {n} Taka, hold it for the analysts as mule activity, and keep "
    "checking the rest.",
    "Approve it with no fraud reason if this account has made 1 or more outgoing payments "
    "(transfers, MFS cash-outs, card payments or bill payments) in the 15 minutes before this "
    "one or the amount is more than {n} Taka, and keep checking the rest.",
    "When the customer's SIM was swapped {n} minutes ago or less, decline it as an account "
    "takeover and freeze the account, and don't check any further rules.",
]


async def night(client, number):
    session = f"load-{uuid.uuid4().hex[:8]}"
    threshold = random.randint(10000, 90000)

    def event(seq, kind, **extra):
        stamp = f"2026-12-10T22:{seq:02d}:00+06:00"
        return {"session_id": session, "seq": seq, "type": kind, "ts": stamp,
                "received_at": stamp, **extra}

    rules = [{"id": f"R{i}", "priority": i, "enabled": True, "text": t.format(n=threshold)}
             for i, t in enumerate(WORDS)]
    start = event(1, "SESSION_START", config={
        "night_start": "2026-12-10T22:00:00+06:00", "night_end": "2026-12-11T04:00:00+06:00",
        "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
        "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 1000000}],
        "rules": {"version": "l", "default": {"decision": "APPROVE", "reason": "NONE"},
                  "rules": rules}})
    probe = event(2, "TRANSFER", customer=CUSTOMER, account_id="A-1", amount=threshold,
                  rail="NPSB", device_id="D-1", geo="Dhaka",
                  counterparty={"account_id": "X-1", "bank": "b", "name": "n",
                                "first_seen": None})
    started = time.time()
    first = await client.post("/decide", json=start)
    took = time.time() - started
    body = (await client.post("/decide", json=probe)).json()
    right = body.get("matched_rules") == ["R0"] and body.get("decision") == "DECLINE"
    print(f"night {number}: start {first.status_code} in {took:4.1f}s, "
          f"matched {body.get('matched_rules')} {'ok' if right else 'WRONG'}")
    return right and took < 8


async def main():
    async with httpx.AsyncClient(base_url=base, timeout=60) as client:
        results = await asyncio.gather(*(night(client, n) for n in range(1, NIGHTS + 1)))
    print(f"{sum(results)}/{NIGHTS} nights correct and in time")


asyncio.run(main())

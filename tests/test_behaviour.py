"""Ordering, duplicates, errors, ledger and holds. Run: python tests/test_behaviour.py"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app import compiler  # noqa: E402
from app.main import app  # noqa: E402

HOLD_BIG = {"when": {"fact": "event.amount", "op": "gte", "value": 100},
            "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False},
            "stop": False}


async def offline(texts, skip=0):
    return {text: HOLD_BIG for text in texts}


compiler.translate_batch = offline

CUSTOMER = {"id": "C-1", "segment": "GENERAL", "age_band": "26-35", "account_age_days": 10,
            "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Rajshahi"}


def event(seq, kind, **extra):
    stamp = f"2026-12-10T22:{seq:02d}:00+06:00"
    return {"session_id": "S-T", "seq": seq, "type": kind, "ts": stamp,
            "received_at": stamp, **extra}


def transfer(seq, amount):
    return event(seq, "TRANSFER", customer=CUSTOMER, account_id="A-1", amount=amount,
                 rail="INTERNAL", device_id="D-1", geo="Dhaka",
                 counterparty={"account_id": "A-2", "bank": "BCB", "name": "x",
                               "first_seen": None})


START = event(1, "SESSION_START", config={
    "night_start": "2026-12-10T22:00:00+06:00", "night_end": "2026-12-11T04:00:00+06:00",
    "hold_capacity_per_hour": 1, "gap_timeout_ms": 300,
    "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 1000},
                 {"account_id": "A-2", "customer_id": "C-2", "balance": 0}],
    "rules": {"version": "1", "default": {"decision": "APPROVE", "reason": "NONE"},
              "rules": [{"id": "R-1", "priority": 1, "enabled": True, "text": "t"}]}})


async def main():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as client:
        async def send(body):
            r = await client.post("/decide", json=body)
            return r.status_code, r.json()

        assert (await send(transfer(2, 5)))[1] == {"error": "UNKNOWN_SESSION"}
        assert (await client.post("/decide", content=b"[1")).json() == {"error": "MALFORMED_JSON"}
        assert (await send(START))[0] == 200
        assert (await send({**transfer(2, 5), "amount": 1.5}))[1] == {"error": "INVALID_FIELD"}
        assert (await send({**transfer(2, 5), "amount": None}))[1] == {"error": "MISSING_FIELD"}

        _, held = await send(transfer(2, 400))
        assert held["decision"] == "HOLD" and held["balance_after"] == 600, held
        assert (await send(transfer(2, 400)))[1] == held
        assert (await send(transfer(2, 401)))[1] == {"error": "PAYLOAD_MISMATCH"}

        _, capped = await send(transfer(3, 100))
        assert capped["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"], capped
        assert capped["balance_after"] == 500

        await send(event(4, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD"))
        _, after = await send(transfer(5, 50))
        assert after["balance_after"] == 850, after

        _, skipped = await send(transfer(7, 50))      # seq 6 never arrives in time
        assert skipped["balance_after"] == 800, skipped
        assert (await send(transfer(6, 50)))[1] == {"error": "STALE_SEQ"}

        rush = await asyncio.gather(*(send(transfer(s, 90)) for s in range(8, 28)))
        assert sum(b["decision"] == "APPROVE" for _, b in rush) == 8, "overdraft"
    print("all behaviour checks passed")


asyncio.run(main())

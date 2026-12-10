"""Harder cases from the problem statement. Run: python tests/test_edge_cases.py"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app import compiler  # noqa: E402
from app.main import app  # noqa: E402


def leaf(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


def outcome(when, decision, reason="NONE", freeze=False, stop=False):
    return {"when": when, "then": {"decision": decision, "reason": reason, "freeze": freeze},
            "stop": stop}


TABLE = {
    "freeze": outcome(leaf("event.amount", "gte", 9000), "DECLINE", "ACCOUNT_TAKEOVER", True),
    "hold": outcome(leaf("event.amount", "gte", 100), "HOLD", "MULE_ACTIVITY"),
    "fraud": outcome(leaf("counterparty.confirmed_fraud", "eq", True), "DECLINE",
                     "MULE_ACTIVITY"),
}
slow = False


async def offline(texts, skip=0):
    if slow:
        return None  # the model cannot be reached
    return {t: TABLE[t] for t in texts}


compiler.translate_batch = offline

CUSTOMER = {"id": "C-1", "segment": "GENERAL", "age_band": "26-35", "account_age_days": 10,
            "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Rajshahi"}


def make(session):
    def event(seq, kind, **extra):
        stamp = f"2026-12-10T22:{seq:02d}:00+06:00"
        return {"session_id": session, "seq": seq, "type": kind, "ts": stamp,
                "received_at": stamp, **extra}

    def transfer(seq, amount, payee="A-2", rail="INTERNAL"):
        return event(seq, "TRANSFER", customer=CUSTOMER, account_id="A-1", amount=amount,
                     rail=rail, device_id="D-1", geo="Rajshahi",
                     counterparty={"account_id": payee, "bank": "b", "name": "n",
                                   "first_seen": None})

    def start(texts, capacity=5):
        rules = [{"id": f"R-{t}", "priority": n, "enabled": True, "text": t}
                 for n, t in enumerate(texts)]
        return event(1, "SESSION_START", config={
            "night_start": "2026-12-10T22:00:00+06:00",
            "night_end": "2026-12-11T04:00:00+06:00",
            "hold_capacity_per_hour": capacity, "gap_timeout_ms": 300,
            "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 20000},
                         {"account_id": "A-2", "customer_id": "C-2", "balance": 0}],
            "rules": {"version": "1", "default": {"decision": "APPROVE", "reason": "NONE"},
                      "rules": rules}})

    return event, transfer, start


async def main():
    global slow
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test", timeout=30) as client:
        async def send(body):
            return (await client.post("/decide", json=body)).json()

        # LEGIT captures the hold and credits the internal receiver exactly once
        event, transfer, start = make("legit")
        await send(start(["hold", "fraud"]))
        held = await send(transfer(2, 500))
        assert held["decision"] == "HOLD" and held["balance_after"] == 19500, held
        await send(event(3, "ANALYST_VERDICT", ref_seq=2, verdict="LEGIT"))
        await send(event(4, "ANALYST_VERDICT", ref_seq=2, verdict="LEGIT"))
        credit = await send(event(5, "SALARY_CREDIT", customer={**CUSTOMER, "id": "C-2"},
                                  account_id="A-2", amount=1, source="x"))
        assert credit["balance_after"] == 501, credit

        # a FRAUD verdict marks the payee even for a payment already settled
        await send(event(6, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD"))
        flagged = await send(transfer(7, 50))
        assert flagged["matched_rules"] == ["R-fraud"], flagged
        assert flagged["facts"] == {"counterparty.confirmed_fraud": True}, flagged

        # freeze stops money out but not money in
        event, transfer, start = make("freeze")
        await send(start(["freeze", "hold"]))
        frozen = await send(transfer(2, 9000))
        assert frozen["decision"] == "DECLINE" and frozen["actions"], frozen
        assert frozen["reason_codes"] == ["ACCOUNT_TAKEOVER", "MULE_ACTIVITY"], frozen
        after = await send(transfer(3, 1))
        assert after["reason_codes"] == ["ACCOUNT_FROZEN"] and "facts" not in after, after
        inbound = await send(event(4, "SALARY_CREDIT", customer=CUSTOMER, account_id="A-1",
                                   amount=5, source="x"))
        assert inbound["balance_after"] == 20005, inbound

        # a burst delivered backwards is still applied in order
        event, transfer, start = make("order")
        await send(start([]))

        async def later(seq, delay):
            await asyncio.sleep(delay)
            return seq, await send(transfer(seq, seq))

        results = dict(await asyncio.gather(
            *(later(seq, (31 - seq) * 0.003) for seq in range(2, 31))))
        spent = 0
        for seq in range(2, 31):
            spent += seq
            assert results[seq]["balance_after"] == 20000 - spent, (seq, results[seq])

        # an unreachable model must not make queued payments time out one after another
        slow = True
        event, transfer, start = make("slow")
        began = time.time()
        await send({**start(["never translated"])})
        replies = await asyncio.gather(*(send(transfer(s, 10)) for s in range(2, 12)))
        took = time.time() - began
        assert all(r["decision"] == "APPROVE" for r in replies), replies
        assert took < 12, f"queued payments took {took:.1f}s"
    print("all edge cases passed")


asyncio.run(main())

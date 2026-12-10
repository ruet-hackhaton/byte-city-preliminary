"""Replays a practice night in-process and compares every graded field.

usage: python tests/replay.py path/to/night.json [compiled_rules.json]

The optional second file maps rule text to its compiled form, so the engine can
be tested without calling the model.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app import compiler  # noqa: E402
from app.main import app  # noqa: E402

GRADED = ("decision", "reason_codes", "matched_rules", "actions", "balance_after",
          "facts", "error")


async def main():
    night = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if len(sys.argv) > 2:
        known = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))

        async def offline(texts, skip=0):
            return {text: known[text] for text in texts}

        compiler.translate_batch = offline

    deliveries = night["deliveries"]
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                 timeout=10) as client:
        async def send(item, delay=0.0):
            await asyncio.sleep(delay)
            return item, await client.post("/decide", json=item["event"])

        results, i = [], 0
        while i < len(deliveries):
            wave = [deliveries[i]]
            tag = (deliveries[i]["wave"], deliveries[i].get("block"))
            i += 1
            while tag[0] != "seq" and i < len(deliveries) and (
                    deliveries[i]["wave"], deliveries[i].get("block")) == tag:
                wave.append(deliveries[i])
                i += 1
            order = wave
            if tag[0] == "ooo":
                order = sorted(wave, key=lambda d: -d["event"]["seq"])
            results += await asyncio.gather(
                *(send(item, n * 0.05) for n, item in enumerate(order)))

    failures = 0
    for item, response in results:
        got, want = response.json(), item["body"]
        diffs = [f"{k}: got {got.get(k)!r} want {want.get(k)!r}"
                 for k in GRADED if k in want and got.get(k) != want[k]]
        if response.status_code != item["status"]:
            diffs.insert(0, f"status: got {response.status_code} want {item['status']}")
        failures += bool(diffs)
        event = item["event"]
        print(f"seq {event['seq']:>3} {event['type']:<16} {'ok' if not diffs else 'FAIL'}")
        for diff in diffs:
            print("      ", diff)
    print(f"{len(results) - failures}/{len(results)} deliveries correct")
    sys.exit(1 if failures else 0)


asyncio.run(main())

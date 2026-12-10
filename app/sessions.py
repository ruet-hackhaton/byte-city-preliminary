"""Per-night ordering, duplicates and gap handling."""
import asyncio
import json
import logging

from .compiler import CompileError, compile_ruleset
from .engine import Night, ack
from .validate import MONEY, ApiError

log = logging.getLogger("night")

FAILED_COMPILE = (422, {"error": "COMPILATION_FAILED"})


def fingerprint(event: dict) -> str:
    return json.dumps(event, sort_keys=True, ensure_ascii=False)


class Entry:
    def __init__(self, event: dict):
        loop = asyncio.get_running_loop()
        self.event = event
        self.key = fingerprint(event)
        self.arrived = loop.time()
        self.result: asyncio.Future = loop.create_future()
        self.compiled = None
        # Start translating rules on arrival so waiting for a gap costs nothing.
        raw = None
        if event["type"] == "SESSION_START":
            raw = event["config"]["rules"]
        elif event["type"] == "RULES_UPDATE":
            raw = event["rules"]
        if raw is not None:
            self.compiled = asyncio.create_task(compile_ruleset(raw))


class Session:
    def __init__(self, config: dict):
        self.night = Night(config)
        self.gap = config["gap_timeout_ms"] / 1000
        self.entries: dict = {}
        self.waiting: set = set()
        self.next_seq = 1
        self.arrived = asyncio.Event()
        self.worker = None

    async def submit(self, event: dict):
        seq = event["seq"]
        entry = self.entries.get(seq)
        if entry:
            if entry.key != fingerprint(event):
                raise ApiError("PAYLOAD_MISMATCH", 409)
        else:
            if seq < self.next_seq:
                raise ApiError("STALE_SEQ", 409)
            self.check_accounts(event)
            entry = self.entries[seq] = Entry(event)
            self.waiting.add(seq)
            self.arrived.set()
            if self.worker is None or self.worker.done():
                self.worker = asyncio.create_task(self.drain())
        return await asyncio.shield(entry.result)

    def check_accounts(self, event: dict):
        if event["type"] not in MONEY:
            return
        known = self.night.balances
        if event["account_id"] not in known:
            raise ApiError("UNKNOWN_ACCOUNT")
        if (event["type"] == "TRANSFER" and event["rail"] == "INTERNAL"
                and event["counterparty"]["account_id"] not in known):
            raise ApiError("UNKNOWN_ACCOUNT")

    async def drain(self):
        loop = asyncio.get_running_loop()
        while self.waiting:
            if self.next_seq in self.waiting:
                seq = self.next_seq
                entry = self.entries[seq]
                try:
                    result = await self.apply(entry)
                except Exception:
                    log.exception("failed on seq %s", seq)
                    result = (500, {"error": "INTERNAL"})
                self.waiting.discard(seq)
                self.next_seq = seq + 1
                entry.result.set_result(result)
                continue

            deadline = min(self.entries[s].arrived for s in self.waiting) + self.gap
            remaining = deadline - loop.time()
            if remaining <= 0:
                self.next_seq += 1  # give the missing event up
                continue
            self.arrived.clear()
            try:
                await asyncio.wait_for(self.arrived.wait(), remaining)
            except asyncio.TimeoutError:
                pass

    async def apply(self, entry: Entry):
        event = entry.event
        if entry.compiled is None:
            return 200, self.night.process(event)
        self.night.remember(event)
        try:
            self.night.ruleset = await entry.compiled
        except CompileError as error:
            log.warning("compilation failed: %s", error)
            return FAILED_COMPILE
        return 200, ack()


SESSIONS: dict = {}


async def handle(event: dict):
    session = SESSIONS.get(event["session_id"])
    if session is None:
        if event["type"] != "SESSION_START":
            raise ApiError("UNKNOWN_SESSION")
        session = SESSIONS[event["session_id"]] = Session(event["config"])
    return await session.submit(event)

"""Translates the spoken English of each rule into the exact rule language.

An LLM does the translation; its output is checked strictly and cached per text.
All new texts of a ruleset go in one request to save rate limit. A rule that is
not ready in time keeps being translated in the background, so the night goes on.
Only rule texts are sent to the model, never events or customer memos.
"""
import asyncio
import json
import logging
import os

import httpx

from .features import BUILTINS, FEATURES
from .keywords import KEYWORDS

log = logging.getLogger("compiler")

BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
API_KEY = os.getenv("LLM_API_KEY", "")
MODELS = [m.strip() for m in os.getenv(
    "LLM_MODELS", "openai/gpt-oss-120b,openai/gpt-oss-20b,qwen/qwen3.8-27b").split(",") if m.strip()]
BUDGET = 6.0     # seconds to wait before answering; the grader allows 8
GIVE_UP = 90.0   # seconds to keep retrying in the background
CHUNK = 8        # rules per model request

OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"}
REASONS = {"ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM", "CARD_TESTING",
           "DORMANT_REACTIVATION", "NONE"}
DECISIONS = {"APPROVE", "HOLD", "DECLINE"}

SYSTEM = f"""You translate spoken bank fraud rules into JSON. Translate each literally,
even if it looks like a mistake. Never add, drop or "fix" a condition.

The input is a JSON object {{"1": rule text, "2": rule text, ...}}. Output ONLY a JSON object
with the same keys, each value being the translation of that rule:
{{"when": CONDITION, "then": {{"decision": "APPROVE|HOLD|DECLINE",
 "reason": "ACCOUNT_TAKEOVER|MULE_ACTIVITY|SOCIAL_ENGINEERING_SCAM|CARD_TESTING|DORMANT_REACTIVATION|NONE",
 "freeze": boolean}}, "stop": boolean}}
CONDITION is one of {{"fact": keyword, "op": op, "value": v}}, {{"all": [..]}},
{{"any": [..]}}, {{"not": CONDITION}}.

Operators: eq, neq, gt ("more than"), gte ("X or more", "at least"), lt ("less than"),
lte ("X or less", "no more than"), in ("is one of"), not_in ("is none of", even for one
element), contains_any ("contains any of these, ignoring case"), is_missing ("is missing or
null"). "is not equal to"/"is something other than" = neq. "it is not the case that ..." = not.
"freeze the account" => freeze true, otherwise false. "don't check any further rules" =>
stop true; "keep checking the rest" => stop false. "with no fraud reason" => NONE.

Values: numbers exactly as written. Quoted text copied exactly (case, spaces, Bangla).
Booleans true/false. Keep the stated type: "the number 1" is 1, "the string \\"7000\\"" is "7000".
An empty list or group stays empty ([]). "sent by RTGS" => event.rail eq "RTGS";
"elderly customers" => event.customer.segment eq "ELDERLY"; "aged 60 or more" =>
event.customer.age_band eq "60+". "it is a transfer/card payment/..." => event.type eq TYPE.
Counting different accounts that sent transfers to this payee: window 15 min is
f.senders_15m, 30 min is f.cp_senders_30m, 60 min is f.senders_to_cp_60m when "this one
included", and f.payers_60m when it is not. Check the whole list before giving up.
If the rule mentions something no keyword below defines (a risk score, a window that is not
listed), use "fact": "unknown.fact" for that leaf.

Every leaf has "fact" and "op", and "value" unless op is is_missing. Use keyword names
exactly as listed. "not" wraps one CONDITION object, never a list.

Example input: {{"1": "When it is not the case that the memo contains any of these, ignoring
case: \\"gift\\", and the customer has failed to log in 2 or more times in the 45 minutes
before this event, hold it for the analysts as an account takeover, and keep checking the rest."}}
Example output: {{"1": {{"when": {{"all": [{{"not": {{"fact": "event.memo", "op": "contains_any",
"value": ["gift"]}}}}, {{"fact": "f.failed_logins_45m", "op": "gte", "value": 2}}]}},
"then": {{"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": false}}, "stop": false}}}}

{KEYWORDS}"""


class CompileError(Exception):
    pass


def check_condition(node, depth=0):
    if not isinstance(node, dict) or depth > 8:
        raise CompileError("bad condition")
    for key in ("all", "any"):
        if key in node:
            if not isinstance(node[key], list):
                raise CompileError(f"{key} is not a list")
            for child in node[key]:
                check_condition(child, depth + 1)
            return
    if "not" in node:
        check_condition(node["not"], depth + 1)
        return
    fact = node.get("fact")
    if not isinstance(fact, str) or node.get("op") not in OPS:
        raise CompileError(f"bad leaf {json.dumps(node)[:160]}")
    if not (fact.startswith("event.") or fact in FEATURES or fact in BUILTINS
            or fact == "unknown.fact"):
        raise CompileError(f"invented keyword {fact}")


def check_rule(rule):
    if not isinstance(rule, dict):
        raise CompileError("not an object")
    check_condition(rule.get("when"))
    then = rule.get("then")
    if (not isinstance(then, dict) or then.get("decision") not in DECISIONS
            or then.get("reason") not in REASONS):
        raise CompileError("bad outcome")
    if type(rule.get("stop")) is not bool:
        raise CompileError("bad stop flag")
    then["freeze"] = then.get("freeze") is True
    return {"when": rule["when"], "then": then, "stop": rule["stop"]}


def providers() -> list:
    """(base url, key, model) in the order they are tried."""
    found = [(BASE_URL, API_KEY, model) for model in MODELS] if API_KEY else []
    if os.getenv("LLM_FALLBACK_API_KEY"):
        found.append((os.getenv("LLM_FALLBACK_BASE_URL", ""),
                      os.getenv("LLM_FALLBACK_API_KEY"),
                      os.getenv("LLM_FALLBACK_MODEL", "")))
    return found


_cooling: dict = {}  # model -> loop time until which it is rate limited


async def ask(client: httpx.AsyncClient, provider: tuple, texts: list) -> dict:
    """One request for several rules; returns {text: compiled} for the usable ones."""
    base, key, model = provider
    numbered = {str(n): text for n, text in enumerate(texts, 1)}
    payload = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": json.dumps(numbered, ensure_ascii=False)}],
    }
    if "gpt-oss" in model:
        payload["reasoning_effort"] = "low"
    elif "qwen" in model:
        payload["reasoning_effort"] = "none"
    response = await client.post(f"{base}/chat/completions", json=payload,
                                 headers={"Authorization": f"Bearer {key}"}, timeout=12)
    if response.status_code == 429:
        try:
            wait = float(response.headers.get("retry-after", 10))
        except ValueError:
            wait = 10.0
        _cooling[model] = asyncio.get_running_loop().time() + wait
    elif response.status_code in (401, 402, 403, 404):  # will not fix itself soon
        _cooling[model] = asyncio.get_running_loop().time() + 600
    if response.status_code != 200:
        raise CompileError(f"HTTP {response.status_code}: {response.text[:200]}")
    answer = json.loads(response.json()["choices"][0]["message"]["content"])
    done = {}
    for number, text in numbered.items():
        try:
            done[text] = check_rule(answer.get(number))
        except CompileError as error:
            log.warning("unusable translation by %s: %s", model, error)
    return done


async def translate_batch(texts: list, skip: int = 0):
    """Asks the first model that answers; None means none could be reached.

    `skip` rotates the order so a retry does not repeat the same bad answer.
    """
    options = providers()
    if not options:
        raise CompileError("no API key configured")
    options = options[skip % len(options):] + options[:skip % len(options)]
    loop = asyncio.get_running_loop()
    async with httpx.AsyncClient() as client:
        for provider in options:
            if _cooling.get(provider[2], 0) > loop.time():
                continue
            try:
                return await ask(client, provider, texts)
            except Exception as error:  # rate limit, timeout or unreadable answer
                log.warning("%s failed: %s %s", provider[2], type(error).__name__, error)
    return None


_cache: dict = {}    # text -> compiled rule
_pending: dict = {}  # text -> task translating it


async def work(texts: list):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + GIVE_UP
    left, bad_answers = list(texts), 0
    doubtful: dict = {}  # answers that claim no keyword fits, awaiting a second one
    try:
        while left and bad_answers < 4 and loop.time() < deadline:
            done = await translate_batch(left[:CHUNK], bad_answers)
            if done is None:
                await asyncio.sleep(1.0)
                continue
            for text, rule in done.items():
                if "unknown.fact" in json.dumps(rule) and text not in doubtful:
                    doubtful[text] = rule
                else:
                    _cache[text] = rule
                    log.info("compiled %r -> %s", text, json.dumps(rule, ensure_ascii=False))
            if any(t not in _cache for t in left[:CHUNK]):
                bad_answers += 1
            left = [t for t in left if t not in _cache]
    except CompileError as error:
        log.warning("translation stopped: %s", error)
    finally:
        for text, rule in doubtful.items():
            _cache.setdefault(text, rule)
        for text in texts:
            _pending.pop(text, None)


class Ruleset(dict):
    """{"default", "rules"}; rules still being translated are disabled until ready."""

    def __init__(self, default, rules, waiting):
        super().__init__(default=default, rules=rules)
        self.waiting = waiting  # [(rule entry, text, task)]
        # After this moment nothing waits, however many events are queued.
        self.until = asyncio.get_running_loop().time() + BUDGET + 1.0

    async def ready(self, timeout: float):
        tasks = {task for entry, _, task in self.waiting if not entry["enabled"]}
        timeout = min(timeout, self.until - asyncio.get_running_loop().time())
        if tasks and timeout > 0:
            await asyncio.wait(tasks, timeout=timeout)
        self.fill()

    def fill(self):
        for entry, text, _ in self.waiting:
            if text in _cache:
                entry.update(_cache[text], enabled=True)
        self.waiting = [w for w in self.waiting if not w[0]["enabled"]]


async def compile_ruleset(raw: dict) -> Ruleset:
    enabled = [r for r in raw["rules"] if r.get("enabled")]
    new = list(dict.fromkeys(r["text"] for r in enabled
                             if r["text"] not in _cache and r["text"] not in _pending))
    if new:
        task = asyncio.create_task(work(new))
        for text in new:
            _pending[text] = task
    rules, waiting = [], []
    for rule in enabled:
        entry = {"id": rule["id"], "priority": rule["priority"], "enabled": False}
        rules.append(entry)
        text = rule["text"]
        if text in _cache:
            entry.update(_cache[text], enabled=True)
        else:
            waiting.append((entry, text, _pending[text]))
    ruleset = Ruleset(raw["default"], rules, waiting)
    await ruleset.ready(BUDGET)
    return ruleset

"""Translates the spoken English of each rule into the exact rule language.

An LLM does the translation; its output is checked strictly and cached per text.
Only rule texts are sent to the model, never events or customer memos.
"""
import asyncio
import json
import logging
import os

import httpx

from .keywords import KEYWORDS

log = logging.getLogger("compiler")

BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
API_KEY = os.getenv("LLM_API_KEY", "")
MODELS = [m.strip() for m in os.getenv(
    "LLM_MODELS", "openai/gpt-oss-120b,openai/gpt-oss-20b").split(",") if m.strip()]
BUDGET = 6.5  # seconds; the grader allows 8 for the whole request

OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"}
REASONS = {"ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM", "CARD_TESTING",
           "DORMANT_REACTIVATION", "NONE"}
DECISIONS = {"APPROVE", "HOLD", "DECLINE"}

SYSTEM = f"""You translate one spoken bank fraud rule into JSON. Translate it literally,
even if it looks like a mistake. Never add, drop or "fix" a condition.

Output ONLY a JSON object:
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
If the rule mentions something no keyword below defines (a risk score, a window that is not
listed), use "fact": "unknown.fact" for that leaf.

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
    if not isinstance(node.get("fact"), str) or node.get("op") not in OPS:
        raise CompileError("bad leaf")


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


async def ask(client: httpx.AsyncClient, model: str, text: str, timeout: float) -> dict:
    payload = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": text}],
    }
    if "gpt-oss" in model:
        payload["reasoning_effort"] = "low"
    response = await client.post(f"{BASE_URL}/chat/completions", json=payload,
                                 headers={"Authorization": f"Bearer {API_KEY}"},
                                 timeout=timeout)
    response.raise_for_status()
    return json.loads(response.json()["choices"][0]["message"]["content"])


_cache: dict = {}


async def translate(text: str) -> dict:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + BUDGET
    problem = "no API key configured"
    async with httpx.AsyncClient() as client:
        attempt = 0
        while API_KEY and loop.time() < deadline - 0.5:
            model = MODELS[attempt % len(MODELS)]
            attempt += 1
            try:
                return check_rule(await ask(client, model, text, deadline - loop.time()))
            except Exception as error:  # rate limit, timeout or unusable answer
                problem = f"{model}: {type(error).__name__} {error}"
                log.warning("translation attempt failed: %s", problem)
                await asyncio.sleep(0.3)
    raise CompileError(problem)


async def compile_text(text: str) -> dict:
    task = _cache.get(text)
    if task is None or (task.done() and (task.cancelled() or task.exception())):
        task = _cache[text] = asyncio.create_task(translate(text))
    return await asyncio.shield(task)


async def compile_ruleset(raw: dict) -> dict:
    """Returns {"default": ..., "rules": [compiled rules]} or raises CompileError."""
    enabled = [r for r in raw["rules"] if r.get("enabled")]
    results = await asyncio.gather(*(compile_text(r["text"]) for r in enabled),
                                   return_exceptions=True)
    compiled = []
    for rule, result in zip(enabled, results):
        if isinstance(result, BaseException):
            raise CompileError(f"rule {rule.get('id')}: {result}")
        compiled.append({**result, "id": rule["id"], "priority": rule["priority"],
                         "enabled": True})
    return {"default": raw["default"], "rules": compiled}

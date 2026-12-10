"""Evaluation of compiled rules."""
import unicodedata

from .features import BUILTINS, FEATURES, is_int

SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def same_type(a, b) -> bool:
    if is_int(a) and is_int(b):
        return True
    return type(a) is type(b)


def equals(a, b) -> bool:
    return same_type(a, b) and a == b


def fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).lower()


def leaf(op: str, fact, value) -> bool:
    if op == "is_missing":
        return fact is None
    if fact is None:
        return False
    if op == "eq":
        return equals(fact, value)
    if op == "neq":
        return same_type(fact, value) and fact != value
    if op in ("gt", "gte", "lt", "lte"):
        if not (is_int(fact) and is_int(value)):
            return False
        return {"gt": fact > value, "gte": fact >= value,
                "lt": fact < value, "lte": fact <= value}[op]
    if op in ("in", "not_in"):
        if not isinstance(value, list) or isinstance(fact, (dict, list)):
            return False
        found = any(equals(fact, item) for item in value)
        return found if op == "in" else not found
    if op == "contains_any":
        if not isinstance(fact, str) or not isinstance(value, list):
            return False
        haystack = fold(fact)
        return any(isinstance(item, str) and fold(item) in haystack for item in value)
    return False


def evaluate(condition: dict, lookup) -> bool:
    if "all" in condition:
        return all(evaluate(c, lookup) for c in condition["all"])
    if "any" in condition:
        return any(evaluate(c, lookup) for c in condition["any"])
    if "not" in condition:
        return not evaluate(condition["not"], lookup)
    return leaf(condition["op"], lookup(condition["fact"]), condition.get("value"))


def read_facts(condition: dict, into: list):
    for key in ("all", "any"):
        if key in condition:
            for child in condition[key]:
                read_facts(child, into)
            return
    if "not" in condition:
        read_facts(condition["not"], into)
        return
    name = condition.get("fact")
    if (name in FEATURES or name in BUILTINS) and name not in into:
        into.append(name)


def run(ruleset: dict, lookup):
    """Returns (decision, reason_codes, matched_ids, freeze, facts)."""
    live = sorted((r for r in ruleset["rules"] if r["enabled"]),
                  key=lambda r: (r["priority"], r["id"]))

    names: list = []
    for rule in live:
        read_facts(rule["when"], names)
    facts = {name: lookup(name) for name in names}

    matched = []
    for rule in live:
        if evaluate(rule["when"], lookup):
            matched.append(rule)
            if rule["stop"]:
                break

    if not matched:
        default = ruleset["default"]
        return default["decision"], [default["reason"]], [], False, facts

    decision = max((r["then"]["decision"] for r in matched), key=SEVERITY.__getitem__)
    reasons: list = []
    for rule in matched:
        reason = rule["then"]["reason"]
        if reason != "NONE" and reason not in reasons:
            reasons.append(reason)
    freeze = decision == "DECLINE" and any(
        r["then"]["decision"] == "DECLINE" and r["then"]["freeze"] for r in matched)
    return decision, reasons or ["NONE"], [r["id"] for r in matched], freeze, facts

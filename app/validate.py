"""Request validation. Raises ApiError with the exact status and code."""
import re
from datetime import date, datetime

TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}
RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
ENTRY_MODES = {"ONLINE", "POS"}
VERDICTS = {"FRAUD", "LEGIT"}

MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
MONEY = MONEY_IN | MONEY_OUT


class ApiError(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code = code
        self.status = status


def need(obj: dict, key: str):
    value = obj.get(key)
    if value is None:
        raise ApiError("MISSING_FIELD")
    return value


def string(value):
    if not isinstance(value, str):
        raise ApiError("INVALID_FIELD")


def integer(value, minimum=None):
    if type(value) is not int or (minimum is not None and value < minimum):
        raise ApiError("INVALID_FIELD")


def boolean(value):
    if type(value) is not bool:
        raise ApiError("INVALID_FIELD")


def mapping(value):
    if not isinstance(value, dict):
        raise ApiError("INVALID_FIELD")


def one_of(allowed):
    def check(value):
        if not isinstance(value, str) or value not in allowed:
            raise ApiError("INVALID_FIELD")
    return check


def timestamp(value):
    if not isinstance(value, str) or not TS_RE.fullmatch(value):
        raise ApiError("INVALID_FIELD")
    try:
        datetime.fromisoformat(value)
    except ValueError:
        raise ApiError("INVALID_FIELD")


def fields(obj: dict, spec: dict):
    for key, check in spec.items():
        check(need(obj, key))


def block(spec: dict):
    def check(value):
        mapping(value)
        fields(value, spec)
    return check


amount = lambda v: integer(v, 1)
count = lambda v: integer(v, 0)

customer = block({
    "id": string, "segment": one_of(SEGMENTS), "age_band": one_of(AGE_BANDS),
    "account_age_days": count, "last_active_days": count,
    "avg_monthly_out": count, "home_geo": string,
})


def counterparty(value):
    block({"account_id": string, "bank": string, "name": string})(value)
    if "first_seen" not in value:
        raise ApiError("MISSING_FIELD")
    seen = value["first_seen"]
    if seen is None:
        return
    if not isinstance(seen, str) or not DATE_RE.fullmatch(seen):
        raise ApiError("INVALID_FIELD")
    try:
        date.fromisoformat(seen)
    except ValueError:
        raise ApiError("INVALID_FIELD")


beneficiary = block({"account_id": string, "bank": string, "name": string})
merchant = block({"id": string, "category": string, "country": string})


def accounts(value):
    if not isinstance(value, list):
        raise ApiError("INVALID_FIELD")
    for entry in value:
        block({"account_id": string, "customer_id": string, "balance": count})(entry)


def ruleset(value):
    mapping(value)
    if not isinstance(need(value, "rules"), list):
        raise ApiError("INVALID_FIELD")
    mapping(need(value, "default"))


config = block({
    "night_start": timestamp, "night_end": timestamp,
    "hold_capacity_per_hour": count, "gap_timeout_ms": count,
    "accounts": accounts, "rules": ruleset,
})

money = {"customer": customer, "account_id": string, "amount": amount}

TYPES = {
    "ANALYST_VERDICT": {"ref_seq": lambda v: integer(v, 1), "verdict": one_of(VERDICTS)},
    "BENEFICIARY_ADD": {"customer": customer, "beneficiary": beneficiary},
    "BILL_PAY": {**money, "biller_category": string},
    "CARD_TXN": {**money, "card_id": string, "merchant": merchant,
                 "entry_mode": one_of(ENTRY_MODES)},
    "DEVICE_CHANGE": {"customer": customer, "old_device_id": string, "new_device_id": string},
    "LOGIN": {"customer": customer, "device_id": string, "geo": string, "success": boolean},
    "MFS_CASHOUT": {**money, "agent_id": string, "geo": string},
    "PASSWORD_RESET": {"customer": customer, "device_id": string, "method": string},
    "REMITTANCE_IN": {**money, "source_country": string},
    "RULES_UPDATE": {"rules": ruleset},
    "SALARY_CREDIT": {**money, "source": string},
    "SESSION_END": {},
    "SESSION_START": {"config": config},
    "SIM_SWAP": {"customer": customer},
    "TRANSFER": {**money, "rail": one_of(RAILS), "device_id": string, "geo": string,
                 "counterparty": counterparty},
}


def validate(event: dict):
    fields(event, {"session_id": string, "seq": lambda v: integer(v, 1), "type": string})
    if event["type"] not in TYPES:
        raise ApiError("UNKNOWN_TYPE")
    fields(event, {"ts": timestamp, "received_at": timestamp})
    fields(event, TYPES[event["type"]])
    memo = event.get("memo")
    if event["type"] in ("TRANSFER", "MFS_CASHOUT") and memo is not None:
        string(memo)
    if event["type"] == "SESSION_START" and event["seq"] != 1:
        raise ApiError("INVALID_FIELD")

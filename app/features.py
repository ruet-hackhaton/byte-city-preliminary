"""Features and built-in facts from the keyword table."""
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable, Optional

from .validate import MONEY_OUT

MISSING = None


@dataclass(frozen=True)
class Feature:
    types: tuple
    key: str
    agg: str  # count | distinct | max | sum | last | since
    window: Optional[int] = None
    field: Optional[str] = None
    include: bool = False
    where: Optional[Callable[[dict], bool]] = None


def get(event: dict, path: str):
    node = event
    for part in path.split("."):
        if not isinstance(node, dict):
            return MISSING
        node = node.get(part)
        if node is None:
            return MISSING
    return node


def is_int(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def failed(e):
    return e.get("success") is False


def succeeded(e):
    return e.get("success") is True


def amount_at_least_10000(e):
    return is_int(e.get("amount")) and e["amount"] >= 10000


def amount_at_most_100(e):
    return is_int(e.get("amount")) and e["amount"] <= 100


def new_payee(e):
    return get(e, "counterparty.first_seen") is MISSING


ACCOUNT, CUSTOMER, CARD, DEVICE = "account_id", "customer.id", "card_id", "device_id"
PAYEE = "counterparty.account_id"
OUT = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")
CARDS, CASH, TR, LOGINS = ("CARD_TXN",), ("MFS_CASHOUT",), ("TRANSFER",), ("LOGIN",)

FEATURES = {
    "f.agents_90m": Feature(CASH, ACCOUNT, "distinct", 90, "agent_id", True),
    "f.bills_20m": Feature(("BILL_PAY",), ACCOUNT, "count", 20),
    "f.card_30m": Feature(CARDS, CARD, "count", 30),
    "f.card_cnt_5m": Feature(CARDS, CARD, "count", 5),
    "f.card_count_10m": Feature(CARDS, CARD, "count", 10),
    "f.card_max_120m": Feature(CARDS, CARD, "max", 120, "amount", True),
    "f.card_max_30m": Feature(CARDS, CARD, "max", 30, "amount"),
    "f.card_txn_15m": Feature(CARDS, CARD, "count", 15),
    "f.cash_count_60m": Feature(CASH, CUSTOMER, "count", 60),
    "f.cash_max_45m": Feature(CASH, ACCOUNT, "max", 45, "amount"),
    "f.cashouts_10m": Feature(CASH, ACCOUNT, "count", 10),
    "f.cp_senders_30m": Feature(TR, PAYEE, "distinct", 30, "account_id", True),
    "f.cust_amt_60m": Feature(("TRANSFER", "LOGIN"), CUSTOMER, "sum", 60, "amount"),
    "f.dev_big_60m": Feature(("TRANSFER", "MFS_CASHOUT"), DEVICE, "count", 60,
                             where=amount_at_least_10000),
    "f.dev_fail_30m": Feature(LOGINS, DEVICE, "count", 30, where=failed),
    "f.dev_people_60m": Feature(("LOGIN", "TRANSFER"), DEVICE, "distinct", 60, "customer.id"),
    "f.devices_60m": Feature(LOGINS, CUSTOMER, "distinct", 60, "device_id"),
    "f.failed_25m": Feature(LOGINS, CUSTOMER, "count", 25, where=failed),
    "f.last_memo": Feature(TR, ACCOUNT, "last", field="memo"),
    "f.last_out_memo": Feature(("TRANSFER", "MFS_CASHOUT"), ACCOUNT, "last", field="memo"),
    "f.last_reset_method": Feature(("PASSWORD_RESET",), CUSTOMER, "last", field="method"),
    "f.mins_since_device_change": Feature(("DEVICE_CHANGE",), CUSTOMER, "since"),
    "f.mins_since_fail": Feature(LOGINS, CUSTOMER, "since", where=failed),
    "f.mins_since_login": Feature(LOGINS, CUSTOMER, "since", where=succeeded),
    "f.mins_since_out": Feature(OUT, ACCOUNT, "since"),
    "f.mins_since_reset": Feature(("PASSWORD_RESET",), CUSTOMER, "since"),
    "f.mins_since_sim_swap": Feature(("SIM_SWAP",), CUSTOMER, "since"),
    "f.new_device": Feature(("DEVICE_CHANGE",), CUSTOMER, "last", field="new_device_id"),
    "f.out_cnt_60m": Feature(OUT, ACCOUNT, "count", 60),
    "f.out_new_sum_90m": Feature(TR, ACCOUNT, "sum", 90, "amount", where=new_payee),
    "f.out_sum_30m_inc": Feature(OUT, ACCOUNT, "sum", 30, "amount", True),
    "f.payers_60m": Feature(TR, PAYEE, "distinct", 60, "account_id"),
    "f.senders_15m": Feature(TR, PAYEE, "distinct", 15, "account_id", True),
    "f.senders_to_cp_60m": Feature(TR, PAYEE, "distinct", 60, "account_id", True),
    "f.small_card_10m": Feature(CARDS, CARD, "count", 10, where=amount_at_most_100),
    "f.tr_max_60m": Feature(TR, ACCOUNT, "max", 60, "amount"),
}
for n in (20, 30, 45, 60):
    FEATURES[f"f.failed_logins_{n}m"] = Feature(LOGINS, CUSTOMER, "count", n, where=failed)
for n in (10, 15, 20, 25, 30):
    FEATURES[f"f.out_count_{n}m"] = Feature(OUT, ACCOUNT, "count", n)
for n in (15, 30, 60, 90):
    FEATURES[f"f.out_sum_{n}m"] = Feature(OUT, ACCOUNT, "sum", n, "amount")

BUILTINS = (
    "account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new", "counterparty.first_seen_days",
    "counterparty.confirmed_fraud", "counterparty.mins_since_beneficiary_add",
)


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def minutes_between(earlier: str, later: str) -> int:
    return int((parse_ts(later) - parse_ts(earlier)).total_seconds() // 60)


def compute_feature(spec: Feature, event: dict, history: list):
    key = get(event, spec.key)
    if key is MISSING:
        return MISSING
    now = parse_ts(event["ts"])

    def qualifies(e):
        if e["type"] not in spec.types or get(e, spec.key) != key:
            return False
        if spec.where and not spec.where(e):
            return False
        if spec.window is not None:
            age = (now - parse_ts(e["ts"])).total_seconds()
            if age < 0 or age > spec.window * 60:
                return False
        return True

    matched = [e for e in history if qualifies(e)]
    if spec.include and qualifies(event):
        matched.append(event)

    if spec.agg == "count":
        return len(matched)
    if spec.agg == "distinct":
        values = (get(e, spec.field) for e in matched)
        return len({(type(v).__name__, str(v)) for v in values if v is not MISSING})
    if spec.agg in ("sum", "max"):
        numbers = [v for v in (get(e, spec.field) for e in matched) if is_int(v)]
        if spec.agg == "sum":
            return sum(numbers)
        return max(numbers) if numbers else MISSING
    if not matched:
        return MISSING
    if spec.agg == "last":
        return get(matched[-1], spec.field)
    return minutes_between(matched[-1]["ts"], event["ts"])


def compute_fact(name: str, event: dict, history: list, balance, fraud_payees: set):
    """Value of any keyword for the current event; None means missing."""
    if name.startswith("event."):
        return get(event, name[len("event."):])
    if name in FEATURES:
        return compute_feature(FEATURES[name], event, history)

    kind = event["type"]
    if name == "account.balance":
        return balance if kind in MONEY_OUT else MISSING
    if name == "txn.hour":
        return parse_ts(event["ts"]).hour if kind in MONEY_OUT else MISSING
    if name == "txn.geo_is_home":
        geo, home = get(event, "geo"), get(event, "customer.home_geo")
        if kind not in MONEY_OUT or geo is MISSING or kind in ("CARD_TXN", "BILL_PAY"):
            return MISSING
        return geo == home
    if name == "txn.amount_pct_of_monthly_avg":
        if kind not in MONEY_OUT:
            return MISSING
        return event["amount"] * 100 // max(1, event["customer"]["avg_monthly_out"])

    if kind != "TRANSFER":
        return MISSING
    cp = event["counterparty"]
    if name == "counterparty.is_new":
        return cp["first_seen"] is None
    if name == "counterparty.first_seen_days":
        if cp["first_seen"] is None:
            return MISSING
        return (parse_ts(event["ts"]).date() - date.fromisoformat(cp["first_seen"])).days
    if name == "counterparty.confirmed_fraud":
        return cp["account_id"] in fraud_payees
    if name == "counterparty.mins_since_beneficiary_add":
        for e in reversed(history):
            if (e["type"] == "BENEFICIARY_ADD"
                    and e["customer"]["id"] == event["customer"]["id"]
                    and e["beneficiary"]["account_id"] == cp["account_id"]):
                return minutes_between(e["ts"], event["ts"])
    return MISSING

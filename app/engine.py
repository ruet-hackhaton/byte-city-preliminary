"""Bank state of one night and the decision pipeline."""
from . import rules
from .features import compute_fact, parse_ts
from .validate import MONEY, MONEY_IN


def ack() -> dict:
    return {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


class Night:
    def __init__(self, config: dict):
        self.hold_capacity = config["hold_capacity_per_hour"]
        self.balances = {a["account_id"]: a["balance"] for a in config["accounts"]}
        self.frozen: set = set()
        self.holds: dict = {}        # seq -> open reservation
        self.holds_used: dict = {}   # (date, hour) -> count
        self.history: list = []      # processed events in seq order
        self.by_seq: dict = {}
        self.fraud_payees: set = set()
        default = config["rules"]["default"]
        self.ruleset = {"default": default, "rules": []}

    def process(self, event: dict) -> dict:
        kind = event["type"]
        if kind in MONEY:
            response = self.money(event)
        else:
            if kind == "ANALYST_VERDICT":
                self.verdict(event)
            response = ack()
        self.remember(event)
        return response

    def remember(self, event: dict):
        self.history.append(event)
        self.by_seq[event["seq"]] = event

    def verdict(self, event: dict):
        ref, verdict = event["ref_seq"], event["verdict"]
        target = self.by_seq.get(ref)
        if target and target["type"] == "TRANSFER" and verdict == "FRAUD":
            self.fraud_payees.add(target["counterparty"]["account_id"])
        hold = self.holds.pop(ref, None)
        if not hold:
            return
        if verdict == "FRAUD":
            self.balances[hold["account"]] += hold["amount"]
        elif hold["receiver"]:
            self.balances[hold["receiver"]] += hold["amount"]

    def money(self, event: dict) -> dict:
        account, amount = event["account_id"], event["amount"]

        if event["type"] in MONEY_IN:
            self.balances[account] += amount
            return self.reply(account, "APPROVE", ["NONE"], [], [], None,
                              "Incoming money is credited without rule checks.")
        if account in self.frozen:
            return self.reply(account, "DECLINE", ["ACCOUNT_FROZEN"], [], [], None,
                              "The account is frozen.")
        balance = self.balances[account]
        if balance < amount:
            return self.reply(account, "DECLINE", ["INSUFFICIENT_FUNDS"], [], [], None,
                              f"Available balance {balance} is lower than {amount}.")

        cache: dict = {}

        def lookup(name):
            if name not in cache:
                cache[name] = compute_fact(name, event, self.history, balance,
                                           self.fraud_payees)
            return cache[name]

        decision, reasons, matched, freeze, facts = rules.run(self.ruleset, lookup)

        if decision == "HOLD":
            when = parse_ts(event["ts"])
            hour = (when.date(), when.hour)
            if self.holds_used.get(hour, 0) >= self.hold_capacity:
                decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
            else:
                self.holds_used[hour] = self.holds_used.get(hour, 0) + 1

        actions = []
        if decision == "DECLINE" and freeze:
            actions = [{"type": "FREEZE", "account_id": account}]
            self.frozen.add(account)

        receiver = None
        if event["type"] == "TRANSFER" and event["rail"] == "INTERNAL":
            receiver = event["counterparty"]["account_id"]

        if decision == "APPROVE":
            self.balances[account] -= amount
            if receiver:
                self.balances[receiver] += amount
        elif decision == "HOLD":
            self.balances[account] -= amount
            self.holds[event["seq"]] = {"account": account, "amount": amount,
                                        "receiver": receiver}

        by = ", ".join(matched) if matched else "the default"
        shown = ", ".join(f"{k}={v}" for k, v in facts.items()) or "none"
        explanation = f"{decision} by {by} ({', '.join(reasons)}); facts: {shown}."
        return self.reply(account, decision, reasons, matched, actions, facts, explanation)

    def reply(self, account, decision, reasons, matched, actions, facts, explanation):
        body = {"decision": decision, "reason_codes": reasons, "matched_rules": matched,
                "actions": actions, "balance_after": self.balances[account]}
        if facts is not None:
            body["facts"] = facts
        body["explanation"] = explanation
        return body

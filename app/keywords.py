"""The keyword table, condensed for the rule translator."""

KEYWORDS = """\
EVENT TYPES (values of event.type): LOGIN, DEVICE_CHANGE, SIM_SWAP, PASSWORD_RESET,
BENEFICIARY_ADD, TRANSFER, MFS_CASHOUT, CARD_TXN (card payment), BILL_PAY, SALARY_CREDIT,
REMITTANCE_IN (incoming remittance), ANALYST_VERDICT.

EVENT FIELDS (current event): event.type, event.amount, event.account_id, event.customer.id,
event.customer.segment (STUDENT|SALARIED|BUSINESS|ELDERLY|EXPAT_FAMILY|GENERAL),
event.customer.age_band (18-25|26-35|36-45|46-59|60+), event.customer.account_age_days,
event.customer.last_active_days, event.customer.avg_monthly_out, event.customer.home_geo,
event.geo, event.device_id, event.rail (NPSB|BEFTN|RTGS|INTERNAL), event.memo,
event.counterparty.account_id, event.counterparty.bank, event.counterparty.name,
event.counterparty.first_seen, event.agent_id, event.card_id, event.merchant.id,
event.merchant.category, event.merchant.country, event.entry_mode (ONLINE|POS),
event.biller_category, event.source, event.source_country, event.success,
event.old_device_id, event.new_device_id, event.method, event.beneficiary.account_id,
event.beneficiary.bank, event.beneficiary.name, event.ref_seq, event.verdict

BUILT-IN FACTS
account.balance: money the account can still spend just before this event
txn.hour: hour of day in Dhaka, 0-23
txn.geo_is_home: whether this event's place is the customer's home place (boolean)
txn.amount_pct_of_monthly_avg: amount as a percent of average monthly outgoing
counterparty.is_new: transfer to a payee never paid before (boolean)
counterparty.first_seen_days: days since the customer first paid this payee
counterparty.confirmed_fraud: analysts confirmed this payee as a fraudster (boolean)
counterparty.mins_since_beneficiary_add: minutes since the customer saved this payee

FEATURES. "out" = transfers, MFS cash-outs, card payments, bill payments.
"+cur" means the current event is counted too; otherwise only earlier events.
f.agents_90m: different agents among MFS cash-outs of this account, 90 min, +cur
f.bills_20m: count of bill payments of this account, 20 min
f.card_30m: count of card payments of this card, 30 min
f.card_cnt_5m: count of card payments of this card, 5 min
f.card_count_10m: count of card payments of this card, 10 min
f.card_txn_15m: count of card payments of this card, 15 min
f.card_max_120m: largest card payment amount of this card, 120 min, +cur
f.card_max_30m: largest card payment amount of this card, 30 min
f.cash_count_60m: count of MFS cash-outs of this CUSTOMER, 60 min
f.cash_max_45m: largest MFS cash-out amount of this account, 45 min
f.cashouts_10m: count of MFS cash-outs of this account, 10 min
f.cp_senders_30m: different sending accounts of transfers to this payee, 30 min, +cur
f.senders_15m: different sending accounts of transfers to this payee, 15 min, +cur
f.senders_to_cp_60m: different sending accounts of transfers to this payee, 60 min, +cur
f.payers_60m: different sending accounts of transfers to this payee, 60 min, current NOT counted
f.cust_amt_60m: sum of amounts of transfers or logins of this customer, 60 min
f.dev_big_60m: count of transfers/cash-outs of at least 10000 on this device, 60 min
f.dev_fail_30m: failed logins on this DEVICE, 30 min
f.dev_people_60m: different customers among logins/transfers on this device, 60 min
f.devices_60m: different devices among logins of this customer, 60 min
f.failed_25m: failed logins of this CUSTOMER in 25 min (note: no "logins" in this name)
f.failed_logins_20m: failed logins of this customer in 20 min
f.failed_logins_30m: failed logins of this customer in 30 min
f.failed_logins_45m: failed logins of this customer in 45 min
f.failed_logins_60m: failed logins of this customer in 60 min
f.last_memo: memo of the latest earlier TRANSFER of this account
f.last_out_memo: memo of the latest earlier transfer OR MFS cash-out of this account
f.last_reset_method: method of the customer's latest password reset
f.new_device: new device id of the customer's latest device change
f.mins_since_sim_swap: minutes since the customer's latest SIM swap ("SIM was swapped N minutes ago")
f.mins_since_device_change: minutes since the customer's latest device change
f.mins_since_reset: minutes since the customer's latest password reset
f.mins_since_login: minutes since the customer's latest SUCCESSFUL login
f.mins_since_fail: minutes since the customer's latest FAILED login
f.mins_since_out: minutes since the account's latest out payment
f.out_count_10m: count of out payments of this account in 10 min
f.out_count_15m: count of out payments of this account in 15 min
f.out_count_20m: count of out payments of this account in 20 min
f.out_count_25m: count of out payments of this account in 25 min
f.out_count_30m: count of out payments of this account in 30 min
f.out_cnt_60m: count of out payments of this account in 60 min
f.out_sum_15m: sum of out amounts of this account in 15 min
f.out_sum_30m: sum of out amounts of this account in 30 min
f.out_sum_60m: sum of out amounts of this account in 60 min
f.out_sum_90m: sum of out amounts of this account in 90 min
f.out_sum_30m_inc: same, 30 min, +cur (including this one)
f.out_new_sum_90m: sum of this account's transfers to never-paid-before payees, 90 min
f.small_card_10m: count of card payments of 100 or less on this card, 10 min
f.tr_max_60m: largest transfer amount of this account, 60 min
"""

"""Tests for Meera's bakery order processor, asserting the hand-checked numbers in VERIFICATION.md.

No test calls the Gemini API: the pipeline tests use the offline cache (ai_cache.json)
or the rule-based parser (--no-ai behaviour).
"""
import csv
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import bakery_tool  # noqa: E402
from bakery import (Order, baking_plan, check_cake_steps, cupcake_price, draft_replies,  # noqa: E402
                    make_bill, make_bills, parse_messages, process_messages)
from extractor import extract_all, rule_extract  # noqa: E402

MESSAGES = os.path.join(HERE, "tests", "messages_batch1.txt")  # hand-checked batch 1 (msgs 1-12)
CACHE = os.path.join(HERE, "ai_cache.json")


@pytest.fixture(scope="module")
def config():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def run_pipeline(config, no_ai):
    messages = parse_messages(MESSAGES)
    extracted, sources = [], []
    for day in sorted({m["received"] for m in messages}):
        idx = [i for i, m in enumerate(messages) if m["received"] == day]
        ex, src, _ = extract_all([messages[i] for i in idx], day, "Wednesday",
                                 config["gemini_models"],
                                 CACHE if not no_ai else os.path.join(HERE, "no_such_cache.json"),
                                 offline=True, no_ai=no_ai)
        extracted += [None] * (len(messages) - len(extracted))
        for i, e, s in zip(idx, ex, src):
            extracted[i] = e
            sources.append(s)
    orders, events = process_messages(messages, extracted, config)
    bills, totals = make_bills(orders, config)
    plan = baking_plan(orders, config)
    replies = draft_replies(events, bills, config)
    return orders, events, bills, totals, plan, replies, sources


@pytest.fixture(scope="module", params=["cache", "rules"])
def pipeline(request, config):
    """Full pipeline, once from the offline Gemini cache and once from the rule-based parser."""
    result = run_pipeline(config, no_ai=(request.param == "rules"))
    if request.param == "cache":
        assert set(result[6]) == {"cache"}, "offline cache run should not need Gemini or rules"
    else:
        assert set(result[6]) == {"rules"}
    return result


def bill_of(bills, customer):
    return next((b for b in bills if b["customer"] == customer), None)


def make_order(customer, items, fulfilment="delivery", status="confirmed"):
    o = Order(customer)
    o.items = items
    o.fulfilment = fulfilment
    o.date = "2026-12-19"
    o.status = status
    return o


# ------------------------------------------------------------------ bills ----
def test_rohit_bill(pipeline):
    b = bill_of(pipeline[2], "Rohit")
    assert b["subtotal"] == 525 + 540 == 1065
    assert b["discount"] == 0
    assert b["delivery"] == 80
    assert b["total"] == 1145
    assert b["due"] == 1145


def test_kavya_bill(pipeline):
    b = bill_of(pipeline[2], "Kavya")
    assert b["subtotal"] == 1600 + 720 == 2320
    assert b["discount"] == 232
    assert b["delivery"] == 0
    assert b["total"] == 2088
    assert b["paid"] == 1000
    assert b["due"] == 1088


def test_imran_bill(pipeline):
    b = bill_of(pipeline[2], "Imran")
    assert b["subtotal"] == 1425
    assert b["delivery"] == 0
    assert b["total"] == 1425


def test_divya_bill_not_doubled_by_duplicate(pipeline):
    divya = [b for b in pipeline[2] if b["customer"] == "Divya"]
    assert len(divya) == 1
    b = divya[0]
    assert b["subtotal"] == 1050 + 470 == 1520
    assert b["delivery"] == 0
    assert b["total"] == 1520


def test_anjali_cancelled_no_bill(pipeline):
    orders = pipeline[0]
    assert orders["Anjali"].status == "cancelled"
    assert bill_of(pipeline[2], "Anjali") is None
    assert orders["Anjali"].paid == 0


def test_no_bills_for_unconfirmed(pipeline):
    billed = {b["customer"] for b in pipeline[2]}
    assert billed == {"Rohit", "Kavya", "Imran", "Divya"}


def test_totals(pipeline):
    totals = pipeline[3]
    assert totals["revenue"] == 1145 + 2088 + 1425 + 1520 == 6178
    assert totals["paid"] == 1000
    assert totals["due"] == 5178


# ------------------------------------------------------------ baking plan ----
def test_daily_cake_kg(pipeline):
    plan = pipeline[4]
    assert plan["2026-12-17"]["cake_kg"] == 3.5
    assert plan["2026-12-18"]["cake_kg"] == 0.5
    assert plan["2026-12-19"]["cake_kg"] == 0
    for day in plan.values():
        assert day["cake_kg"] <= 4
        assert day["capacity"] == "OK"


def test_baking_plan_other_items(pipeline):
    plan = pipeline[4]
    assert plan["2026-12-17"]["brownie"] == 12
    assert plan["2026-12-18"]["cupcake"] == 12
    assert plan["2026-12-19"]["cupcake"] == 10
    assert plan["2026-12-19"]["cookie_jar"] == 3


def test_capacity_edge(config):
    exactly_4 = {"A": make_order("A", [{"product": "red_velvet", "quantity": 2.5, "eggless": False}]),
                 "B": make_order("B", [{"product": "chocolate_truffle", "quantity": 1.5, "eggless": False}])}
    plan = baking_plan(exactly_4, config)
    assert plan["2026-12-19"]["cake_kg"] == 4
    assert plan["2026-12-19"]["capacity"] == "OK"

    over = dict(exactly_4, C=make_order("C", [{"product": "red_velvet", "quantity": 0.5, "eggless": True}]))
    plan = baking_plan(over, config)
    assert plan["2026-12-19"]["cake_kg"] == 4.5
    assert plan["2026-12-19"]["capacity"] == "OVER"


# --------------------------------------------------------------- statuses ----
def test_statuses(pipeline):
    orders, events = pipeline[0], pipeline[1]
    assert orders["Anjali"].status == "cancelled"
    assert orders["Kiran"].status == "rejected-same-day"
    assert orders["Farhan"].status == "needs-clarification"
    for name in ("Rohit", "Kavya", "Imran", "Divya"):
        assert orders[name].status == "confirmed"
    dups = [e for e in events if e["kind"] == "duplicate"]
    assert len(dups) == 1
    assert dups[0]["customer"] == "Divya" and dups[0]["duplicate_of"] == 8


def test_order_table_in_report(tmp_path):
    rc = bakery_tool.main(["--offline", "--out", str(tmp_path), "--replied", str(tmp_path / "replied.json")])
    assert rc == 0
    with open(tmp_path / "orders.csv", encoding="utf-8") as f:
        rows = {r["customer"] + "|" + r["ref"]: r["status_code"] for r in csv.DictReader(f)}
    with open(tmp_path / "orders.csv", encoding="utf-8") as f:
        plain = {r["customer"] + "|" + r["ref"]: r["status"] for r in csv.DictReader(f)}
    assert rows["Anjali|msg 1,9"] == "cancelled"
    assert rows["Kiran|msg 10"] == "rejected-same-day"
    assert rows["Farhan|msg 3"] == "needs-clarification"
    assert rows["Divya|msg 11"] == "duplicate ignored"
    assert plain["Anjali|msg 1,9"] == "Cancelled"
    assert plain["Kiran|msg 10"] == "Can't do"
    assert plain["Farhan|msg 3"] == "Need details"
    assert plain["Divya|msg 11"] == "Duplicate"


# ------------------------------------------------------ pricing and rules ----
@pytest.mark.parametrize("count,price", [(6, 270), (10, 470), (12, 540), (1, 50), (7, 320), (0, 0)])
def test_cupcake_pricing(config, count, price):
    assert cupcake_price(count, config["prices"]) == price


def test_delivery_threshold_exactly_1500_is_free(config):
    # 25 brownies x 60 = 1500 exactly.
    o = make_order("Test", [{"product": "brownie", "quantity": 25, "eggless": False}])
    b = make_bill(o, config)
    assert b["after_discount"] == 1500
    assert b["delivery"] == 0
    assert b["total"] == 1500

    just_under = make_order("Test", [{"product": "cookie_jar", "quantity": 3, "eggless": False},
                                     {"product": "cupcake", "quantity": 8, "eggless": False}])
    b = make_bill(just_under, config)
    assert b["after_discount"] == 1050 + 270 + 100 == 1420
    assert b["delivery"] == 80

    pickup = make_order("Test", [{"product": "brownie", "quantity": 2, "eggless": False}], fulfilment="pickup")
    assert make_bill(pickup, config)["delivery"] == 0


@pytest.mark.parametrize("kg,ok", [(0.5, True), (1, True), (1.5, True), (2.0, True),
                                   (0.7, False), (1.25, False), (0.3, False), (0, False)])
def test_cake_half_kg_steps(config, kg, ok):
    assert check_cake_steps([{"product": "red_velvet", "quantity": kg, "eggless": False}],
                            config["cake_step_kg"]) is ok


def test_odd_cake_size_needs_clarification(config):
    messages = [{"id": 1, "uid": "x", "received": "2026-12-16", "time": "09:00",
                 "sender": "Test", "text": "0.7 kg red velvet tomorrow pickup"}]
    ex = [{"customer": "Test", "intent": "new_order",
           "items": [{"product": "red_velvet", "quantity": 0.7, "eggless": False}],
           "date": "2026-12-17", "time": None, "fulfilment": "pickup", "address": None}]
    orders, _ = process_messages(messages, ex, config)
    assert orders["Test"].status == "needs-clarification"


# ---------------------------------------------------------------- replies ----
def test_farhan_draft_asks_for_full_details(pipeline):
    replies = pipeline[5]
    farhan = [r for r in replies if r["customer"] == "Farhan"]
    assert len(farhan) == 1
    text = farhan[0]["reply"].lower()
    assert "don't have a record of your previous order" in text
    for phrase in ("items", "quantity", "eggless", "date", "pickup or delivery", "address",
                   "full details in one message"):
        assert phrase in text, phrase


def test_every_message_needing_reply_has_draft(pipeline):
    ids = [r["id"] for r in pipeline[5]]
    # msg 1 (Anjali) is covered by her cancellation reply (msg 9)
    assert ids == [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]


# ---------------------------------------------------------- rule parser ----
def test_rule_parser_reads_key_messages():
    msg = lambda sender, text: {"sender": sender, "text": text}  # noqa: E731
    ex = rule_extract(msg("Imran", "one and a half kg red velvet, tomorrow, pickup"), "2026-12-16")
    assert ex["items"][0]["quantity"] == 1.5 and ex["date"] == "2026-12-17" and ex["fulfilment"] == "pickup"
    ex = rule_extract(msg("Rohit", "sorry make the cupcakes 12 not 6"), "2026-12-16")
    assert ex["intent"] == "change" and ex["items"][0]["quantity"] == 12
    ex = rule_extract(msg("Kavya", "Paid 1000 advance on GPay"), "2026-12-16")
    assert ex["intent"] == "payment" and ex["payment_amount"] == 1000
    ex = rule_extract(msg("Kiran", "1 kg chocolate cake today 7pm deliver possible?"), "2026-12-16")
    assert ex["items"][0]["product"] == "chocolate_truffle" and ex["date"] == "2026-12-16"
    assert ex["time"] == "19:00"

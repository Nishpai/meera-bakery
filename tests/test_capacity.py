"""Tests for the over-capacity policy and 'paid full amount'. Rule-based parser only, no API calls."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from bakery import baking_plan, draft_replies, make_bills, process_messages  # noqa: E402
from extractor import rule_extract  # noqa: E402

DAY = "2026-12-16"


@pytest.fixture(scope="module")
def config():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def run(config, msgs):
    messages = []
    for i, (at, sender, text) in enumerate(msgs, 1):
        messages.append({"id": i, "uid": f"{DAY} {at} {sender}", "received": DAY, "time": at,
                         "sender": sender, "text": text})
    extracted = [rule_extract(m, DAY) for m in messages]
    orders, events = process_messages(messages, extracted, config)
    bills, totals = make_bills(orders, config)
    plan = baking_plan(orders, config)
    replies = {r["id"]: r["reply"] for r in draft_replies(events, bills, config)}
    return orders, events, bills, totals, plan, replies


def test_overflow_new_order(config):
    orders, events, bills, totals, plan, replies = run(config, [
        ("09:00", "Kavya", "2 kg choco truffle for tomorrow, pickup"),
        ("10:00", "Imran", "2 kg red velvet tomorrow, pickup"),
        ("11:00", "Neha", "1 kg choco truffle tomorrow pls, delivery JP Nagar"),
    ])
    assert orders["Neha"].status == "over-capacity (awaiting customer choice)"
    assert "Neha" not in {b["customer"] for b in bills}
    assert totals["revenue"] == 1600 * 0.9 + 1900
    assert plan["2026-12-17"]["cake_kg"] == 4
    assert plan["2026-12-17"]["capacity"] == "OK"
    assert "Neha" not in plan["2026-12-17"]["orders"]
    assert replies[3] == ("Hi Neha! Thursday is fully booked, so we can't fit your 1 kg chocolate truffle cake "
                          "that day. Would you like it on Friday, 18 Dec instead (same price, delivery to JP Nagar), "
                          "or would you prefer to cancel? Just reply with your choice.")


def test_exactly_4kg_day_is_confirmed(config):
    orders, events, bills, totals, plan, replies = run(config, [
        ("09:00", "Kavya", "2 kg choco truffle for tomorrow, pickup"),
        ("10:00", "Imran", "2 kg red velvet tomorrow, pickup"),
    ])
    assert orders["Imran"].status == "confirmed"
    assert plan["2026-12-17"]["cake_kg"] == 4
    assert plan["2026-12-17"]["capacity"] == "OK"


def test_change_that_overflows_keeps_original(config):
    orders, events, bills, totals, plan, replies = run(config, [
        ("09:00", "Kavya", "2 kg choco truffle for tomorrow, pickup"),
        ("10:00", "Imran", "1.5 kg red velvet, tomorrow, pickup"),
        ("11:00", "Imran", "Can you make it 2.5 kg instead?"),
    ])
    assert orders["Imran"].status == "confirmed"
    assert orders["Imran"].items[0]["quantity"] == 1.5
    assert plan["2026-12-17"]["cake_kg"] == 3.5
    ev = events[2]
    assert ev["kind"] == "change_over_capacity"
    assert "your original order stays" in replies[3]
    assert "1.5 kg red velvet cake" in replies[3]


def test_next_day_suggestion_skips_full_day(config):
    orders, events, bills, totals, plan, replies = run(config, [
        ("09:00", "Kavya", "2 kg choco truffle for tomorrow, pickup"),
        ("09:30", "Imran", "2 kg red velvet tomorrow, pickup"),
        ("10:00", "Rohit", "4 kg red velvet on fri, pickup"),
        ("11:00", "Neha", "1 kg choco truffle tomorrow pls, delivery JP Nagar"),
    ])
    assert orders["Rohit"].status == "confirmed"
    assert orders["Neha"].status == "over-capacity (awaiting customer choice)"
    assert events[3]["capacity"]["next_day"] == "2026-12-19"
    assert "Saturday, 19 Dec" in replies[4]
    assert "Friday" not in replies[4]


def test_smaller_size_offered_when_some_room_left(config):
    orders, events, bills, totals, plan, replies = run(config, [
        ("09:00", "Kavya", "2 kg choco truffle for tomorrow, pickup"),
        ("10:00", "Imran", "1.5 kg red velvet, tomorrow, pickup"),
        ("11:00", "Neha", "1 kg choco truffle tomorrow pls, delivery JP Nagar"),
    ])
    assert events[2]["capacity"]["remaining"] == 0.5
    assert "smaller 0.5 kg chocolate truffle cake" in replies[3]


def test_paid_full_amount(config):
    orders, events, bills, totals, plan, replies = run(config, [
        ("09:00", "Rohit", "need half kg red velvet eggless + 6 cupcakes, deliver to HSR on fri"),
        ("10:00", "Rohit", "sorry make the cupcakes 12 not 6"),
        ("11:00", "Rohit", "Paid full amount"),
    ])
    b = bills[0]
    assert b["total"] == 1145 and b["paid"] == 1145 and b["due"] == 0
    assert "Rs 1,145" in replies[3] and "Nothing is left to pay" in replies[3]

"""Tests for the short-notice warning line in confirmation/update replies. Rule parser only."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from bakery import draft_replies, make_bills, process_messages  # noqa: E402
from extractor import rule_extract  # noqa: E402

DAY = "2026-12-16"
WARN = ("Just a note: we need 24 hours' notice. We've planned this for Thu 17 Dec evening, "
        "so if you need it earlier in the day, please let us know right away.")
SOFT = "Just a note: we need 24 hours' notice for all orders, so please send any changes soon."


@pytest.fixture(scope="module")
def config():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def replies_for(config, msgs):
    messages = [{"id": i, "uid": f"{DAY} {at} {s}", "received": DAY, "time": at, "sender": s, "text": t}
                for i, (at, s, t) in enumerate(msgs, 1)]
    extracted = [rule_extract(m, DAY) for m in messages]
    orders, events = process_messages(messages, extracted, config)
    bills, _ = make_bills(orders, config)
    return orders, {r["id"]: r["reply"] for r in draft_replies(events, bills, config)}


def test_threshold_in_config(config):
    assert config["notice_warning_hours"] == 36


def test_warning_when_short_notice_and_time_assumed(config):
    orders, replies = replies_for(config, [("10:05", "Kavya", "2 kg choco truffle tmrw, delivery to Jayanagar")])
    assert orders["Kavya"].status == "confirmed"
    assert replies[1].endswith(WARN)


def test_no_warning_when_plenty_of_notice(config):
    orders, replies = replies_for(config, [("12:20", "Divya", "3 cookie jars and 10 cupcakes. Deliver Sat to Koramangala")])
    assert "Just a note" not in replies[1]


def test_softer_warning_when_time_given(config):
    orders, replies = replies_for(config, [("09:02", "Meera", "1 kg chocolate truffle for tomorrow evening, pickup")])
    assert orders["Meera"].status == "confirmed"
    assert replies[1].endswith(SOFT)


def test_warning_on_short_notice_change(config):
    orders, replies = replies_for(config, [
        ("11:45", "Imran", "one and a half kg red velvet, tomorrow, pickup"),
        ("17:00", "Imran", "Can you make it 2 kg instead?"),
    ])
    assert orders["Imran"].items[0]["quantity"] == 2
    assert replies[2].endswith(WARN)


def test_same_day_rejection_unchanged(config):
    orders, replies = replies_for(config, [("14:30", "Kiran", "1 kg chocolate cake today 7pm deliver possible?")])
    assert "Just a note" not in replies[1]

"""Tests for targeted clarification replies (missing fields + relative-date confirmation).

Messages are read by the rule-based parser, so no Gemini calls are made.
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from bakery import draft_replies, make_bills, process_messages  # noqa: E402
from extractor import rule_extract  # noqa: E402


@pytest.fixture(scope="module")
def config():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def clarify(config, sender, text, received="2026-12-16", at="10:00"):
    msg = {"id": 1, "uid": "x", "received": received, "time": at, "sender": sender, "text": text}
    ex = rule_extract(msg, received)
    orders, events = process_messages([msg], [ex], config)
    bills, _ = make_bills(orders, config)
    replies = draft_replies(events, bills, config)
    return orders[sender], (replies[0]["reply"] if replies else None)


def test_pickup_delivery_missing_with_relative_date(config):
    order, reply = clarify(config, "Asha", "2 kg truffle for Sat")
    assert order.status == "needs-clarification"
    assert [p["code"] for p in order.problems] == ["no_fulfilment"]
    assert order.reason == "missing/unclear: pickup or delivery not specified"
    assert reply == ("Hi Asha! Got it: 2 kg chocolate truffle cake for Saturday, 19 Dec - can you confirm "
                     "that date? Also, will you pick it up, or should I deliver it (please share the address)?")


def test_explicit_date_pickup_delivery_missing_no_date_confirm(config):
    order, reply = clarify(config, "Bina", "2 kg chocolate truffle on 19 Dec")
    assert [p["code"] for p in order.problems] == ["no_fulfilment"]
    assert "confirm that date" not in reply
    assert reply == ("Hi Bina! Got it: 2 kg chocolate truffle cake for Sat 19 Dec. "
                     "Will you pick it up, or should I deliver it (please share the address)?")


def test_date_missing_only(config):
    order, reply = clarify(config, "Chetan", "1 kg red velvet, pickup please")
    assert [p["code"] for p in order.problems] == ["no_date"]
    assert reply == "Hi Chetan! Got it: 1 kg red velvet cake pickup. Which date would you like it for?"


def test_several_problems_at_once(config):
    order, reply = clarify(config, "Deepa", "1.25 kg red velvet and a mango cake")
    assert sorted(p["code"] for p in order.problems) == ["cake_step", "no_date", "no_fulfilment", "off_menu"]
    for part in ("item not on the menu: mango cake", "no date given", "pickup or delivery not specified",
                 "1.25 kg red velvet cake is not in 0.5 kg steps (nearest: 1 kg or 1.5 kg)"):
        assert part in order.reason
    assert reply == (
        "Hi Deepa! Got it: 1.25 kg red velvet cake. Sorry, mango cake isn't on our menu - our menu has "
        "chocolate truffle and red velvet cakes (eggless available), brownies, cupcakes and cookie jars. "
        "Would any of these work for you? Cakes come in 0.5 kg steps, so would 1 kg or 1.5 kg work instead "
        "of 1.25 kg red velvet cake? Which date would you like it for? Will you pick it up, or should I "
        "deliver it (please share the address)?")


def test_cake_not_in_half_kg_steps(config):
    order, reply = clarify(config, "Esha", "1.25 kg chocolate truffle tomorrow, pickup")
    assert [p["code"] for p in order.problems] == ["cake_step"]
    assert order.problems[0]["sizes"] == [1.0, 1.5]
    assert reply == ("Hi Esha! Got it: 1.25 kg chocolate truffle cake for Thursday, 17 Dec pickup - can you "
                     "confirm that date? Also, cakes come in 0.5 kg steps, so would 1 kg or 1.5 kg work "
                     "instead of 1.25 kg chocolate truffle cake?")


def test_off_menu_item_is_named(config):
    order, reply = clarify(config, "Farah", "1 kg mango cake for Sat, pickup")
    assert [p["code"] for p in order.problems] == ["off_menu"]
    assert "mango cake" in order.reason
    assert "sorry, mango cake isn't on our menu" in reply
    assert "can you confirm that date?" in reply


def test_confirmed_orders_do_not_ask_to_confirm_relative_date(config, tmp_path):
    import bakery_tool
    bakery_tool.main(["--offline", "--out", str(tmp_path), "--replied", str(tmp_path / "replied.json")])
    text = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "confirm that date" not in text

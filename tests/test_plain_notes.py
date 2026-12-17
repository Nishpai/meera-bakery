"""Tests for the plain-language status and note columns."""
import csv
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import bakery_tool  # noqa: E402


def rows_for(tmp_path, messages=None):
    args = ["--offline", "--out", str(tmp_path), "--replied", str(tmp_path / "replied.json")]
    if messages:
        args += ["--messages", messages]
    assert bakery_tool.main(args) == 0
    with open(tmp_path / "orders.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_plain_notes_current_messages(tmp_path):
    rows = rows_for(tmp_path)
    notes = {(r["customer"], r["status"]): r["note"] for r in rows}
    assert notes[("Imran", "Confirmed")] == ("Changed from 1.5 kg to 2 kg. Short notice - check time with customer. "
                                             "No time given; assumed evening. Rs 1,900 to collect.")
    assert notes[("Neha", "Waiting for customer")] == "Thursday is full (4 kg). Asked Neha to choose Friday or cancel."
    assert notes[("Kiran", "Can't do")] == "Wanted it today. We need a day's notice, so we said no."
    assert notes[("Farhan", "Need details")] == ("Said 'same as last time', but we don't have Farhan's old order. "
                                                 "Asked Farhan for details.")
    assert notes[("Divya", "Duplicate")] == "Same message sent twice. Counted once."
    assert notes[("Rohit", "Confirmed")].endswith("Paid in full.")
    assert "Changed from 6 cupcakes to 12 cupcakes." in notes[("Rohit", "Confirmed")]
    assert notes[("Kavya", "Confirmed")].endswith("Rs 1,000 paid in advance. Rs 1,088 to collect.")


def test_no_jargon_in_human_columns(tmp_path):
    rows = rows_for(tmp_path)
    for r in rows:
        for col in ("status", "note"):
            for bad in ("needs-clarification", "rejected-same-day", " h notice", "missing/unclear", "msg "):
                assert bad not in r[col], (col, r[col])
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    table = report.split("## 1. Order table")[1].split("## 2.")[0]
    assert "| Ref |" not in table
    plan = report.split("## 3. Baking plan")[1].split("## 4.")[0]
    assert "4 kg of 4 kg - full" in plan
    assert "0.5 kg of 4 kg - room for 3.5 kg more" in plan
    assert "| OK |" not in plan


def test_batch1_notes(tmp_path):
    rows = rows_for(tmp_path, os.path.join(HERE, "tests", "messages_batch1.txt"))
    imran = next(r for r in rows if r["customer"] == "Imran")
    assert imran["note"] == "Short notice - check time with customer. No time given; assumed evening. Rs 1,425 to collect."

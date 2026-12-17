#!/usr/bin/env python3
"""Meera's bakery order processor.

Usage:
    python bakery_tool.py                     # messages.txt + config.json, uses Gemini (cached)
    python bakery_tool.py --offline           # never call Gemini, use ai_cache.json only
    python bakery_tool.py --messages new.txt  # process a different message file
"""
import argparse
import csv
import json
import os
import sys
from datetime import date

from bakery import (baking_plan, describe_items, draft_replies, make_bills,
                    parse_messages, process_messages, rs)
from extractor import extract_all

HERE = os.path.dirname(os.path.abspath(__file__))


def fmt_fulfilment(order):
    if order is None or not order.fulfilment:
        return "-"
    if order.fulfilment == "delivery" and order.address:
        return f"delivery ({order.address})"
    return order.fulfilment


def fmt_day(iso):
    return f"{iso} ({date.fromisoformat(iso).strftime('%a')})" if iso else "-"


STATUS_WORDS = {
    "confirmed": "Confirmed",
    "cancelled": "Cancelled",
    "rejected-same-day": "Can't do",
    "needs-clarification": "Need details",
    "over-capacity (awaiting customer choice)": "Waiting for customer",
}


def weekday_name(iso):
    return date.fromisoformat(iso).strftime("%A")


def problem_phrases(order):
    """Plain words for each missing/unclear detail."""
    out = []
    for p in order.problems:
        if p["code"] == "no_items":
            out.append("which items they want")
        elif p["code"] == "off_menu":
            out.append(f"{p['name']} is not on our menu")
        elif p["code"] == "no_date":
            out.append("the date")
        elif p["code"] == "no_fulfilment":
            out.append("pickup or delivery")
        elif p["code"] == "cake_step":
            sizes = " or ".join(f"{x:g} kg" for x in p["sizes"])
            out.append(f"{p['kg']:g} kg is not a size we make (nearest {sizes})")
    return out


def join_and(parts):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def join_or_words(parts):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " or " + parts[-1]


def plain_note(o, bill, config):
    """One plain sentence or two explaining an order's status and what to do next."""
    name = o.customer
    if o.status == "cancelled":
        return f"{name} cancelled the order. Nothing to bake or collect."
    if o.status == "needs-clarification":
        if "previous order" in o.reason:
            return f"Said 'same as last time', but we don't have {name}'s old order. Asked {name} for details."
        phrases = problem_phrases(o)
        if phrases:
            return f"Still need {join_and(phrases)}. Asked {name} for it."
        return f"Some details are missing. Asked {name} for them."
    if o.status == "rejected-same-day":
        if o.reason.startswith("same-day"):
            return "Wanted it today. We need a day's notice, so we said no."
        return "Less than a day's notice. We said no and offered a later day."
    if o.status == "over-capacity (awaiting customer choice)":
        cap = o.capacity or {}
        day = weekday_name(o.date)
        text = f"{day} is full ({config['daily_cake_limit_kg']:g} kg)."
        choices = []
        if cap.get("next_day"):
            choices.append(weekday_name(cap["next_day"]))
        if cap.get("smaller") is not None:
            choices.append(f"a smaller {cap['smaller']:g} kg")
        choices.append("cancel")
        return text + f" Asked {name} to choose {join_or_words(choices)}."
    if o.status == "confirmed":
        parts = [c if c.endswith(".") else c + "." for c in o.changes]
        from bakery import short_notice
        if short_notice(o, config):
            parts.append("Short notice - check time with customer." if o.notice_time_assumed
                         else "Short notice - ask for any changes soon.")
        else:
            parts.append("Enough notice.")
        if not o.time:
            parts.append("No time given; assumed evening.")
        if bill:
            if bill["paid"] > 0 and bill["due"] <= 0:
                parts.append("Paid in full.")
            elif bill["paid"] > 0:
                parts.append(f"{rs(bill['paid'])} paid in advance. {rs(bill['due'])} to collect.")
            elif bill["due"] > 0:
                parts.append(f"{rs(bill['due'])} to collect.")
        return " ".join(parts)
    return ""


def build_order_rows(orders, events, bills=None, config=None):
    """Order table rows. Human columns are plain; status_code keeps the internal code."""
    bills = bills or []
    config = config or {"daily_cake_limit_kg": 4}
    rows = []
    for o in orders.values():
        bill = next((b for b in bills if b["customer"] == o.customer), None)
        rows.append({
            "customer": o.customer,
            "items": describe_items(o.items),
            "date": fmt_day(o.date),
            "fulfilment": fmt_fulfilment(o),
            "status": STATUS_WORDS.get(o.status, o.status),
            "note": plain_note(o, bill, config),
            "status_code": o.status,
            "ref": "msg " + ",".join(str(i) for i in o.source_msgs),
        })
    for ev in events:
        if ev["kind"] == "duplicate":
            o = ev["order"]
            rows.append({
                "customer": ev["customer"],
                "items": describe_items(o.items) if o else "-",
                "date": fmt_day(o.date) if o else "-",
                "fulfilment": fmt_fulfilment(o),
                "status": "Duplicate",
                "note": "Same message sent twice. Counted once.",
                "status_code": "duplicate ignored",
                "ref": f"msg {ev['msg']['id']}",
            })
        elif ev["kind"] == "change_over_capacity":
            req = ev["requested"]
            rows.append({
                "customer": ev["customer"],
                "items": describe_items(req.items),
                "date": fmt_day(req.date),
                "fulfilment": fmt_fulfilment(req),
                "status": "Waiting for customer",
                "note": (f"Asked to change the order, but {weekday_name(req.date)} is full. "
                         f"Kept the original order and asked {ev['customer']} to choose."),
                "status_code": "change over-capacity (not applied)",
                "ref": f"msg {ev['msg']['id']}",
            })
        elif ev["kind"] == "question":
            q = ev["ex"].get("question") or ev["msg"]["text"]
            rows.append({
                "customer": ev["customer"],
                "items": "-",
                "date": "-",
                "fulfilment": "-",
                "status": "Question",
                "note": f"Asked: {q} Reply drafted.",
                "status_code": "question (no order)",
                "ref": f"msg {ev['msg']['id']}",
            })
    return rows


def plain_capacity(d, limit):
    kg = d["cake_kg"]
    if kg > limit:
        return f"{kg:g} kg of {limit:g} kg - over by {kg - limit:g} kg"
    if abs(kg - limit) < 1e-9:
        return f"{kg:g} kg of {limit:g} kg - full"
    return f"{kg:g} kg of {limit:g} kg - room for {limit - kg:g} kg more"


def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c).replace("|", "/") for c in r) + " |")
    return "\n".join(out)


def text_table(headers, rows):
    rows = [[str(c) for c in r] for r in rows]
    widths = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)]
    line = "  ".join(h.ljust(w) for h, w in zip(headers, widths))
    out = [line, "-" * len(line)]
    out += ["  ".join(c.ljust(w) for c, w in zip(r, widths)) for r in rows]
    return "\n".join(out)


def render(received_date, order_rows, bills, totals, plan, replies, config,
               extraction_rows=None, replied_count=0):
    md = [f"# Bakery plan - messages received up to {received_date}", ""]
    txt = [f"=== BAKERY PLAN - messages received up to {received_date} ===", ""]
    if extraction_rows:
        h = ["#", "Message id", "Sender", "Intent", "Extractor"]
        md += ["## 0. Message extraction (which extractor read each message)", "", md_table(h, extraction_rows), ""]
        txt += ["0) MESSAGE EXTRACTION", text_table(h, extraction_rows), ""]

    # 1. Order table
    h = ["Customer", "Items", "Date", "Pickup/Delivery", "Status", "Note"]
    rows = [[r["customer"], r["items"], r["date"], r["fulfilment"], r["status"], r["note"]]
            for r in order_rows]
    md += ["## 1. Order table", "", md_table(h, rows), ""]
    txt += ["1) ORDER TABLE", text_table(h, rows), ""]

    # 2. Bills & dues
    md += ["## 2. Bills & dues", ""]
    txt += ["2) BILLS & DUES"]
    for b in bills:
        md.append(f"### {b['customer']}")
        md.append("")
        txt.append(f"-- {b['customer']} --")
        for desc, amount in b["lines"]:
            md.append(f"- {desc}: {rs(amount)}")
            txt.append(f"   {desc}: {rs(amount)}")
        summary = [
            ("Subtotal", b["subtotal"]),
            (f"Discount ({config['repeat_discount_percent']}% repeat customer)" if b["repeat"] else "Discount",
             -b["discount"]),
            (f"Delivery ({b['fulfilment']})", b["delivery"]),
            ("Total", b["total"]),
            ("Paid", b["paid"]),
            ("Due", b["due"]),
        ]
        for label, amount in summary:
            s = ("-" + rs(-amount)) if amount < 0 else rs(amount)
            md.append(f"- **{label}**: {s}")
            txt.append(f"   {label}: {s}")
        md.append("")
        txt.append("")
    summary_line = (f"Total revenue: {rs(totals['revenue'])} | Total paid: {rs(totals['paid'])} | "
                    f"Total due: {rs(totals['due'])}")
    md += [f"**{summary_line}**", ""]
    txt += [summary_line, ""]

    # 3. Baking plan
    h = ["Date", "Cakes", "Cake limit",
         "Brownies", "Cupcakes", "Cookie jars", "Orders"]
    rows = []
    for day, d in plan.items():
        cakes = ", ".join(f"{k} {v:g} kg" for k, v in d["cakes"].items()) or "-"
        rows.append([fmt_day(day), cakes, plain_capacity(d, config["daily_cake_limit_kg"]), d["brownie"],
                     d["cupcake"], d["cookie_jar"], ", ".join(d["orders"])])
    md += ["## 3. Baking plan", "", md_table(h, rows), ""]
    txt += ["3) BAKING PLAN", text_table(h, rows), ""]

    # 4. Replies
    note = f" ({replied_count} already replied, hidden)" if replied_count else ""
    md += [f"## 4. Draft replies{note}", ""]
    txt += [f"4) DRAFT REPLIES{note}"]
    if not replies:
        md += ["No pending replies.", ""]
        txt += ["No pending replies.", ""]
    for r in replies:
        md += [f"**Msg {r['id']} [{r['uid']}] {r['customer']}:** \"{r['message']}\"", "",
               f"> {r['reply']}", ""]
        txt += [f"[Msg {r['id']} | {r['uid']}] {r['message']}", f"   -> {r['reply']}", ""]
    return "\n".join(md), "\n".join(txt)


def write_csvs(out_dir, order_rows, bills, plan, config):
    with open(os.path.join(out_dir, "orders.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["customer", "items", "date", "fulfilment", "status", "note",
                                         "status_code", "ref"])
        w.writeheader()
        w.writerows(order_rows)
    with open(os.path.join(out_dir, "bills.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["customer", "subtotal", "discount", "delivery", "total", "paid", "due"])
        for b in bills:
            w.writerow([b["customer"], b["subtotal"], b["discount"], b["delivery"], b["total"], b["paid"], b["due"]])
    with open(os.path.join(out_dir, "baking_plan.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "cakes", "cake_kg", "capacity", "capacity_note", "brownies", "cupcakes", "cookie_jars"])
        for day, d in plan.items():
            cakes = "; ".join(f"{k} {v:g} kg" for k, v in d["cakes"].items())
            w.writerow([day, cakes, d["cake_kg"], d["capacity"], plain_capacity(d, config["daily_cake_limit_kg"]),
                        d["brownie"], d["cupcake"], d["cookie_jar"]])


def load_replied(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"replied": []}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Turn WhatsApp bakery messages into tomorrow's plan.")
    ap.add_argument("--messages", default=os.path.join(HERE, "messages.txt"))
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--cache", default=os.path.join(HERE, "ai_cache.json"))
    ap.add_argument("--replied", default=os.path.join(HERE, "replied.json"),
                    help="file listing message ids that Meera has already answered")
    ap.add_argument("--out", default=os.path.join(HERE, "reports"))
    ap.add_argument("--offline", action="store_true",
                    help="never call Gemini: cached AI results, rule-based parser for the rest")
    ap.add_argument("--no-ai", action="store_true", help="use only the rule-based parser (ignore cache)")
    ap.add_argument("--refresh", action="store_true", help="ignore the cache and call Gemini again")
    ap.add_argument("--show-extraction", action="store_true", help="print the extracted data for each message")
    ap.add_argument("--show-replied", action="store_true", help="also show drafts for messages already replied to")
    ap.add_argument("--mark-replied", nargs="*", metavar="ID",
                    help="mark messages as replied: give message ids (or numbers), or no ids to mark every "
                         "draft shown in this run as sent")
    args = ap.parse_args(argv)

    with open(args.config, encoding="utf-8") as f:
        config = json.load(f)
    messages = parse_messages(args.messages)
    models = config.get("gemini_models") or [config.get("gemini_model", "gemini-2.5-flash-lite")]

    # Extraction is per received day (relative dates like "tomorrow" depend on it).
    extracted, sources, log = [None] * len(messages), [None] * len(messages), []
    for day in sorted({m["received"] for m in messages}):
        idx = [i for i, m in enumerate(messages) if m["received"] == day]
        weekday = date.fromisoformat(day).strftime("%A")
        ex, src, lg = extract_all([messages[i] for i in idx], day, weekday, models, args.cache,
                                  offline=args.offline, refresh=args.refresh, no_ai=args.no_ai)
        for i, e, s_ in zip(idx, ex, src):
            extracted[i], sources[i] = e, s_
        log += lg
    for line in log:
        print(line)
    counts = {}
    for s_ in sources:
        counts[s_] = counts.get(s_, 0) + 1
    print("Extractors used: " + ", ".join(f"{k}: {v}" for k, v in counts.items()) + "\n")
    if args.show_extraction:
        for m, ex, s_ in zip(messages, extracted, sources):
            print(f"[{m['id']}] {m['sender']} ({s_}): {json.dumps(ex, ensure_ascii=False)}")
        print()

    orders, events = process_messages(messages, extracted, config)
    bills, totals = make_bills(orders, config)
    plan = baking_plan(orders, config)
    all_replies = draft_replies(events, bills, config)
    order_rows = build_order_rows(orders, events, bills, config)

    replied_state = load_replied(args.replied)
    replied_ids = set(replied_state.get("replied", []))
    pending = [r for r in all_replies if args.show_replied or r["uid"] not in replied_ids]
    hidden = len(all_replies) - len(pending)

    extraction_rows = [[m["id"], m["uid"], m["sender"], ex["intent"], s_]
                       for m, ex, s_ in zip(messages, extracted, sources)]
    last_day = max(m["received"] for m in messages)
    md, txt = render(last_day, order_rows, bills, totals, plan, pending, config, extraction_rows, hidden)
    print(txt)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "report.md"), "w", encoding="utf-8") as f:
        f.write(md + "\n")
    write_csvs(args.out, order_rows, bills, plan, config)
    with open(os.path.join(args.out, "extracted.json"), "w", encoding="utf-8") as f:
        json.dump([{"id": m["uid"], "n": m["id"], "time": m["time"], "sender": m["sender"],
                    "text": m["text"], "extractor": s_, "extracted": ex}
                   for m, ex, s_ in zip(messages, extracted, sources)], f, indent=2, ensure_ascii=False)
    with open(os.path.join(args.out, "replies.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["message_id", "customer", "message", "draft_reply"])
        for r in pending:
            w.writerow([r["uid"], r["customer"], r["message"], r["reply"]])
    print(f"Reports written to {args.out}/ (report.md, orders.csv, bills.csv, baking_plan.csv, "
          "replies.csv, extracted.json)")

    if args.mark_replied is not None:
        if args.mark_replied:
            wanted = set(args.mark_replied)
            chosen = [m["uid"] for m in messages if m["uid"] in wanted or str(m["id"]) in wanted]
            unknown = wanted - set(chosen) - {str(m["id"]) for m in messages}
            if unknown:
                print(f"WARNING: unknown message ids not marked: {sorted(unknown)}")
        else:
            chosen = [r["uid"] for r in pending]
        replied_ids.update(chosen)
        with open(args.replied, "w", encoding="utf-8") as f:
            json.dump({"replied": sorted(replied_ids)}, f, indent=2)
        print(f"Marked {len(chosen)} message(s) as replied in {args.replied}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

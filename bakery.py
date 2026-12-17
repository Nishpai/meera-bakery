"""Order processing, pricing, rules, baking plan and reply drafts - all plain Python.

Input: the messages and the structured data extracted by extractor.py.
Nothing in this file calls the AI.
"""
import re
from datetime import date, datetime, time, timedelta

CAKES = {"chocolate_truffle", "red_velvet"}
PRODUCT_NAMES = {
    "chocolate_truffle": "Chocolate truffle cake",
    "red_velvet": "Red velvet cake",
    "brownie": "Brownie",
    "cupcake": "Cupcake",
    "cookie_jar": "Cookie jar",
    "unknown": "Unknown item",
}

# Status values
CONFIRMED = "confirmed"
CANCELLED = "cancelled"
REJECTED = "rejected-same-day"
NEEDS_CLARIFICATION = "needs-clarification"
OVER_CAPACITY = "over-capacity (awaiting customer choice)"
DUPLICATE = "duplicate ignored"


# ---------------------------------------------------------------- input ----
def parse_messages(path):
    """Read messages.txt.

    Lines look like:  "3.  09:40  Farhan: Same as last time pls"
    A header "# received: YYYY-MM-DD" gives the day the following messages arrived.
    New batches can be appended under their own "# received:" header.
    Every message gets a stable id "<received date> <time> <sender>", with "#2", "#3"...
    added if the same sender writes twice in the same minute.
    Blank lines and other # comments are skipped.
    """
    received_date = None
    messages = []
    pattern = re.compile(r"^\s*(?:(\d+)[.)]\s*)?(\d{1,2}:\d{2})\s+([^:]+?):\s*(.*\S)\s*$")
    with open(path, encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                m = re.match(r"#\s*received:\s*(\d{4}-\d{2}-\d{2})", stripped)
                if m:
                    received_date = m.group(1)
                continue
            if received_date is None:
                raise ValueError("messages file needs a header line '# received: YYYY-MM-DD' before the messages")
            m = pattern.match(line)
            if not m:
                raise ValueError(f"Cannot parse message line: {line!r}")
            number, hhmm, sender, text = m.groups()
            messages.append({
                "line_no": int(number) if number else len(messages) + 1,
                "received": received_date,
                "time": hhmm.zfill(5),
                "sender": sender.strip(),
                "text": text.strip(),
            })
    messages.sort(key=lambda m: (m["received"], m["time"]))  # process in time order
    counts = {}
    for n, m in enumerate(messages, 1):
        base = f'{m["received"]} {m["time"]} {m["sender"]}'
        counts[base] = counts.get(base, 0) + 1
        m["uid"] = base if counts[base] == 1 else f"{base} #{counts[base]}"
        m["id"] = n  # display number in time order
    return messages


# ---------------------------------------------------------- order state ----
class Order:
    """One customer's order, built up from one or more messages."""

    def __init__(self, customer):
        self.customer = customer
        self.items = []            # list of dicts {product, quantity, eggless}
        self.date = None           # "YYYY-MM-DD"
        self.time = None           # "HH:MM" or "evening" etc.
        self.fulfilment = None     # pickup / delivery
        self.address = None
        self.status = NEEDS_CLARIFICATION
        self.reason = ""
        self.problems = []         # list of {code, text, ...} for missing/invalid fields
        self.date_relative = False # True if the date was given as "Sat", "tomorrow", ...
        self.paid = 0.0
        self.source_msgs = []
        self.changes = []          # plain descriptions of applied changes
        self.capacity = None       # options offered when the order did not fit the daily limit
        self.paid_full = False     # customer said they paid the full amount
        self.notice_hours_at_confirm = None
        self.notice_time_assumed = False
        self.notice_checked_at = None

    def apply_details(self, ex, text=""):
        if ex.get("date"):
            # remember whether this date came from a relative/weekday word
            self.date_relative = date_given_relatively(text)
        if ex.get("date"):
            self.date = ex["date"]
        if ex.get("time"):
            self.time = ex["time"]
        if ex.get("fulfilment") in ("pickup", "delivery"):
            self.fulfilment = ex["fulfilment"]
        if ex.get("address"):
            self.address = ex["address"]


RELATIVE_DATE_WORDS = re.compile(
    r"\b(today|tonight|tomorrow|tmrw|tmr|tommorow|day after tomorrow|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)\b", re.I)
EXPLICIT_DATE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b|"
    r"\b\d{1,2}(?:st|nd|rd|th)?\s*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\b|"
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s*\d{1,2}(?:st|nd|rd|th)?\b", re.I)


def date_given_relatively(text):
    """True if the message gives its date with a word like 'Sat' or 'tomorrow' and no explicit date."""
    text = text or ""
    if EXPLICIT_DATE.search(text):
        return False
    return bool(RELATIVE_DATE_WORDS.search(text))


def nearest_cake_sizes(kg, step):
    """Nearest valid cake sizes (multiples of step, at least one step) around kg."""
    import math
    lower = math.floor(kg / step + 1e-9) * step
    upper = math.ceil(kg / step - 1e-9) * step
    sizes = sorted({max(lower, step), max(upper, step)})
    return sizes


def join_or(parts):
    parts = [f"{p:g} kg" for p in parts]
    return parts[0] if len(parts) == 1 else " or ".join(parts)


def item_amount(it):
    if it["product"] in CAKES:
        return fmt_kg(it["quantity"])
    names = {"brownie": "brownies", "cupcake": "cupcakes", "cookie_jar": "cookie jars"}
    return f"{it['quantity']:g} {names.get(it['product'], it['product'])}"


def describe_changes(before, after):
    """Plain descriptions of what changed between two item lists."""
    out = []
    old = {it["product"]: it for it in before}
    for it in after:
        prev = old.get(it["product"])
        if prev is None:
            out.append(f"Added {describe_items([it], lower=True)}")
        elif prev["quantity"] != it["quantity"]:
            if it["product"] in CAKES:
                out.append(f"Changed from {fmt_kg(prev['quantity'])} to {fmt_kg(it['quantity'])}")
            else:
                out.append(f"Changed from {item_amount(prev)} to {item_amount(it)}")
        elif prev["eggless"] != it["eggless"]:
            out.append("Changed to eggless")
    return out


def normalise(text):
    return re.sub(r"\s+", " ", text.strip().lower())


def fmt_kg(kg):
    return f"{kg:g} kg"


def describe_items(items, lower=False):
    """Item list for tables; lower=True gives lower-case names for use mid-sentence in replies."""
    parts = []
    for it in items:
        name = PRODUCT_NAMES.get(it["product"], it["product"])
        if it["product"] == "unknown" and it.get("name"):
            name = it["name"]
        if lower:
            name = name.lower()
        if it["product"] in CAKES:
            egg = " (eggless)" if it["eggless"] else ""
            parts.append(f"{fmt_kg(it['quantity'])} {name}{egg}")
        else:
            parts.append(f"{it['quantity']:g} x {name}")
    return ", ".join(parts) if parts else "-"


def check_cake_steps(items, step):
    for it in items:
        if it["product"] in CAKES:
            halves = it["quantity"] / step
            if abs(halves - round(halves)) > 1e-9 or it["quantity"] <= 0:
                return False
    return True


def notice_ok(order, msg_dt, config):
    """24-hour notice rule. Returns (ok, explanation)."""
    if not order.date:
        return False, "no date given"
    target_day = date.fromisoformat(order.date)
    target_time, assumed = resolve_time(order.time, config)
    target = datetime.combine(target_day, target_time)
    hours = (target - msg_dt).total_seconds() / 3600
    note = f"{hours:.1f} h notice" + (f" (time not given, assumed {config['assumed_time_when_missing']})" if assumed else "")
    return hours >= config["notice_hours"], note


def resolve_time(time_str, config):
    """Turn '19:00' / 'evening' / None into a time. Returns (time, was_assumed)."""
    if not time_str:
        h, m = config["assumed_time_when_missing"].split(":")
        return time(int(h), int(m)), True
    t = time_str.strip().lower()
    if t in config["named_times"]:
        h, m = config["named_times"][t].split(":")
        return time(int(h), int(m)), False
    m = re.match(r"^(\d{1,2}):(\d{2})$", t)
    if m:
        return time(int(m.group(1)), int(m.group(2))), False
    h, mnt = config["assumed_time_when_missing"].split(":")
    return time(int(h), int(mnt)), True


def find_problems(order, config):
    """Collect ALL missing or invalid fields of an order (does not stop at the first)."""
    problems = []
    step = config["cake_step_kg"]
    if not order.items:
        problems.append({"code": "no_items", "text": "no items given"})
    for it in order.items:
        if it["product"] == "unknown":
            name = it.get("name") or "an item"
            problems.append({"code": "off_menu", "name": name,
                             "text": f"item not on the menu: {name}"})
    if not order.date:
        problems.append({"code": "no_date", "text": "no date given"})
    if order.fulfilment not in ("pickup", "delivery"):
        problems.append({"code": "no_fulfilment", "text": "pickup or delivery not specified"})
    for it in order.items:
        if it["product"] in CAKES:
            halves = it["quantity"] / step
            if abs(halves - round(halves)) > 1e-9 or it["quantity"] <= 0:
                cake = PRODUCT_NAMES[it["product"]].lower() + (" (eggless)" if it["eggless"] else "")
                sizes = nearest_cake_sizes(it["quantity"], step)
                problems.append({"code": "cake_step", "cake": cake, "kg": it["quantity"], "sizes": sizes,
                                 "text": f"{fmt_kg(it['quantity'])} {cake} is not in {step:g} kg steps "
                                          f"(nearest: {join_or(sizes)})"})
    return problems


def notice_hours(order, msg_dt, config):
    """Hours between the message and the requested date/time (18:00 assumed if no time)."""
    target_time, _ = resolve_time(order.time, config)
    target = datetime.combine(date.fromisoformat(order.date), target_time)
    return (target - msg_dt).total_seconds() / 3600


def short_notice(order, config):
    """True if a confirmed order was confirmed with less than notice_warning_hours."""
    warn = config.get("notice_warning_hours")
    return (order.status == CONFIRMED and warn is not None
            and order.notice_hours_at_confirm is not None
            and order.notice_hours_at_confirm < warn)


def notice_warning_line(order, config):
    if order.notice_time_assumed:
        return (f"Just a note: we need {config['notice_hours']:g} hours' notice. We've planned this for "
                f"{nice_date(order.date)} evening, so if you need it earlier in the day, please let us know right away.")
    return (f"Just a note: we need {config['notice_hours']:g} hours' notice for all orders, "
            "so please send any changes soon.")


def finalize_status(order, msg_dt, received_day, config):
    """Decide the status of a new/changed order using the business rules."""
    order.problems = find_problems(order, config)
    if order.problems:
        order.status = NEEDS_CLARIFICATION
        order.reason = "missing/unclear: " + "; ".join(p["text"] for p in order.problems)
        return
    if date.fromisoformat(order.date) <= received_day:
        order.status, order.reason = REJECTED, "same-day (or past) order; 24 h notice required"
        return
    ok, note = notice_ok(order, msg_dt, config)
    if not ok:
        order.status, order.reason = REJECTED, f"less than 24 h notice ({note})"
        return
    order.status, order.reason = CONFIRMED, note
    order.notice_hours_at_confirm = notice_hours(order, msg_dt, config)
    order.notice_time_assumed = not order.time
    order.notice_checked_at = msg_dt


import copy


def cake_kg(items):
    return sum(it["quantity"] for it in items if it["product"] in CAKES)


def day_cake_kg(orders, day, exclude=None):
    """Cake kg already booked (confirmed orders) on a day."""
    return sum(cake_kg(o.items) for o in orders.values()
               if o.status == CONFIRMED and o.date == day and o is not exclude)


def capacity_fits(orders, order, config, exclude=None, items=None, day=None):
    day = day or order.date
    items = order.items if items is None else items
    return day_cake_kg(orders, day, exclude) + cake_kg(items) <= config["daily_cake_limit_kg"] + 1e-9


def capacity_reason(orders, order, config):
    booked = day_cake_kg(orders, order.date)
    return (f"{order.date}: {booked:g} kg already booked + {cake_kg(order.items):g} kg "
            f"> {config['daily_cake_limit_kg']:g} kg limit")


def cake_size_in_text(text):
    m = re.search(r"(\d+(?:\.\d+)?|half|one|two|three)\s*kgs?\b", text.lower())
    if not m:
        return None
    words = {"half": 0.5, "one": 1.0, "two": 2.0, "three": 3.0}
    return words.get(m.group(1)) or float(m.group(1))


def paid_in_full(text, ex):
    low = text.lower()
    return bool(re.search(r"\b(full|fully|complete|entire|balance|remaining)\b", low)) or \
        bool(ex.get("paid_in_full"))


def capacity_options(orders, order, items, msg, config, exclude=None):
    """Options for an order that does not fit: next day with room, a smaller size, or cancel."""
    limit = config["daily_cake_limit_kg"]
    step = config["cake_step_kg"]
    day = order.date
    booked = day_cake_kg(orders, day, exclude)
    remaining = max(limit - booked, 0)

    # smaller size: only if at least 0.5 kg is left and the order has exactly one cake
    smaller = None
    cakes = [it for it in items if it["product"] in CAKES]
    if remaining >= step and len(cakes) == 1:
        size = int(remaining / step + 1e-9) * step
        if size < cakes[0]["quantity"]:
            smaller = size

    # next day that has room AND still meets the notice rule for this message
    received_day = date.fromisoformat(msg["received"])
    msg_dt = datetime.combine(received_day, time.fromisoformat(msg["time"]))
    next_day = None
    candidate = date.fromisoformat(day)
    for _ in range(14):
        candidate += timedelta(days=1)
        probe = copy.copy(order)
        probe.date = candidate.isoformat()
        probe.time = order.time if candidate.isoformat() == day else None
        if candidate <= received_day:
            continue
        ok, _note = notice_ok(probe, msg_dt, config)
        if ok and capacity_fits(orders, order, config, exclude=exclude, items=items, day=candidate.isoformat()):
            next_day = candidate.isoformat()
            break
    return {"booked": booked, "remaining": remaining, "smaller": smaller, "next_day": next_day,
            "limit": limit}


def process_messages(messages, extracted, config):
    """Walk messages in time order; later messages update earlier orders.

    Returns (orders, events). events has one entry per message, used for the
    order table rows of duplicates and for drafting replies.
    """
    orders = {}          # customer -> Order (latest order of that customer)
    held = {}            # customer -> order waiting for the customer's choice (over capacity)
    events = []
    seen = {}            # (customer, normalised text) -> first message id

    for msg, ex in zip(messages, extracted):
        customer = msg["sender"]
        received_day = date.fromisoformat(msg["received"])
        msg_dt = datetime.combine(received_day, time.fromisoformat(msg["time"]))
        intent = ex["intent"]
        event = {"msg": msg, "ex": ex, "customer": customer, "kind": intent, "order": None}

        # Duplicate check: same customer and same text as an earlier message.
        dup_key = (customer.lower(), normalise(msg["text"]))
        if dup_key in seen:
            event["kind"] = "duplicate"
            event["duplicate_of"] = seen[dup_key]
            event["order"] = held.get(customer) or orders.get(customer)
            events.append(event)
            continue
        seen[dup_key] = msg["id"]

        if intent == "new_order":
            order = Order(customer)
            order.received, order.received_time = msg["received"], msg["time"]
            held.pop(customer, None)   # a new order replaces an earlier waiting one
            order.source_msgs.append(msg["id"])
            order.items = [dict(it) for it in ex.get("items", [])]
            order.apply_details(ex, msg["text"])
            if ex.get("repeat_previous_order") and not order.items:
                order.status = NEEDS_CLARIFICATION
                order.reason = "refers to a previous order, but no earlier order details are recorded"
            else:
                finalize_status(order, msg_dt, received_day, config)
            orders[customer] = order
            event["order"] = order
            if order.status == CONFIRMED and not capacity_fits(orders, order, config, exclude=order):
                order.status = OVER_CAPACITY
                order.reason = capacity_reason(orders, order, config)
                held[customer] = order
                event["capacity"] = capacity_options(orders, order, order.items, msg, config)
                order.capacity = event["capacity"]

        elif intent == "change":
            order = orders.get(customer)
            if order is None or order.status in (CANCELLED, REJECTED):
                event["kind"] = "change_without_order"
            elif order.status == OVER_CAPACITY:
                event["kind"] = "change_without_order"
            else:
                before = copy.deepcopy(order)
                before_items = copy.deepcopy(order.items)
                order.source_msgs.append(msg["id"])
                changes = [dict(c) for c in ex.get("items", [])]
                if not changes:
                    # "Can you make it 2 kg instead?" - a new cake size without naming the cake
                    kg = cake_size_in_text(msg["text"])
                    cakes = [it for it in order.items if it["product"] in CAKES]
                    if kg and len(cakes) == 1:
                        changes = [{"product": cakes[0]["product"], "quantity": kg,
                                    "eggless": cakes[0]["eggless"]}]
                for change in changes:
                    match = [it for it in order.items if it["product"] == change["product"]]
                    if match:
                        match[0]["quantity"] = change["quantity"]
                        if change.get("eggless"):
                            match[0]["eggless"] = True
                    else:
                        order.items.append(dict(change))
                order.apply_details(ex, msg["text"])
                finalize_status(order, msg_dt, received_day, config)
                order.changes += describe_changes(before_items, order.items)
                if order.status == CONFIRMED and not capacity_fits(orders, order, config, exclude=order):
                    requested = copy.deepcopy(order)
                    # keep the original confirmed order unchanged
                    order.items, order.date, order.time = before.items, before.date, before.time
                    order.fulfilment, order.address = before.fulfilment, before.address
                    order.status, order.reason = before.status, before.reason
                    order.problems, order.date_relative = before.problems, before.date_relative
                    order.changes = before.changes
                    event["kind"] = "change_over_capacity"
                    event["requested"] = requested
                    event["capacity"] = capacity_options(orders, requested, requested.items, msg, config,
                                                         exclude=order)
            event["order"] = order

        elif intent == "cancel":
            order = orders.get(customer)
            if customer in held and (order is None or order.status != CONFIRMED):
                order = held.pop(customer)
                orders[customer] = order
            if order is None:
                event["kind"] = "cancel_without_order"
            else:
                order.source_msgs.append(msg["id"])
                order.status, order.reason = CANCELLED, "cancelled by customer"
            event["order"] = order

        elif intent == "payment":
            order = orders.get(customer)
            amount = float(ex.get("payment_amount") or 0)
            full = not amount and paid_in_full(msg["text"], ex)
            event["full"] = full
            if order is not None and order.status == CONFIRMED:
                if full:
                    # "Paid full amount": Python settles whatever is still due
                    amount = max(make_bill(order, config)["total"] - order.paid, 0)
                order.source_msgs.append(msg["id"])
                order.paid += amount
                if full:
                    order.paid_full = True
            else:
                event["kind"] = "payment_without_order"
            event["amount"] = amount
            event["order"] = order

        # A cancellation (or a change that frees kg) can make room for orders that are waiting.
        if held:
            for cust, waiting in list(held.items()):
                if waiting.status == OVER_CAPACITY and capacity_fits(orders, waiting, config, exclude=waiting):
                    ok, note = notice_ok(waiting, datetime.combine(
                        date.fromisoformat(waiting.received), time.fromisoformat(waiting.received_time)), config) \
                        if getattr(waiting, "received", None) else (True, "")
                    if ok:
                        waiting.status, waiting.reason = CONFIRMED, note
                        orders[cust] = waiting
                        del held[cust]
                        for e in events:
                            if e.get("order") is waiting and e["kind"] == "new_order":
                                e.pop("capacity", None)

        events.append(event)

    for customer, order in held.items():
        if orders.get(customer) is not order:
            orders[customer] = order   # show the waiting order in the order table
    return orders, events


# -------------------------------------------------------------- pricing ----
def cupcake_price(count, prices):
    """Boxes of 6 at the box price, remaining cupcakes at the single price."""
    count = int(count)
    boxes, rest = divmod(count, prices["cupcake_box_size"])
    return boxes * prices["cupcake_box_price"] + rest * prices["cupcake_each"]


def line_price(item, prices):
    p, q = item["product"], item["quantity"]
    if p in CAKES:
        per_kg = prices[f"{p}_per_kg"] + (prices["eggless_extra_per_kg"] if item["eggless"] else 0)
        return q * per_kg
    if p == "brownie":
        return q * prices["brownie_each"]
    if p == "cupcake":
        return cupcake_price(q, prices)
    if p == "cookie_jar":
        return q * prices["cookie_jar_each"]
    raise ValueError(f"No price for product {p}")


def line_description(item, prices):
    p, q = item["product"], item["quantity"]
    name = PRODUCT_NAMES[p]
    if p in CAKES:
        per_kg = prices[f"{p}_per_kg"] + (prices["eggless_extra_per_kg"] if item["eggless"] else 0)
        egg = " eggless" if item["eggless"] else ""
        return f"{fmt_kg(q)} {name}{egg} @ Rs {per_kg:g}/kg"
    if p == "cupcake":
        boxes, rest = divmod(int(q), prices["cupcake_box_size"])
        bits = []
        if boxes:
            bits.append(f"{boxes} box of 6 @ Rs {prices['cupcake_box_price']}")
        if rest:
            bits.append(f"{rest} @ Rs {prices['cupcake_each']}")
        return f"{int(q)} x {name} ({' + '.join(bits)})"
    unit = prices["brownie_each"] if p == "brownie" else prices["cookie_jar_each"]
    return f"{int(q)} x {name} @ Rs {unit}"


def is_repeat(customer, config):
    return customer.strip().lower() in {c.lower() for c in config["repeat_customers"]}


def make_bill(order, config):
    prices = config["prices"]
    lines = [(line_description(it, prices), line_price(it, prices)) for it in order.items]
    subtotal = sum(amount for _, amount in lines)
    discount = subtotal * config["repeat_discount_percent"] / 100 if is_repeat(order.customer, config) else 0
    after_discount = subtotal - discount
    if order.fulfilment == "delivery" and after_discount < config["free_delivery_minimum"]:
        delivery = config["delivery_charge"]
    else:
        delivery = 0
    total = after_discount + delivery
    return {
        "customer": order.customer,
        "lines": lines,
        "subtotal": subtotal,
        "repeat": is_repeat(order.customer, config),
        "discount": discount,
        "after_discount": after_discount,
        "delivery": delivery,
        "fulfilment": order.fulfilment,
        "total": total,
        "paid": order.paid,
        "due": total - order.paid,
    }


def billable_orders(orders):
    return [o for o in orders.values() if o.status == CONFIRMED]


def make_bills(orders, config):
    bills = [make_bill(o, config) for o in billable_orders(orders)]
    totals = {
        "revenue": sum(b["total"] for b in bills),
        "paid": sum(b["paid"] for b in bills),
        "due": sum(b["due"] for b in bills),
    }
    return bills, totals


# ---------------------------------------------------------- baking plan ----
def baking_plan(orders, config):
    days = {}
    for o in billable_orders(orders):
        day = days.setdefault(o.date, {"cakes": {}, "cake_kg": 0.0, "brownie": 0,
                                       "cupcake": 0, "cookie_jar": 0, "orders": []})
        day["orders"].append(o.customer)
        for it in o.items:
            if it["product"] in CAKES:
                label = PRODUCT_NAMES[it["product"]] + (" (eggless)" if it["eggless"] else "")
                day["cakes"][label] = day["cakes"].get(label, 0) + it["quantity"]
                day["cake_kg"] += it["quantity"]
            else:
                day[it["product"]] += int(it["quantity"])
    for day in days.values():
        day["capacity"] = "OK" if day["cake_kg"] <= config["daily_cake_limit_kg"] else "OVER"
    return dict(sorted(days.items()))


# -------------------------------------------------------------- replies ----
def rs(amount):
    return f"Rs {amount:,.0f}" if float(amount).is_integer() else f"Rs {amount:,.2f}"


def nice_date(iso):
    return date.fromisoformat(iso).strftime("%a %d %b") if iso else "your chosen date"


def fulfilment_text(order):
    if order.fulfilment == "delivery":
        return f"delivery to {order.address}" if order.address else "delivery"
    return order.fulfilment or "pickup/delivery"


def bill_for(customer, bills):
    return next((b for b in bills if b["customer"] == customer), None)



def understood_items(items):
    """Items we understood, for a clarification reply (off-menu items are left out)."""
    known = [it for it in items if it["product"] != "unknown"]
    return describe_items(known, lower=True) if known else ""


def clarification_reply(name, order):
    """Targeted clarification: restate what was understood, ask only for what is missing."""
    codes = [p["code"] for p in order.problems]
    understood = []
    items_text = understood_items(order.items)
    if not items_text and order.items:
        items_text = "your request"   # only off-menu items were named
    if items_text:
        understood.append(items_text)
    confirm_date = False
    if order.date:
        if order.date_relative:
            understood.append("for " + date.fromisoformat(order.date).strftime("%A, %d %b"))
            confirm_date = True
        else:
            understood.append("for " + nice_date(order.date))
    if order.fulfilment in ("pickup", "delivery"):
        understood.append(fulfilment_text(order))

    questions = []
    if confirm_date:
        questions.append("can you confirm that date?")
    if "no_items" in codes:
        questions.append("could you tell me which items you'd like, and the quantity "
                         "(kg for cakes / count for others, and eggless or not)?")
    for p in order.problems:
        if p["code"] == "off_menu":
            questions.append(f"sorry, {p['name']} isn't on our menu - our menu has chocolate truffle and "
                             "red velvet cakes (eggless available), brownies, cupcakes and cookie jars. "
                             "Would any of these work for you?")
        elif p["code"] == "cake_step":
            questions.append(f"cakes come in {0.5:g} kg steps, so would {join_or(p['sizes'])} work "
                             f"instead of {fmt_kg(p['kg'])} {p['cake']}?")
    if "no_date" in codes:
        questions.append("which date would you like it for?")
    if "no_fulfilment" in codes:
        questions.append("will you pick it up, or should I deliver it (please share the address)?")

    text = f"Hi {name}! "
    if understood:
        got = " ".join(understood[:1] + understood[1:])
        # "2 kg Chocolate truffle cake for Saturday, 19 Dec" -> join items and the rest with spaces
        got = understood[0] + ("" if len(understood) == 1 else " " + " ".join(understood[1:]))
        text += f"Got it: {got}" + (" - " if confirm_date else ". ")
    else:
        text += "Thanks for your message. "
    if questions:
        sentences = []
        for i, q in enumerate(questions):
            if i == 0 and confirm_date:
                sentences.append(q)                       # follows "... - "
            elif i == 1 and confirm_date:
                sentences.append("Also, " + q)             # follows the date confirmation
            else:
                sentences.append(q[0].upper() + q[1:])    # starts a new sentence
        text += " ".join(sentences)
    return text.strip()



def long_date(iso):
    return date.fromisoformat(iso).strftime("%A, %d %b")


def day_name(iso):
    return date.fromisoformat(iso).strftime("%A")


def capacity_reply(name, order, items, cap, is_change=False):
    """Offer the customer a choice when an order/change does not fit the daily cake limit."""
    requested_day = day_name(order.date)
    what = describe_items([it for it in items if it["product"] in CAKES], lower=True)
    if is_change:
        text = (f"Hi {name}, sorry! {requested_day} doesn't have room for that change to {what}, "
                f"so your original order stays as it is ({describe_items(order.original_items, lower=True)}).")
    else:
        text = (f"Hi {name}! {requested_day} is fully booked, so we can't fit your {what} that day.")
    options = []
    if cap["next_day"]:
        options.append(f"Would you like it on {long_date(cap['next_day'])} instead "
                       f"(same price, {fulfilment_text(order)})")
    if cap["smaller"] is not None:
        cake = [it for it in items if it["product"] in CAKES][0]
        small = PRODUCT_NAMES[cake["product"]].lower() + (" (eggless)" if cake["eggless"] else "")
        options.append(("or " if options else "Would you like ") + f"a smaller {fmt_kg(cap['smaller'])} {small} "
                       f"on {requested_day}")
    if options:
        text += " " + ", ".join(options) + ", or would you prefer to cancel?"
    else:
        text += " Would you prefer to cancel?"
    return text + " Just reply with your choice."


def draft_replies(events, bills, config):
    """One draft reply per message that needs an answer, built from Python-computed facts."""
    replies = []
    for ev in events:
        msg, ex, order = ev["msg"], ev["ex"], ev["order"]
        name, kind = ev["customer"], ev["kind"]
        text = None

        if kind == "duplicate":
            items = describe_items(order.items, lower=True) if order else "your order"
            text = (f"Hi {name}! We got your message twice, so we've kept it as one order: {items}, "
                    f"{nice_date(order.date) if order else ''}, {fulfilment_text(order) if order else ''}. "
                    "No need to resend. See you soon!")

        elif kind == "new_order" and order.status == CONFIRMED:
            b = bill_for(name, bills)
            disc = f" (incl. your {config['repeat_discount_percent']}% repeat-customer discount)" if b["discount"] else ""
            dl = "free delivery" if order.fulfilment == "delivery" and b["delivery"] == 0 else (
                f"{rs(b['delivery'])} delivery" if b["delivery"] else "pickup")
            text = (f"Hi {name}! Your order is confirmed: {describe_items(order.items, lower=True)} for "
                    f"{nice_date(order.date)}, {fulfilment_text(order)}. Total {rs(b['total'])}{disc}, {dl}. Thank you!")
            if short_notice(order, config):
                text += " " + notice_warning_line(order, config)

        elif kind == "new_order" and order.status == OVER_CAPACITY:
            text = capacity_reply(name, order, order.items, ev["capacity"])

        elif kind == "new_order" and order.status == NEEDS_CLARIFICATION:
            if ex.get("repeat_previous_order"):
                text = (f"Hi {name}! So sorry, I don't have a record of your previous order details. "
                        "Could you please send the exact items, quantity (kg for cakes / count for others), "
                        "whether you want eggless, the date you need it, and pickup or delivery "
                        "(with the address if delivery)? For future orders, it would help a lot if you could "
                        "always include the full details in one message. Thank you!")
            elif order.problems:
                text = clarification_reply(name, order)
            else:
                text = (f"Hi {name}! Thanks for your message. To confirm your order, could you please send the "
                        "exact items, quantity (kg for cakes / count for others), eggless or not, the date, "
                        "and pickup or delivery (with address)? Please include the full details in one message.")

        elif kind == "new_order" and order.status == REJECTED:
            earliest = nice_date((date.fromisoformat(msg["received"]) + timedelta(days=1)).isoformat()) \
                if msg.get("received") else "tomorrow"
            text = (f"Hi {name}, sorry! We need at least 24 hours' notice, so we can't take same-day orders. "
                    f"We'd be happy to make {describe_items(order.items, lower=True)} for {earliest} or any later day - "
                    "just let us know the date and pickup or delivery.")

        elif kind == "change_over_capacity":
            requested = ev["requested"]
            requested.original_items = order.items
            text = capacity_reply(name, requested, requested.items, ev["capacity"], is_change=True)

        elif kind == "change" and order is not None:
            b = bill_for(name, bills)
            if order.status == CONFIRMED and b:
                text = (f"Hi {name}, no problem! Your order is updated: {describe_items(order.items, lower=True)} for "
                        f"{nice_date(order.date)}, {fulfilment_text(order)}. New total {rs(b['total'])}. Thanks!")
                if short_notice(order, config):
                    text += " " + notice_warning_line(order, config)
            else:
                text = f"Hi {name}, thanks - we've noted the change, but we need to check a few details with you."
        elif kind == "change_without_order":
            text = (f"Hi {name}, thanks for your message. We couldn't find an active order to change - "
                    "could you please send the full order details in one message?")

        elif kind == "cancel" and order is not None:
            text = (f"Hi {name}, your order has been cancelled as requested. No payment is due. "
                    "We hope to bake for you again soon!")
        elif kind == "cancel_without_order":
            text = f"Hi {name}, we couldn't find an active order to cancel. Could you confirm which order you mean?"

        elif kind == "payment" and order is not None:
            b = bill_for(name, bills)
            if ev.get("full"):
                text = (f"Hi {name}, thank you! We've received your payment of {rs(ev['amount'])} "
                        f"for your bill of {rs(b['total'])}. Nothing is left to pay. See you on "
                        f"{nice_date(order.date)}!")
            else:
                text = (f"Hi {name}, thank you! We've received your advance of {rs(ev['amount'])}. "
                    f"Your bill is {rs(b['total'])}, so {rs(b['due'])} is due on "
                    f"{'delivery' if order.fulfilment == 'delivery' else 'pickup'} ({nice_date(order.date)}).")
        elif kind == "payment_without_order":
            text = (f"Hi {name}, thank you for the payment of {rs(ev.get('amount', 0))}, but we couldn't find "
                    "a confirmed order for you. Could you please share your order details?")

        elif kind == "question":
            q = (ex.get("question") or msg["text"]).lower()
            if "gluten" in q:
                text = (f"Hi {name}! Thanks for asking. Gluten-free items aren't on our menu at the moment. "
                        "Our menu has chocolate truffle and red velvet cakes (eggless available), brownies, "
                        "cupcakes and cookie jars. Happy to help if any of these work for you!")
            else:
                text = (f"Hi {name}! Thanks for your question. Let me check and get back to you shortly.")

        if text:
            replies.append({"id": msg["id"], "uid": msg["uid"], "received": msg["received"],
                            "time": msg["time"], "customer": name,
                            "message": msg["text"], "reply": text})
    return replies

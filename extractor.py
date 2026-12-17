"""Message extraction: Gemini (batched, cached, with model fallback) and a rule-based fallback.

The AI is only used to READ messages and turn them into structured data
(intent, items, date, pickup/delivery, ...). All prices and business rules
are computed later in plain Python (see bakery.py).

Order of attempts for the messages that are not cached yet:
  1. Send ALL uncached messages to Gemini in ONE request -> JSON list keyed by message id.
  2. On failure retry with backoff 5 s, 15 s, 30 s.
  3. If still failing (e.g. 429 quota), try the next model in config["gemini_models"].
  4. If every model fails, use the rule-based parser so the script always runs.
Each result records which extractor produced it ("gemini:<model>", "cache" or "rules").
"""
import hashlib
import json
import os
import re
import time
from datetime import date, timedelta

import requests

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
PROMPT_VERSION = "v2"
BACKOFF_SECONDS = [5, 15, 30]

INTENTS = ["new_order", "change", "cancel", "payment", "question", "other"]
PRODUCTS = ["chocolate_truffle", "red_velvet", "brownie", "cupcake", "cookie_jar", "unknown"]

ITEM_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "product": {"type": "STRING", "enum": PRODUCTS},
        "quantity": {"type": "NUMBER", "description": "kg for cakes (0.5 = half kg), count for others"},
        "eggless": {"type": "BOOLEAN"},
    },
    "required": ["product", "quantity", "eggless"],
}

EXTRACTION_PROPS = {
    "customer": {"type": "STRING", "nullable": True},
    "intent": {"type": "STRING", "enum": INTENTS},
    "items": {"type": "ARRAY", "items": ITEM_SCHEMA},
    "date": {"type": "STRING", "nullable": True,
             "description": "Requested pickup/delivery date as YYYY-MM-DD, resolved from the received date"},
    "time": {"type": "STRING", "nullable": True,
             "description": "Requested time as HH:MM (24h) or 'morning'/'afternoon'/'evening'/'night'"},
    "fulfilment": {"type": "STRING", "enum": ["pickup", "delivery", "unknown"]},
    "address": {"type": "STRING", "nullable": True},
    "payment_amount": {"type": "NUMBER", "nullable": True},
    "repeat_previous_order": {"type": "BOOLEAN",
                              "description": "true if the customer asks to repeat an earlier order"},
    "question": {"type": "STRING", "nullable": True},
    "notes": {"type": "STRING", "nullable": True},
}
EXTRACTION_REQUIRED = list(EXTRACTION_PROPS)

# Single-message schema (kept so older single-message cache entries stay valid in shape).
RESPONSE_SCHEMA = {"type": "OBJECT", "properties": EXTRACTION_PROPS, "required": EXTRACTION_REQUIRED}

BATCH_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {"id": {"type": "STRING"}, **EXTRACTION_PROPS},
        "required": ["id"] + EXTRACTION_REQUIRED,
    },
}

PROMPT = """You read WhatsApp messages sent to a home bakery and extract structured order data.
Return ONLY a JSON list with exactly one object per message, each carrying the message's "id".
Do not calculate prices.

Rules for extraction:
- customer: the sender name given with the message.
- intent: one of
  new_order (wants to order something, including "same as last time"),
  change (modifies an earlier order, e.g. "make the cupcakes 12 not 6"),
  cancel (cancels an order),
  payment (says they paid / sent an advance),
  question (asks something without ordering),
  other.
- items: products mentioned.
  Products: chocolate_truffle (also "chocolate cake", "choco truffle"), red_velvet,
  brownie, cupcake, cookie_jar. Use "unknown" for anything else.
  quantity: for cakes in kg ("half kg" = 0.5, "one and a half kg" = 1.5, "1 kg" = 1);
  for brownies, cupcakes, cookie jars the count ("box of 6 cupcakes" = 6 cupcakes).
  eggless: true only if the message says eggless for that item.
  For a CHANGE message, list only the items being changed, with their NEW quantity.
  For cancel, payment and question messages, items is usually empty.
- date: the requested date as YYYY-MM-DD. The messages were received on {received_date}
  ({weekday}). Resolve "today", "tomorrow", "tmrw", weekday names ("fri", "Sat") etc.
  relative to the received date (a weekday name means the next such day). null if no date is given.
- time: requested time as HH:MM 24-hour ("7pm" = "19:00"), or the word morning/afternoon/evening/night
  if only that is said. null if none.
- fulfilment: pickup, delivery, or unknown if not said.
- address: delivery area/address if given, else null.
- payment_amount: amount paid if this is a payment message, else null.
- repeat_previous_order: true if the customer refers to a previous order ("same as last time").
- question: the question text if intent is question, else null.
- notes: anything else useful, else null.

Messages (JSON list):
{messages_json}
"""


class ExtractionError(Exception):
    pass


# ------------------------------------------------------------- cache ----
def content_key(msg, received_date):
    """Cache key by message content (not model), so any model's result can be reused."""
    raw = f"{PROMPT_VERSION}|{received_date}|{msg['time']}|{msg['sender']}|{msg['text']}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def load_cache(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_cache(path, cache):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2, ensure_ascii=False, sort_keys=True)


def find_cached(cache, msg, received_date):
    key = content_key(msg, received_date)
    if key in cache:
        return cache[key]
    # Older cache entries (v1) were keyed including the model name; match them by content.
    for entry in cache.values():
        if (entry.get("received_date") == received_date and entry.get("sender") == msg["sender"]
                and entry.get("text") == msg["text"]):
            return entry
    return None


# ------------------------------------------------------------ gemini ----
def call_gemini_batch(batch, received_date, weekday, model, api_key, timeout=90):
    msgs_json = json.dumps([{"id": m["uid"], "sender": m["sender"], "text": m["text"]} for m in batch],
                           ensure_ascii=False, indent=1)
    prompt = PROMPT.format(received_date=received_date, weekday=weekday, messages_json=msgs_json)
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                             "responseSchema": BATCH_SCHEMA},
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    resp = requests.post(API_URL.format(model=model), json=body, headers=headers, timeout=timeout)
    if resp.status_code != 200:
        # Never include request headers (they hold the key) in error messages.
        raise ExtractionError(f"HTTP {resp.status_code}: {resp.text[:160].strip()}")
    try:
        parts = resp.json()["candidates"][0]["content"]["parts"]
        data = json.loads("".join(p.get("text", "") for p in parts))
    except (KeyError, IndexError, ValueError) as exc:
        raise ExtractionError(f"unexpected response format: {exc}") from exc
    if isinstance(data, dict):
        data = data.get("results") or data.get("messages") or [data]
    by_id = {str(d.get("id")): d for d in data if isinstance(d, dict)}
    missing = [m["uid"] for m in batch if m["uid"] not in by_id]
    if missing:
        raise ExtractionError(f"response missing ids {missing}")
    return {m["uid"]: validate(by_id[m["uid"]], m) for m in batch}


def extract_with_gemini(batch, received_date, weekday, models, api_key, log):
    """Try each model; per model retry with backoff 5/15/30 s. Returns (results, model) or (None, None)."""
    for model in models:
        for attempt in range(len(BACKOFF_SECONDS) + 1):
            try:
                results = call_gemini_batch(batch, received_date, weekday, model, api_key)
                log.append(f"Gemini {model}: extracted {len(batch)} message(s) in one request.")
                return results, model
            except (ExtractionError, requests.RequestException) as exc:
                reason = str(exc) if isinstance(exc, ExtractionError) else f"network error {type(exc).__name__}"
                log.append(f"Gemini {model} attempt {attempt + 1} failed: {reason.splitlines()[0]}")
                if isinstance(exc, ExtractionError) and reason.startswith("HTTP 404"):
                    break  # model not available -> go straight to the next model
                if attempt < len(BACKOFF_SECONDS):
                    wait = BACKOFF_SECONDS[attempt]
                    log.append(f"  waiting {wait}s before retry...")
                    time.sleep(wait)
        log.append(f"Gemini {model}: giving up, trying next model.")
    return None, None


# ------------------------------------------------------- rule parser ----
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
PRODUCT_PATTERNS = [
    ("chocolate_truffle", r"chocolate truffle|choco truffle|chocolate cake|choco cake|choc truffle|truffle"),
    ("red_velvet", r"red velvet"),
    ("brownie", r"brownies?"),
    ("cupcake", r"cup ?cakes?"),
    ("cookie_jar", r"cookie jars?"),
]


def _num(token):
    token = token.strip().lower()
    if token in NUMBER_WORDS:
        return float(NUMBER_WORDS[token])
    try:
        return float(token)
    except ValueError:
        return None


def _cake_qty(before):
    """Read a cake size in kg from the words just before the cake name."""
    b = before.lower()
    if re.search(r"(one and a half|1\s*1/2|1½)\s*kg\s*$", b):
        return 1.5
    if re.search(r"(half|1/2|½)\s*(a\s*)?kg\s*$", b):
        return 0.5
    m = re.search(r"(\d+(?:\.\d+)?|one|two|three|four)\s*kgs?\s*$", b)
    if m:
        return _num(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)\s*$", b)
    return float(m.group(1)) if m else 1.0


def _count_before(before):
    m = re.search(r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten|twelve)\s*$", before.lower())
    return _num(m.group(1)) if m else 1.0


def rule_extract(msg, received_date):
    text = msg["text"]
    low = text.lower()
    received = date.fromisoformat(received_date)
    ex = {"customer": msg["sender"], "intent": "other", "items": [], "date": None, "time": None,
          "fulfilment": "unknown", "address": None, "payment_amount": None,
          "repeat_previous_order": False, "question": None, "notes": None}

    # date: explicit dates like "19 Dec", "19th December" or "2026-12-19" first, then relative words
    months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", low)
    m2 = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", low)
    if m:
        ex["date"] = m.group(1)
    elif m2:
        ex["date"] = date(received.year, months.index(m2.group(2)) + 1, int(m2.group(1))).isoformat()
    elif re.search(r"\btoday\b", low):
        ex["date"] = received.isoformat()
    elif re.search(r"\b(tomorrow|tmrw|tmr)\b", low):
        ex["date"] = (received + timedelta(days=1)).isoformat()
    else:
        for i, wd in enumerate(WEEKDAYS):
            if re.search(rf"\b({wd}|{wd[:3]})\b", low):
                ahead = (i - received.weekday()) % 7 or 7
                ex["date"] = (received + timedelta(days=ahead)).isoformat()
                break
    # time
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", low)
    if m:
        h = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
        ex["time"] = f"{h:02d}:{m.group(2) or '00'}"
    else:
        m = re.search(r"\b(morning|afternoon|evening|night)\b", low)
        if m:
            ex["time"] = m.group(1)
    # fulfilment + address
    if re.search(r"\bpick ?up\b", low):
        ex["fulfilment"] = "pickup"
    m = re.search(r"deliver(?:y|ed)?(?:\s+to)?\s+([A-Za-z][A-Za-z0-9 ]*?)(?:\s+on\b|\s*[.,?!]|$)", text, re.I)
    if re.search(r"deliver", low):
        ex["fulfilment"] = "delivery"
        if m:
            addr = re.sub(r"^(?:(?:on|to)\s+)?(?:today|tomorrow|tmrw|mon\w*|tue\w*|wed\w*|thu\w*|fri\w*|sat\w*|sun\w*)\s+(?:to\s+)?",
                          "", m.group(1).strip(), flags=re.I)
            addr = re.sub(r"^to\s+", "", addr, flags=re.I)
            if addr.lower() not in ("", "to", "possible"):
                ex["address"] = addr

    # items
    for product, pat in PRODUCT_PATTERNS:
        for m in re.finditer(pat, low):
            before = low[:m.start()]
            qty = _cake_qty(before) if product in ("chocolate_truffle", "red_velvet") else _count_before(before)
            after = low[m.end():m.end() + 12]
            eggless = bool(re.search(r"eggless", after)) or bool(re.search(r"eggless\s*$", before))
            ex["items"].append({"product": product, "quantity": float(qty), "eggless": eggless})
    # cakes that are not on the menu, e.g. "mango cake"
    for m in re.finditer(r"\b([a-z]+)\s+cake\b", low):
        if m.group(1) not in ("chocolate", "choco", "choc", "truffle", "velvet", "red"):
            ex["items"].append({"product": "unknown", "name": m.group(0), "eggless": False,
                                "quantity": float(_cake_qty(low[:m.start()]))})

    # intent
    if re.search(r"\bcancel", low):
        ex["intent"], ex["items"] = "cancel", []
    elif re.search(r"\b(paid|payment|advance|gpay|sent)\b", low) and (
            re.search(r"\d", low) or re.search(r"\b(full|fully|complete|entire|balance|remaining)\b", low)):
        ex["intent"], ex["items"] = "payment", []
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", low)]
        ex["payment_amount"] = nums[0] if nums else None
    elif (re.search(r"\b(make|change|instead|not)\b", low) and re.search(r"\bnot\b|\binstead\b", low)) \
            or (re.search(r"\binstead\b", low) and re.search(r"\d\s*kgs?\b", low)):
        ex["intent"] = "change"
        m = re.search(r"(\d+)\s*not\s*(\d+)", low)
        if m and ex["items"]:
            ex["items"][0]["quantity"] = float(m.group(1))
    elif "?" in text or re.search(r"^(do|can|could|is|are|what|how)\b", low):
        # A question mark alone does not make it a question: "1 kg chocolate cake today 7pm deliver possible?"
        # is an order request. Treat it as a question only if no items were mentioned.
        if not ex["items"]:
            ex["intent"] = "question"
            ex["question"] = text
            if "gluten" in low:
                ex["items"] = []
        elif ex["items"] or "same as last time" in low:
            ex["intent"] = "new_order"
    elif ex["items"] or "same as last time" in low:
        ex["intent"] = "new_order"
    if "same as last time" in low or "same as before" in low:
        ex["repeat_previous_order"] = True
    return ex


def validate(extracted, msg):
    if not isinstance(extracted, dict):
        raise ExtractionError(f"Message {msg['uid']}: output is not a JSON object")
    if extracted.get("intent") not in INTENTS:
        raise ExtractionError(f"Message {msg['uid']}: unknown intent {extracted.get('intent')!r}")
    if not extracted.get("customer"):
        extracted["customer"] = msg["sender"]
    extracted["items"] = extracted.get("items") or []
    for item in extracted["items"]:
        item["quantity"] = float(item["quantity"])
        item["eggless"] = bool(item.get("eggless", False))
    if extracted.get("fulfilment") not in ("pickup", "delivery"):
        extracted["fulfilment"] = "unknown"
    extracted.pop("id", None)
    return extracted


# -------------------------------------------------------------- main ----
def extract_all(messages, received_date, weekday, models, cache_path, offline=False,
                refresh=False, no_ai=False):
    """Return (list of extracted dicts, list of extractor labels, log lines)."""
    if isinstance(models, str):
        models = [models]
    cache = load_cache(cache_path)
    results = [None] * len(messages)
    sources = [None] * len(messages)
    log = []
    pending = []
    for i, msg in enumerate(messages):
        hit = None if refresh else find_cached(cache, msg, received_date)
        if hit:
            results[i] = validate(dict(hit["extracted"]), msg)
            sources[i] = "cache"
        else:
            pending.append(i)

    if pending and not offline and not no_ai:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            log.append("GEMINI_API_KEY not set; using rule-based parser for uncached messages.")
        else:
            batch = [messages[i] for i in pending]
            got, model = extract_with_gemini(batch, received_date, weekday, models, api_key, log)
            if got:
                for i in pending:
                    msg = messages[i]
                    results[i] = got[msg["uid"]]
                    sources[i] = f"gemini:{model}"
                    cache[content_key(msg, received_date)] = {
                        "message_id": msg["uid"], "sender": msg["sender"], "text": msg["text"],
                        "received_date": received_date, "model": model, "extracted": got[msg["uid"]]}
                save_cache(cache_path, cache)
                pending = []
    elif pending and offline:
        log.append("--offline: uncached messages go to the rule-based parser.")

    for i in pending:
        results[i] = rule_extract(messages[i], received_date)
        sources[i] = "rules"
    if pending:
        log.append(f"Rule-based parser used for {len(pending)} message(s).")
    return results, sources, log

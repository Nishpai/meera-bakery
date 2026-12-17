# Meera's bakery order processor

Every evening, this tool turns Meera's WhatsApp messages into:
1. an **order table** (customer, items, date, pickup/delivery, status),
2. **bills and dues** per customer, with total revenue, paid and due,
3. a **day-by-day baking plan**, checked against the 4 kg daily cake limit,
4. **draft replies** for every message that still needs an answer.

Gemini only *reads* the messages and turns them into structured data. All prices, discounts, delivery charges, the 24 h notice rule, the 4 kg limit and the 0.5 kg steps are plain Python.

## Setup
    cd meera-bakery
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    export GEMINI_API_KEY=...        # only needed for messages not yet in the cache

## Run
    .venv/bin/python bakery_tool.py                     # Gemini for uncached messages, cache for the rest
    .venv/bin/python bakery_tool.py --offline           # never call Gemini: cache, then rule-based parser
    .venv/bin/python bakery_tool.py --no-ai             # rule-based parser only (cache still used first)
    .venv/bin/python bakery_tool.py --show-extraction   # also print the extracted data per message
    .venv/bin/python bakery_tool.py --messages other.txt
    .venv/bin/python -m pytest -q tests                 # checks the hand-verified numbers, no API calls

Results are printed to the terminal and written to `reports/`: `report.md`, `orders.csv`, `bills.csv`, `baking_plan.csv`, `replies.csv`, `extracted.json`.

| File | Purpose |
|---|---|
| `messages.txt` | Input messages. Header `# received: YYYY-MM-DD`, then lines like `3.  09:40  Farhan: Same as last time pls` |
| `config.json` | Prices, repeat customers, delivery rules, limits, Gemini model chain |
| `ai_cache.json` | Saved Gemini results, keyed by message content |
| `replied.json` | Ids of messages Meera has already answered (created by `--mark-replied`) |
| `extractor.py` | Gemini batch extraction, cache, model fallback, rule-based parser |
| `bakery.py` | Order processing, pricing, rules, baking plan, reply templates |
| `bakery_tool.py` | Command-line entry point and report writer |
| `VERIFICATION.md` | Hand arithmetic for every bill and each day's capacity |

## Evening rerun workflow
1. Append the new messages to the end of `messages.txt`. If they arrived on a new day, put a new `# received: YYYY-MM-DD` line above them.
2. Run `.venv/bin/python bakery_tool.py`. Orders, bills and the baking plan are always recomputed from the full history. Only messages not yet in `ai_cache.json` go to Gemini, all in one request.
3. Send the drafts under **Draft replies**. Only messages that have not been answered yet are listed.
4. Record them as sent: `.venv/bin/python bakery_tool.py --mark-replied` marks every draft shown in that run. To mark only some, give ids or message numbers, e.g. `--mark-replied "2026-12-16 09:40 Farhan" 5`.
5. `--show-replied` lists the answered drafts again as well.

Each message has a stable id: `<received date> <HH:MM> <sender>`, with `#2` added if the same sender writes twice in the same minute.

## How messages are read
- All uncached messages are sent to Gemini in **one request**, which returns a JSON list with one object per message id.
- If a call fails, it is retried after 5 s, 15 s and 30 s. If it still fails (e.g. a 429 quota error), the next model in `config.json` → `gemini_models` is tried, because quotas are per model.
- If every model fails, or `--offline` is used with uncached messages, a **rule-based parser** (regex and keywords) reads them, so the script always finishes.
- The output shows which reader handled each message: `gemini:<model>`, `cache` or `rules`.

## Assumptions and policy
- **Vague or incomplete requests** get status `needs-clarification`, no bill, and a clarification reply asking for a complete order. Example: Farhan's "Same as last time pls". There is no order history, so the draft says Meera has no record of his previous order. It asks for the exact items, quantity (kg or count), eggless or not, the date, and pickup or delivery with address. It also asks that future orders include the full details in one message.
- **Sneha** (gluten free) is a question. The reply says gluten-free isn't on the menu, without inventing a policy.
- **Kiran** asked for a same-day order, so it is rejected politely and tomorrow or later is offered. "chocolate cake" is read as chocolate truffle.
- **Duplicates**: a message from the same customer with the same text is ignored (`duplicate ignored`). The draft confirms it is one order.
- **24 h notice**: if no time is given, the order is assumed to be for 18:00 (evening) on the requested day, and that is compared with the time the message arrived. "evening" = 18:00. Same-day orders are always rejected.
- **Cupcakes** are priced as boxes of 6 at Rs 270, plus any remaining cupcakes at Rs 50 each.
- **Repeat discount**: 10% off items only, for Anjali, Farhan and Kavya.
- **Delivery**: Rs 80. It is free when the items total after discount is **Rs 1,500 or more**. Pickup is free.
- **Anjali** cancelled before paying, so her bill is 0 and she is left out of the baking plan. Her first message gets no separate draft, because the cancellation reply covers it.
- **Replies use the final state** after all messages. So the draft for Rohit's first message already shows 12 cupcakes, and his change message gets its own update reply.
- Each customer has one active order.

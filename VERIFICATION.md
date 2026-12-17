# Hand check of the output numbers (messages of Wed 16 Dec 2026)

## Bills
| Customer | Working | Total | Paid | Due |
|---|---|---|---|---|
| Rohit | 0.5 kg red velvet eggless = 0.5 x (950 + 100) = 0.5 x 1050 = 525; 12 cupcakes = 2 boxes x 270 = 540; subtotal 525 + 540 = 1065; not a repeat customer, so no discount; delivery, 1065 < 1500, so + 80 | 1,145 | 0 | 1,145 |
| Kavya | 2 kg chocolate truffle = 2 x 800 = 1600; 12 brownies = 12 x 60 = 720; subtotal 1600 + 720 = 2320; repeat customer: 10% = 232, 2320 - 232 = 2088; delivery, 2088 >= 1500, so free | 2,088 | 1,000 | 1,088 |
| Imran | 1.5 kg red velvet = 1.5 x 950 = 1425; pickup, so no delivery charge | 1,425 | 0 | 1,425 |
| Divya | 3 cookie jars = 3 x 350 = 1050; 10 cupcakes = 1 box of 6 (270) + 4 x 50 (200) = 470; subtotal 1050 + 470 = 1520; delivery, 1520 >= 1500, so free. Msg 11 is a duplicate and is not billed twice | 1,520 | 0 | 1,520 |
| Anjali | cancelled (msg 9), never paid | 0 | 0 | 0 |
| Farhan, Sneha, Kiran | needs clarification / question / rejected same-day: no bill | - | - | - |

Revenue = 1145 + 2088 + 1425 + 1520 = **6,178**. Paid = **1,000**. Due = 6178 - 1000 = **5,178**.
The script printed: revenue Rs 6,178, paid Rs 1,000, due Rs 5,178. Matches.

## Notice period (24 h)
- Anjali msg 1, Wed 09:02, for Thu evening (18:00): 32 h 58 min, OK (later cancelled).
- Rohit, Wed 09:15, for Fri 18:00 (no time given): 56 h 45 min, OK.
- Kavya, Wed 10:05, for Thu 18:00 (no time given): 31 h 55 min, OK.
- Imran, Wed 11:45, for Thu 18:00 (no time given): 30 h 15 min, OK.
- Divya, Wed 12:20, for Sat 18:00: 77 h 40 min, OK.
- Kiran, Wed 14:30, for Wed 19:00: same day, rejected.
(The script prints these to 1 decimal, e.g. 54.8 h for Rohit.)

## Baking plan (cake limit 4 kg per day)
- Thu 17 Dec: Kavya 2 kg chocolate truffle + Imran 1.5 kg red velvet = 3.5 kg <= 4, OK. (Anjali's 1 kg cancelled.) Also 12 brownies.
- Fri 18 Dec: Rohit 0.5 kg red velvet eggless = 0.5 kg <= 4, OK. Also 12 cupcakes.
- Sat 19 Dec: Divya, no cake = 0 kg, OK. Also 10 cupcakes and 3 cookie jars.

All match the expected numbers.

## Batch 2: messages 13-15 (Wed 16 Dec evening)

### Notice for Imran's change (msg 13, Wed 17:00, for Thu 18:00 assumed)
From Wed 17:00 to Thu 18:00 = 25 h >= 24 h, so the change is allowed. The script shows "25.0 h notice".

### Capacity (4 kg per day)
- Thu 17 Dec before msg 13: Kavya 2 kg + Imran 1.5 kg = 3.5 kg.
  (At 11:45, when Imran first ordered, Anjali's 1 kg was still active: 1 + 2 + 1.5 = 4.5 kg. Anjali cancelled at 13:05, which freed the space, and Imran's order was confirmed then.)
- Msg 13: Imran changes to 2 kg. Thu = Kavya 2 + Imran 2 = 4.0 kg <= 4, so it is confirmed.
- Msg 14: Neha wants 1 kg on Thu. 4.0 + 1 = 5.0 kg > 4, so it is over capacity and not confirmed.
  Thu has 4 - 4 = 0 kg left, which is less than 0.5 kg, so no smaller size is offered.
  Next day Fri 18 Dec: Rohit 0.5 kg + Neha 1 kg = 1.5 kg <= 4, so Friday, 18 Dec is offered.

### Bills
- Imran: 2 kg red velvet = 2 x 950 = 1,900, pickup, so no delivery charge. Paid 0, due 1,900.
- Rohit: bill 1,145. "Paid full amount" means Python records the amount still due, 1,145 - 0 = 1,145. Due 0.
- Kavya: 2,088, paid 1,000, due 1,088 (unchanged).
- Divya: 1,520 (unchanged).
- Neha: over capacity, so no bill.

Revenue = 2088 + 1145 + 1900 + 1520 = **6,653**.
Paid = 1000 + 1145 = **2,145**.
Due = 1088 + 0 + 1900 + 1520 = **4,508** (6653 - 2145 = 4508).

### Baking plan
- Thu 17 Dec: Kavya 2 kg chocolate truffle + Imran 2 kg red velvet = 4 kg, OK. 12 brownies.
- Fri 18 Dec: Rohit 0.5 kg red velvet eggless, OK. 12 cupcakes.
- Sat 19 Dec: 0 kg cake, OK. 10 cupcakes, 3 cookie jars.

All match the expected numbers.

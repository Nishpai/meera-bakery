# Bakery plan - messages received up to 2026-12-16

## 0. Message extraction (which extractor read each message)

| # | Message id | Sender | Intent | Extractor |
|---|---|---|---|---|
| 1 | 2026-12-16 09:02 Anjali | Anjali | new_order | cache |
| 2 | 2026-12-16 09:15 Rohit | Rohit | new_order | cache |
| 3 | 2026-12-16 09:40 Farhan | Farhan | new_order | cache |
| 4 | 2026-12-16 10:05 Kavya | Kavya | new_order | cache |
| 5 | 2026-12-16 10:30 Sneha | Sneha | question | cache |
| 6 | 2026-12-16 11:10 Rohit | Rohit | change | cache |
| 7 | 2026-12-16 11:45 Imran | Imran | new_order | cache |
| 8 | 2026-12-16 12:20 Divya | Divya | new_order | cache |
| 9 | 2026-12-16 13:05 Anjali | Anjali | cancel | cache |
| 10 | 2026-12-16 14:30 Kiran | Kiran | new_order | cache |
| 11 | 2026-12-16 15:00 Divya | Divya | new_order | cache |
| 12 | 2026-12-16 16:10 Kavya | Kavya | payment | cache |
| 13 | 2026-12-16 17:00 Imran | Imran | change | cache |
| 14 | 2026-12-16 17:20 Neha | Neha | new_order | cache |
| 15 | 2026-12-16 17:45 Rohit | Rohit | payment | cache |

## 1. Order table

| Customer | Items | Date | Pickup/Delivery | Status | Note |
|---|---|---|---|---|---|
| Anjali | 1 kg Chocolate truffle cake | 2026-12-17 (Thu) | pickup | Cancelled | Anjali cancelled the order. Nothing to bake or collect. |
| Rohit | 0.5 kg Red velvet cake (eggless), 12 x Cupcake | 2026-12-18 (Fri) | delivery (HSR) | Confirmed | Changed from 6 cupcakes to 12 cupcakes. Enough notice. No time given; assumed evening. Paid in full. |
| Farhan | - | - | - | Need details | Said 'same as last time', but we don't have Farhan's old order. Asked Farhan for details. |
| Kavya | 2 kg Chocolate truffle cake, 12 x Brownie | 2026-12-17 (Thu) | delivery (Jayanagar 4th block) | Confirmed | Short notice - check time with customer. No time given; assumed evening. Rs 1,000 paid in advance. Rs 1,088 to collect. |
| Imran | 2 kg Red velvet cake | 2026-12-17 (Thu) | pickup | Confirmed | Changed from 1.5 kg to 2 kg. Short notice - check time with customer. No time given; assumed evening. Rs 1,900 to collect. |
| Divya | 3 x Cookie jar, 10 x Cupcake | 2026-12-19 (Sat) | delivery (Koramangala) | Confirmed | Enough notice. No time given; assumed evening. Rs 1,520 to collect. |
| Kiran | 1 kg Chocolate truffle cake | 2026-12-16 (Wed) | delivery | Can't do | Wanted it today. We need a day's notice, so we said no. |
| Neha | 1 kg Chocolate truffle cake | 2026-12-17 (Thu) | delivery (JP Nagar) | Waiting for customer | Thursday is full (4 kg). Asked Neha to choose Friday or cancel. |
| Sneha | - | - | - | Question | Asked: Do you do gluten free? Reply drafted. |
| Divya | 3 x Cookie jar, 10 x Cupcake | 2026-12-19 (Sat) | delivery (Koramangala) | Duplicate | Same message sent twice. Counted once. |

## 2. Bills & dues

### Rohit

- 0.5 kg Red velvet cake eggless @ Rs 1050/kg: Rs 525
- 12 x Cupcake (2 box of 6 @ Rs 270): Rs 540
- **Subtotal**: Rs 1,065
- **Discount**: Rs 0
- **Delivery (delivery)**: Rs 80
- **Total**: Rs 1,145
- **Paid**: Rs 1,145
- **Due**: Rs 0

### Kavya

- 2 kg Chocolate truffle cake @ Rs 800/kg: Rs 1,600
- 12 x Brownie @ Rs 60: Rs 720
- **Subtotal**: Rs 2,320
- **Discount (10% repeat customer)**: -Rs 232
- **Delivery (delivery)**: Rs 0
- **Total**: Rs 2,088
- **Paid**: Rs 1,000
- **Due**: Rs 1,088

### Imran

- 2 kg Red velvet cake @ Rs 950/kg: Rs 1,900
- **Subtotal**: Rs 1,900
- **Discount**: Rs 0
- **Delivery (pickup)**: Rs 0
- **Total**: Rs 1,900
- **Paid**: Rs 0
- **Due**: Rs 1,900

### Divya

- 3 x Cookie jar @ Rs 350: Rs 1,050
- 10 x Cupcake (1 box of 6 @ Rs 270 + 4 @ Rs 50): Rs 470
- **Subtotal**: Rs 1,520
- **Discount**: Rs 0
- **Delivery (delivery)**: Rs 0
- **Total**: Rs 1,520
- **Paid**: Rs 0
- **Due**: Rs 1,520

**Total revenue: Rs 6,653 | Total paid: Rs 2,145 | Total due: Rs 4,508**

## 3. Baking plan

| Date | Cakes | Cake limit | Brownies | Cupcakes | Cookie jars | Orders |
|---|---|---|---|---|---|---|
| 2026-12-17 (Thu) | Chocolate truffle cake 2 kg, Red velvet cake 2 kg | 4 kg of 4 kg - full | 12 | 0 | 0 | Kavya, Imran |
| 2026-12-18 (Fri) | Red velvet cake (eggless) 0.5 kg | 0.5 kg of 4 kg - room for 3.5 kg more | 0 | 12 | 0 | Rohit |
| 2026-12-19 (Sat) | - | 0 kg of 4 kg - room for 4 kg more | 0 | 10 | 3 | Divya |

## 4. Draft replies (11 already replied, hidden)

**Msg 13 [2026-12-16 17:00 Imran] Imran:** "Can you make it 2 kg instead?"

> Hi Imran, no problem! Your order is updated: 2 kg red velvet cake for Thu 17 Dec, pickup. New total Rs 1,900. Thanks! Just a note: we need 24 hours' notice. We've planned this for Thu 17 Dec evening, so if you need it earlier in the day, please let us know right away.

**Msg 14 [2026-12-16 17:20 Neha] Neha:** "1 kg choco truffle tomorrow pls, delivery JP Nagar"

> Hi Neha! Thursday is fully booked, so we can't fit your 1 kg chocolate truffle cake that day. Would you like it on Friday, 18 Dec instead (same price, delivery to JP Nagar), or would you prefer to cancel? Just reply with your choice.

**Msg 15 [2026-12-16 17:45 Rohit] Rohit:** "Paid full amount"

> Hi Rohit, thank you! We've received your payment of Rs 1,145 for your bill of Rs 1,145. Nothing is left to pay. See you on Fri 18 Dec!


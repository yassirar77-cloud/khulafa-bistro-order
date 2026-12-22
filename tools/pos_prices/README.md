# POS price list builder

`menu_pos.json` (repo root) is built from the outlet's myPos "D-BISTRO7" daily
report emails (ITEMWISE SALES: item, qty, amount).

- `parse.py`  reads the downloaded report text files -> one row per POS item
  with its unit price (amount / qty; the most common price across the days).
- `build_menu.py` turns POS names into spoken menu names ("Maggi G Ayam Mamak"
  -> "maggi goreng ayam mamak"), keeps the exact POS button name as `pos_name`,
  and where a drink exists as both plain and "( T )" keeps the one that sells more.

To refresh prices: download newer reports, adjust the paths at the top of the
scripts, run both, commit the new `menu_pos.json`.

## Takeaway (bungkus) drink prices

The POS keeps takeaway drinks as separate "( T )" buttons under the category "MINUM(T)" at a higher price
("Teh" 2.00, "Teh ( T )" 2.80). Where a menu drink carries the table button and the same shop's reports show
its "( T )" button, the menu row also has `takeaway_price` and `takeaway_pos_name`. Aisha charges that price
for a drink the customer asked to be packed, and the cashier screen then shows the "( T )" button name.
Table prices are never changed by this step. Drinks whose menu row already is the "( T )" button (most iced
drinks, because that is the button the cashiers ring up) have no separate takeaway price.

## One price list for all four shops

The owner confirmed (17 Dec) that every shop charges the same prices and only a drink taken away costs more.
Cashiers at Bistro, Sek 6 and Sek 7 ring iced drinks on the "( T )" button even at the table, so their reports
show almost only the "( T )" price. Each such drink is now listed with the plain button and price (as rung on the
plain button in any shop's reports) and the "( T )" button and price as its takeaway price. A "( T )" drink with
no plain button in any shop's reports is left at its one price.

## The other shops follow Bistro

The owner (17 Dec): "Make all shops same price follow Bistro". Anything a shop sells under the same menu name as
Bistro is charged Bistro's price (and Bistro's takeaway price). Names Bistro does not sell keep the shop's own price.
One exception: Bistro's "nasi goreng ayam mamak" is 10.55, an average, so the other shops stay at 10.50.

## Khulafa Signature keeps its own prices

The owner (22 Dec): Khulafa Signature (Plaza Azalea Sek 14, myPos "D-SEK14") has different food and drink prices -
follow exactly its own reports. `menus/signature.json` is built from its daily reports 4-18 Dec with
`build_branch_menu.py signature SEK14 <folder> --takeaway`: a drink rung on both buttons gets its table button's
price and its own "( T )" price as the takeaway price. It does not follow Bistro.

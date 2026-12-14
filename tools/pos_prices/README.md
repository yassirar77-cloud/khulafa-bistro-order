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

"""Build menus/<branch>.json from a branch's myPos daily reports (ITEMWISE SALES).

usage: python tools/pos_prices/build_branch_menu.py <branch> <POS code> <folder of .TXT reports> [--takeaway]
e.g.   python tools/pos_prices/build_branch_menu.py vista VISTA ~/reports

Same rules as the Khulafa Bistro menu (parse.py + build_menu.py): price = the price the
item is sold at most often; POS short names are turned into spoken names; the exact
POS button name is kept as pos_name for the cashier.
"""
import collections
import contextlib
import glob
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
branch, code, folder = sys.argv[1], sys.argv[2], sys.argv[3]
TAKEAWAY = "--takeaway" in sys.argv[4:]      # a drink sold on both buttons: table price + its own "( T )" takeaway price

# ── read the reports ───────────────────────────────────────────────────
MON = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
items = collections.defaultdict(lambda: {"cat": None, "units": [], "qty": 0, "days": 0})
days = []
for f in glob.glob(os.path.join(folder, "*.TXT")) + glob.glob(os.path.join(folder, "*.txt")):
    L = open(f, errors="replace").read().splitlines()
    if not L or not re.match(rf"\s*D-{re.escape(code)}\s+ON\b", L[0]):
        continue
    m = re.search(r"ON (\d+)/(\w+)/(\d+)", L[0])
    days.append((int(m.group(3)), MON[m.group(2)], int(m.group(1))))
    s = next(i for i, l in enumerate(L) if "ITEMWISE" in l)
    cat = None
    for l in L[s + 1:]:
        if "SHIFTNO" in l or "STAFF WISE" in l:
            break
        m = re.match(r"^\s?(.+?)\s+(\d+)\s+(-?\d*\.\d\d)\s*$", l)
        if m:
            n = re.sub(r"\s+", " ", m.group(1).strip())
            q, a = int(m.group(2)), float(m.group(3))
            if q <= 0:
                continue
            it = items[(cat, n)]
            it["cat"] = cat
            it["units"].append(a / q)
            it["qty"] += q
            it["days"] += 1
        elif l.strip() and not l.startswith("=") and "ITEMNAME" not in l:
            cat = l.strip()
if not days:
    sys.exit(f"no D-{code} reports in {folder}")

P = []
for (cat, n), it in items.items():
    us = it["units"]
    r5 = [round(u * 20) / 20 for u in us]
    if max(us) - min(us) < 0.15:
        price = round(min(us) * 20) / 20                 # tiny drift = add-ons; the lowest is the base price
    else:
        cnt = collections.Counter(r5)
        top = max(cnt.values())
        price = [u for u in r5 if cnt[u] == top][-1]     # most common, latest on ties
    P.append({"cat": cat, "name": n, "price": round(price, 2), "qty": it["qty"]})

# ── spoken names (same rules as build_menu.py) ─────────────────────────
with contextlib.redirect_stdout(io.StringIO()):
    from order_engine import MENU                        # the built-in names Aisha already knows


def friendly(n):
    s = re.sub(r"\(\s*t\s*\)", " ", n.lower())
    s = re.sub(r"\(\s*([a-z])\.?\s*\)", lambda m: {"b": "besar", "m": "medium", "s": "small"}.get(m.group(1), m.group(1)), s)
    s = re.sub(r"[.+]", " ", s) if not re.search(r"\d\.\d", s) else s
    for a, b in [(r"\bg\b", "goreng"), (r"\bgoring\b", "goreng"), (r"\bgorng\b", "goreng"), (r"\bt mata\b", "telur mata"),
                 (r"\bdbl\b", "double"), (r"bihungoreng", "bihun goreng"), (r"\bc\b(?= bihun)", "campur"),
                 (r"\bkueyteow\b", "kuey teow"), (r"\bmozarella\b", "mozzarella"), (r"\bmozzerala\b", "mozzarella"),
                 (r"\bnes cafe\b", "nescafe"), (r"\bpathaya\b", "pattaya"), (r"\bkongfu\b", "kungfu"),
                 (r"\bbunkus\b", "bungkus"), (r"\bpiasang\b", "pisang goreng")]:
        s = re.sub(a, b, s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:-5] + " basah" if s.endswith(" basa") else s.replace(" kua ", " kuah ")


SKIP = re.compile(r"\bopen\b|\brm\b|\brm ?\d|ikut saiz|^foc |jumbo glass|bungkus|halls|mentos|gula gula|^buah \d|^asam$|"
                  r"bobo boy|extra sauce|^ext |nescafe besar bungkus|^\W*$|^\d", re.I)
KEEP = {"nasi lemak bungkus"}
DRINK_CATS = re.compile(r"minum|drink|jus|juice|air|beverage", re.I)


def category(c, n):
    f = n.split()[0]
    if c and DRINK_CATS.search(c):
        return "other" if re.search(r"telur|vadai|kacang|ais batu|tube ais", n) else "drink"
    if c and re.search(r"roti|naan|tosai|capati|chapati", c, re.I):
        return "lauk" if "ayam tandoori" in n else "bread"
    if f in ("nasi", "briyani", "beriani"):
        return "rice"
    if f in ("mee", "maggi", "bihun", "kuey", "indomee", "rojak", "mihun"):
        return "noodle"
    if c and re.search(r"western", c, re.I):
        return "other"
    return "lauk"


best = {}
for p in P:
    if (SKIP.search(p["name"]) and p["name"].lower() not in KEEP) or p["price"] <= 0:
        continue
    k = friendly(p["name"])
    if k not in best or p["qty"] > best[k]["qty"]:
        best[k] = dict(p, key=k)                          # the variant the branch actually sells most

# A drink rung on both its table button and its "( T )" button gets the table button's price, and the "( T )"
# price as its takeaway price - both from this shop's own reports (Khulafa Signature, 22 Dec).
takeaway = {}
if TAKEAWAY:
    T = re.compile(r"\(\s*t\s*\)", re.I)
    plain, packed = {}, {}
    for p in P:
        if (SKIP.search(p["name"]) and p["name"].lower() not in KEEP) or p["price"] <= 0:
            continue
        side = packed if T.search(p["name"]) else plain
        k = friendly(p["name"])
        if k not in side or p["qty"] > side[k]["qty"]:
            side[k] = p
    for k in list(best):
        if k in plain and k in packed and category(plain[k]["cat"], k) == "drink" and packed[k]["price"] > plain[k]["price"]:
            best[k] = dict(plain[k], key=k, qty=plain[k]["qty"] + packed[k]["qty"])
            takeaway[k] = packed[k]

# Spoken names customers use for the POS's short ones ("Teh" is teh tarik)
ALIAS = {"teh tarik": "teh", "kopi panas": "kopi", "milo panas": "milo", "air kosong": "ais kosong",
         "bandung": "sirap bandung ais", "bandung ais": "sirap bandung ais", "bandung panas": "sirap bandung panas",
         "cincau": "cincau ais", "maggi goreng ayam": "maggi goreng ayam mamak", "mee goreng ayam": "mee goreng ayam mamak",
         "maggi goreng mamak": "maggi goreng", "mee goreng": "mee goreng mamak", "bihun goreng": "bihun goreng mamak",
         "kuey teow goreng": "kuey teow goreng mamak"}
for a, b in ALIAS.items():
    if a in MENU and a not in best and b in best:
        best[a] = dict(best[b], key=a)

top = max((p["qty"] for p in best.values()), default=1)
anchor = best.get("roti canai", {}).get("qty") or top
out = {k: {"price": p["price"], "pos_name": p["name"], "category": category(p["cat"], k),
           "popularity": min(100, round(60 * p["qty"] / anchor))}
       for k, p in sorted(best.items())}
for k, v in out.items():
    t = takeaway.get(k) or takeaway.get(best[k].get("key"))
    if t is None and k in ALIAS and ALIAS[k] in takeaway and best[k]["name"] == best[ALIAS[k]]["name"]:
        t = takeaway[ALIAS[k]]
    if t:
        v["takeaway_price"], v["takeaway_pos_name"] = t["price"], t["name"]
d0, d1 = min(days), max(days)
fmt = lambda d: f"{d[2]:02d} {list(MON)[d[1]]} {d[0]}"
os.makedirs(os.path.join(ROOT, "menus"), exist_ok=True)
json.dump({"source": f"myPos daily reports, D-{code}, {fmt(d0)} - {fmt(d1)} ({len(days)} days)", "items": out},
          open(os.path.join(ROOT, "menus", f"{branch}.json"), "w"), indent=0, ensure_ascii=False)
print(f"{branch}: {len(days)} days, {len(out)} menu items, {len(set(out) & set(MENU))} already known to Aisha")
print("categories:", collections.Counter(v["category"] for v in out.values()))
print("POS groups:", collections.Counter(p["cat"] for p in P))

"""
Measure Aisha's understanding on the battery in cases.py, against the real AI.

  python tools/aisha_eval/run.py                 # default model
  python tools/aisha_eval/run.py qwen-plus other-model
  python tools/aisha_eval/run.py --menu          # also: every menu item, ordered by name
  python tools/aisha_eval/run.py --menu-only     # only that

Needs DASHSCOPE_API_KEY and QWEN_API_URL (same as the app).
"""
import concurrent.futures as cf
import contextlib
import io
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
with contextlib.redirect_stdout(io.StringIO()):
    import brain
    import cases
from openai import OpenAI

brain.print = lambda *a, **k: None          # keep the AI step quiet while measuring

client = OpenAI(api_key=os.getenv("DASHSCOPE_API_KEY", "dummy"),
                base_url=os.getenv("QWEN_API_URL", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"))
THREADS = int(os.getenv("EVAL_THREADS", "4"))


def ask(model, speech, order, asked):
    t = time.time()
    d = None
    for _ in range(4):
        d = brain.understand(speech, [], order, asked, [("x", client, model)])
        if d:
            break
        time.sleep(10)
    return d, time.time() - t


def run_case(model, case):
    group, speech, order, asked, check = case
    d, dt = ask(model, speech, order, asked)
    if not d:
        return False, dt, group, speech, "NO RESPONSE"
    o, ch, un = brain.apply(d["ops"], order)
    try:
        ok = bool(check(o, d, ch))
    except Exception as e:
        ok = False
    shown = json.dumps({"order": [(l["name"], l["qty"], l["modifiers"]) for l in o], "a": d["answer_to_aisha"],
                        "i": d["intent"], "on": d.get("order_note"), "un": d["unmatched"] + un,
                        "ans": d.get("answer")}, ensure_ascii=False)
    return ok, dt, group, speech, shown


def battery(model):
    with cf.ThreadPoolExecutor(THREADS) as ex:
        R = list(ex.map(lambda c: run_case(model, c), cases.ALL))
    lat = sorted(r[1] for r in R)
    if os.getenv("EVAL_SAVE"):
        json.dump([{"group": r[2], "speech": r[3], "ok": r[0], "s": round(r[1], 2), "out": r[4]} for r in R],
                  open(os.path.join(os.getenv("EVAL_SAVE"), model.replace("/", "_") + ".json"), "w"), ensure_ascii=False, indent=1)
    print(f"\n=== {model}: {sum(r[0] for r in R)}/{len(R)} right, median {lat[len(lat) // 2]:.1f}s, "
          f"p90 {lat[int(len(lat) * .9)]:.1f}s, slowest {lat[-1]:.1f}s")
    by = {}
    for r in R:
        by.setdefault(r[2], [0, 0])
        by[r[2]][0] += r[0]
        by[r[2]][1] += 1
    print("   " + ", ".join(f"{g} {a}/{b}" for g, (a, b) in by.items()))
    for r in R:
        if not r[0]:
            print(f"  WRONG [{r[2]}] {r[3]!r} -> {r[4][:400]}")
    sys.stdout.flush()


def spoken(name):
    """How a customer would say a menu name (POS suffixes dropped)."""
    import re
    n = re.sub(r"\b(a|rm|1pc|1biji)$", "", name).strip()
    return n.replace(" dbl", " double").replace("1/2", "separuh").replace("3/4", "tiga suku")


def menu_sweep(model):
    """Order every menu item by name; report the ones that come back as something else."""
    names = sorted(brain.MENU)

    def one(name):
        d, dt = ask(model, f"saya nak {spoken(name)} satu", [], None)
        if not d:
            return name, None, dt
        o, ch, un = brain.apply(d["ops"], [])
        return name, [(l["name"].lower(), l["qty"], l["modifiers"]) for l in o], dt
    with cf.ThreadPoolExecutor(THREADS) as ex:
        R = list(ex.map(one, names))
    norm = lambda s: spoken(s).replace("thosai", "tosai").replace("chappathi", "capati")
    bad = [(n, o) for n, o, _ in R if not (o and len(o) == 1 and o[0][1] == 1 and norm(o[0][0]) == norm(n))]
    print(f"\n=== menu sweep {model}: {len(R) - len(bad)}/{len(R)} items come back as themselves")
    for n, o in bad:
        print(f"  {n!r} -> {o}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")] or [brain.DEFAULT_MODELS.split(",")[0]]
    for m in args:
        if "--menu-only" not in sys.argv:
            battery(m)
        if "--menu" in sys.argv or "--menu-only" in sys.argv:
            menu_sweep(m)

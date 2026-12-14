import json,re,sys,contextlib,io,collections
sys.path.insert(0,"/home/user/khulafa-bistro-order")
with contextlib.redirect_stdout(io.StringIO()):
    from order_engine import MENU
P=json.load(open("pos_items.json"))
def friendly(n):
    s=re.sub(r"\(\s*t\s*\)"," ",n.lower())
    s=re.sub(r"\(\s*([a-z])\.?\s*\)",lambda m:{"b":"besar","m":"medium","s":"small"}.get(m.group(1),m.group(1)),s)
    s=re.sub(r"[.+]"," ",s) if not re.search(r"\d\.\d",s) else s
    for a,b in [(r"\bg\b","goreng"),(r"\bgoring\b","goreng"),(r"\bgorng\b","goreng"),(r"\bt mata\b","telur mata"),(r"\bdbl\b","double"),(r"bihungoreng","bihun goreng"),
                (r"\bn cheese mozrela garlic\b","naan cheese mozzarella garlic"),(r"\bc\b(?= bihun)","campur"),(r"\bkueyteow\b","kuey teow"),(r"\bmozarella\b","mozzarella"),(r"\bmozzerala\b","mozzarella"),
                (r"\bnes cafe\b","nescafe"),(r"\bpathaya\b","pattaya"),(r"\bkongfu\b","kungfu"),(r"\bbunkus\b","bungkus"),(r"\bpiasang\b","pisang goreng"),(r"\bayambawang\b","ayambawang")]:
        s=re.sub(a,b,s)
    return re.sub(r"\s+"," ",s).strip()
SKIP=re.compile(r"\bopen\b|\brm\b|ikut saiz|^foc |jumbo glass|bungkus|halls|mentos|gula gula|^buah \d|^asam$|bobo boy|extra sauce|^ext |nescafe besar bungkus",re.I)
KEEP={"nasi lemak bungkus","telur bunkus ayam"}
def cat(c,n):
    f=n.split()[0]
    if c in("MINUMAN","SOFT DRINKS","MINUM(T)"):
        if re.search(r"telur|vadai|kacang|ais batu|tube ais",n): return "other"
        return "drink"
    if c in("ROTI","NAAN","Morning Tosai"):
        return "lauk" if "ayam tandoori" in n else "bread"
    if f in("nasi","briyani"): return "rice"
    if f in("mee","maggi","bihun","kuey","indomee","rojak"): return "noodle"
    if c=="WESTERN": return "other"
    return "lauk"
best={}
for p in P:
    if SKIP.search(p["name"]) and p["name"].lower() not in KEEP: continue
    if p["price"]<=0: continue
    k=friendly(p["name"])
    p=dict(p,key=k,T=p["cat"]=="MINUM(T)")
    if k not in best or p["qty"]>best[k]["qty"]: best[k]=p   # the variant the outlet actually sells most
ALIAS={"teh tarik":"teh","kopi panas":"kopi","milo panas":"milo","air kosong":"ais kosong","bandung":"sirap bandung ais","bandung ais":"sirap bandung ais","bandung panas":"sirap bandung panas",
 "cincau":"cincau ais","teh masala":"tea masala","naan mozzerella cheese":"naan mozzarella cheese","naan mumtaj":"naan mumtaj special","maggi goreng ayam":"maggi goreng ayam mamak",
 "mee goreng ayam":"mee goreng ayam mamak","maggi goreng mamak":"maggi goreng","mee goreng":"mee goreng mamak","bihun goreng":"bihun goreng mamak","kuey teow goreng":"kuey teow goreng mamak",
 "orange juice":"fresh orange","lychee ais":"lychee ais","neslo ais":"neslo ais"}
DROP_NEW={"naan mozzarella cheese","naan mumtaj special","tea masala"} - set(MENU)
for a,b in ALIAS.items():
    if a in MENU and a not in best and b in best: best[a]=dict(best[b],key=a)
for k in DROP_NEW: best.pop(k,None)
rc=best["roti canai"]["qty"]
out={}
for k,p in best.items():
    out[k]={"price":p["price"],"pos_name":p["name"],"pos_cat":p["cat"],"category":cat(p["cat"],k),"popularity":round(60*p["qty"]/rc),"clean":p["clean"],"spread":p["spread"]}
slim={k:{"price":v["price"],"pos_name":v["pos_name"],"category":v["category"],"popularity":v["popularity"]} for k,v in sorted(out.items())}
json.dump({"source":"myPos daily reports, Khulafa Bistro (D-BISTRO7), 28 Nov - 13 Dec 2026","items":slim},open("/home/user/khulafa-bistro-order/menu_pos.json","w"),indent=0,ensure_ascii=False)
json.dump(out,open("menu_pos.json","w"),indent=0,ensure_ascii=False)
ex=set(MENU); ps=set(out)
print("pos dine-in items",len(out),"existing",len(ex),"matched",len(ex&ps),"new",len(ps-ex))
print("EXISTING NOT IN POS:",sorted(ex-ps))
ch=[(k,MENU[k]["price"],out[k]["price"]) for k in sorted(ex&ps) if abs(MENU[k]["price"]-out[k]["price"])>0.001]
print("price changes",len(ch)); print(ch)
print("NOT CLEAN:",[(k,v["price"],v["spread"]) for k,v in out.items() if not v["clean"]])
print("catchange:",[(k,MENU[k]["category"],out[k]["category"]) for k in ex&ps if MENU[k]["category"]!=out[k]["category"]])

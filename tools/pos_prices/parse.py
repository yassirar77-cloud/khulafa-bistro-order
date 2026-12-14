import re,glob,json,statistics,collections,sys
D="/root/.claude/projects/-home-user-khulafa-bistro-order/93383f9d-66d6-576c-ac28-f7578e878c07/tool-results/"
items=collections.defaultdict(lambda:{"cat":None,"units":[],"qty":0,"days":0,"last":None})
files=[]
for f in glob.glob(D+"mcp-Gmail-blob-*.txt"):
    L=open(f,errors="replace").read().splitlines()
    if "BISTRO7" not in L[0]: continue
    m=re.search(r"ON (\d+)/(\w+)/(\d+)",L[0]); files.append((m.group(3)+m.group(2)+m.group(1),f,L))
MON={m:i for i,m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
files.sort(key=lambda t:(t[0][:4],MON[t[0][4:7]],t[0][7:]))
for day,f,L in files:
    s=next(i for i,l in enumerate(L) if "ITEMWISE" in l); cat=None
    for l in L[s+1:]:
        if "SHIFTNO" in l or "STAFF WISE" in l: break
        m=re.match(r"^\s?(.+?)\s+(\d+)\s+(-?\d*\.\d\d)\s*$",l)
        if m:
            n=re.sub(r"\s+"," ",m.group(1).strip()); q=int(m.group(2)); a=float(m.group(3))
            if q<=0: continue
            it=items[(cat,n)]; it["cat"]=cat; it["units"].append(a/q); it["qty"]+=q; it["days"]+=1; it["last"]=a/q
        elif l.strip() and not l.startswith("=") and "ITEMNAME" not in l: cat=l.strip()
out=[]
for (cat,n),it in items.items():
    # latest clean price: prefer most recent day whose unit price is a clean 5-sen value, else median
    us=it["units"]; r5=[round(u*20)/20 for u in us]
    if max(us)-min(us)<0.15: price=round(min(us)*20)/20          # tiny drift = add-ons; the lowest day is the base price
    else:
        cnt=collections.Counter(r5); top=max(cnt.values()); price=[u for u in r5 if cnt[u]==top][-1]   # most common, latest on ties
    clean=True
    out.append({"cat":cat,"name":n,"price":round(price,2),"qty":it["qty"],"days":it["days"],"clean":bool(clean),"spread":[round(min(it["units"]),2),round(max(it["units"]),2)]})
json.dump(out,open("pos_items.json","w"),indent=0)
print(len(files),"days",files[0][0],"->",files[-1][0],len(out),"items")
print(collections.Counter(o["cat"] for o in out))

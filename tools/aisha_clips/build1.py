import json, re, sys, difflib
sys.path.insert(0,'.'); sys.path.insert(0,'/home/user/khulafa-bistro-order')
import numpy as np
from phrases import SR, text
def merged_words():
    base=json.load(open("/tmp/claude-0/s/726231609466/scratchpad/base_align.json")); re_=json.load(open("/tmp/claude-0/s/726231609466/scratchpad/base_realign.json"))
    segs=[]
    for s in base:
        w=[x for x in s["w"] if not (193.6<=x[0]<223.0 or 638.5<=x[0]<699.2)]
        if w: segs.append(w)
    for s in re_:
        w=s["w"]
        if s["a"]<670.0: w=[x for x in w if x[0]<670.6]
        if w: segs.append(w)
    segs.sort(key=lambda w:w[0][0])
    words=[]; segend=set()
    for w in segs:
        words+=w; segend.add(len(words)-1)
    return words, segend
def phrases(words, segend, gap=0.22):
    out=[]; cur=[]
    for i,w in enumerate(words):
        cur.append(i)
        nxt=words[i+1] if i+1<len(words) else None
        if nxt is None or i in segend or re.search(r"[,.?!]\s*$", w[2]) or nxt[0]-w[1]>=gap:
            out.append((cur[0],cur[-1])); cur=[]
    return out
SUB=[("biryani","briyani"),("mutabak","murtabak"),("ciz","cheese"),("magi","maggi"),("mie","mee"),("mi","mee"),("kueh","kuey"),("teo","teow"),("kuei","kuey"),
     ("tomiam","tomyam"),("tom yum","tomyam"),("tum yum","tomyam"),("pataya","pattaya"),("mama","mamak"),("pelanta","planta"),("pelantar","planta"),("hawin","khawin"),("bum","boom"),("tisu","tissue"),
     ("tandori","tandoori"),("horlix","horlicks"),("holix","horlicks"),("laci","lychee"),("lachi","lychee"),("lachee","lychee"),("laici","lychee"),("jambo","jumbo"),("china","cina"),("capati","capati"),
     ("soup","sup"),("spesial","special"),("kau","kow"),("ko","kow"),("se","c"),("si","c"),("seh","c"),("sen","c"),("beza","besar"),("paprika","paprik"),("mesur","mysur"),("sadin","sardin"),("sardine","sardin"),
     ("haylam","hailam"),("ladna","ladna"),("puri","poori"),("badai","vadai"),("apam","appam"),("redang","rendang"),("kari","kari"),("curry","kari"),("masalah","masala"),("vegetable","vegetable"),("veg","veg"),("cam","cham"),("barley","barli"),("jus","juice")]
def norm(t):
    t=t.lower(); t=re.sub(r"[^a-z0-9 ]"," ",t); toks=t.split(); d=dict(SUB)
    return " ".join(d.get(k,k) for k in toks)
if __name__=="__main__":
    words,segend=merged_words(); ph=phrases(words,segend)
    P=[{"i":k,"w0":a,"w1":b,"t":text(words,a,b),"n":norm(text(words,a,b))} for k,(a,b) in enumerate(ph)]
    json.dump({"words":words,"phrases":P},open("base_final.json","w"),ensure_ascii=False)
    from order_engine import MENU
    byn={}
    for p in P: byn.setdefault(p["n"],p)
    exact=0; fuzzy=[]; miss=[]
    for key in MENU:
        nk=norm(key)
        if nk in byn: exact+=1; continue
        best=difflib.get_close_matches(nk,list(byn),n=1,cutoff=0.82)
        (fuzzy if best else miss).append((key,best[0] if best else None))
    print(len(P),"phrases; menu",len(MENU),"exact",exact,"fuzzy",len(fuzzy),"missing",len(miss))
    print("FUZZY:",fuzzy)
    print("MISSING:",[m[0] for m in miss])

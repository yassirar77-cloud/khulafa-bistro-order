import json, re, sys, os, difflib, shutil
sys.path.insert(0,'.'); sys.path.insert(0,'/home/user/khulafa-bistro-order')
import numpy as np
from phrases import SR, cut4, save, split_valleys
from build1 import merged_words, phrases as mk_phrases, norm
os.chdir('/home/user/khulafa-bistro-order')
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):
    from order_engine import MENU
OUT="static/audio/clips"; shutil.rmtree(OUT,ignore_errors=True); os.makedirs(OUT)
SP="/tmp/claude-0/s/726231609466/scratchpad/"
S={}
GAIN={}
FA=json.load(open(SP+"fa.json"))
for n in ("base","up1","up2"):
    S[n]=(np.load(SP+n+".npy"),FA[n]["words"],mk_phrases(FA[n]["words"],set(FA[n]["segend"])))
    _x=S[n][0].astype(np.float32); _f=_x[:len(_x)//441*441].reshape(-1,441); _r=np.sqrt((_f**2).mean(1)); GAIN[n]=float(np.sqrt((_r[_r>300]**2).mean()))
for n in GAIN.copy(): GAIN[n]=min(2.0,max(0.5,GAIN["base"]/GAIN[n])) if n!="base" else GAIN[n]
GAIN["base"]=1.0; print("gain",GAIN)
def wn(w): return norm(w[2])
def find(stream, target, after=0.0, nth=0, before=1e9):
    x,words,ph=S[stream]; tt=norm(target).split(); starts={a for a,_ in ph}; ends={b for _,b in ph}
    toks=[wn(w) for w in words]; cands=[]
    for L in range(max(1,len(tt)-2),len(tt)+3):
        for i in range(0,len(words)-L+1):
            if words[i][0]<after or words[i][0]>=before: continue
            cand=" ".join(t for t in toks[i:i+L] if t)
            sc=difflib.SequenceMatcher(None," ".join(tt),cand).ratio()
            if sc<0.8: continue
            sc+=0.06*(i in starts)+0.06*((i+L-1) in ends)
            cands.append((sc,i,i+L-1))
    if not cands: return None
    best=max(c[0] for c in cands)
    top=sorted([c for c in cands if c[0]>=best-1e-6],key=lambda c:c[1])
    return top[-1] if nth<0 else top[min(nth,len(top)-1)]
manifest={}
def emit(cid, stream, i0, i1, text, kind):
    x,words,_=S[stream]
    seg=cut4(x,words,i0,i1,stream)
    seg=np.clip(seg.astype(np.float32)*GAIN[stream],-32000,32000).astype(np.int16)
    save(seg, f"{OUT}/{cid}.wav")
    manifest[cid]={"text":text,"kind":kind,"src":[stream,round(words[i0][0],2),round(words[i1][1],2)],"dur":round(len(seg)/SR,2),"heard":"".join(w[2] for w in words[i0:i1+1]).strip()}
def slug(s): return re.sub(r"[^a-z0-9]+","_",s.lower()).strip("_")
problems=[]
def phrase(cid, text, stream="base", say=None, kind="phrase", **kw):
    """text may be 'A | B' = consecutive spans joined into one clip."""
    parts=[p.strip() for p in text.split("|")]
    W=S[stream][1]
    first=last=None
    if len(parts)==1:
        first=last=find(stream,parts[0],**kw)
    else:
        f=find(stream,parts[0],**kw)                      # anchor on the opening words
        if f:
            t=W[f[1]][0]; l=find(stream,parts[-1],after=t+0.01,before=t+9)
            if l: first,last=f,l
        if not first:                                     # else anchor on the closing words
            l=find(stream,parts[-1],**kw)
            if l:
                t=W[l[1]][0]; f=find(stream,parts[0],after=t-9,before=t,nth=-1)
                if f: first,last=f,l
    if not first: problems.append((cid,text)); return
    emit(cid,stream,first[1],last[2],say or " ".join(parts),kind)

# ---- menu items -------------------------------------------------------
x,words,ph=S["base"]
byn={}
for a,b in ph:
    byn.setdefault(norm("".join(w[2] for w in words[a:b+1])),(a,b))
ALIAS={ # menu key -> (stream, spoken text) when the plain name isn't a clean phrase
 "roti canai susu":("base","roti kanai suzu"),"roti special double":("base","roti special doubles"),"roti milo":("base","roti milos"),
 "capati kuah sardin":("base","capati kuah sadin"),"chappathi a":("base","chappathi biasa"),"chappathi kuah sardin a":("base","chappathi kuah sardine"),
 "thosai biasa":("base","tosai biasa"),"thosai paper":("base","tosai pepper"),"thosai telur":("base","tosai telur"),"tosai biasa a":("base","tosai biasa"),"tosai masala a":("base","tosai masala"),
 "naan mozzerella cheese":("base","naan mozzarella cheese"),"naan tajmahal":("base","naan Taj Mahal"),"nasi lemak bungkus":("base","nasi lemak bungkosa"),
 "kambing nasi putih":("base","kambing dengan nasi putih"),"kambing nasi sayur":("base","kambing dengan nasi dan sayur"),"briyani ayambawang telur":("base","biryani ayam bawang telur"),
 "maggi goreng basah":("base","maggi goreng basah"),"maggi goreng veg":("base","magi goreng vegetable"),"maggi tomyam":("base","magi tom yum"),
 "mee goreng tampa":("base","mi goreng tempah"),"bihun goreng basah":("base","bihun goreng basah"),"bihun goreng tomyam":("base","bihun goreng tom yum"),"bihun tomyam":("base","bihun tom yum"),
 "kuey teow goreng basah":("base","kueh teo goreng basah"),"kuey teow tomyam":("base","kueh teow tum yum"),"kuey teow kungfu":("base","kueh teo kung fu"),
 "indomee goreng":("base","indomie goreng"),"indomee double":("base","indomie double"),"indomee ayam dbl":("base","indomie ayam double"),
 "daging rendang":("base","daging rendangan"),"teh masala":("base","teh amasala"),"tea masala":("base","teh amasala"),"teh o ais limau jumbo":("base","teh o limau ais jumbo"),
 "ais batu":("base","air batu"),"tube ais":("base","tubuh ais"),"mee goreng":("up1","mi goreng"),"bihun goreng":("up1","mihun goreng"),"kuey teow goreng":("up1","kueh tiao goreng"),
 "teh":("up2","teh biasa"),"kopi panas":("up2","kopi"),"bandung":("up2","sirap bandung"),"bandung ais":("base","sirap bandung ais"),"bandung panas":("base","sirap bandung panas"),
 "telur 1/2 masak":("base","telur separuh masak"),"telur 3/4 masak":("base","telur tiga suku masak"),"idly 1pc":("up1","idli"),"100 plus":("base","seratus plus"),"coke tin":("base","coctin"),
 "extra joss angur":("base","extra juice anggos"),"extra joss mangga":("base","extra juice manga"),"extra joss ori":("base","extra juice ori"),"cincau":("base","cincau ais"),
 "milo panas":("up2","milo"),"teh o":("up2","teh o"),"indomee kosong":("base","indomie kosong"),
}
item_clip={}
for key in MENU:
    nk=norm(key); cid="item_"+slug(key)
    if key in ALIAS:
        st,txt=ALIAS[key]; f=find(st,txt)
        if f and f[0]>=0.9: emit(cid,st,f[1],f[2],key,"item"); item_clip[key]=cid
        else: problems.append((cid,txt))
    elif nk in byn:
        a,b=byn[nk]; emit(cid,"base",a,b,key,"item"); item_clip[key]=cid
# fallback: same dish under a POS spelling variant ("tosai telur a" -> "tosai telur")
for key in MENU:
    if key in item_clip: continue
    for v in {re.sub(r" a$","",key), re.sub(r" a$","",key).replace("thosai","tosai"), key.replace("thosai","tosai"), key.replace("tembikai","watermelon"), key.replace("teh khulafa","teh special")}:
        nv=norm(v)
        if v!=key and nv in byn:
            a,b=byn[nv]; emit("item_"+slug(key),"base",a,b,key,"item"); item_clip[key]="item_"+slug(key); break
# sub-phrase cuts (first words of a longer sentence)
for key,txt,cidtxt in [("kambing mysur","kambing mesur",None),("papadom","papa dom",None),("ais kosong","ais kosong",None)]:
    f=find("base",txt)
    if f: emit("item_"+slug(key),"base",f[1],f[2],key,"item"); item_clip[key]="item_"+slug(key)

# ---- numbers ----------------------------------------------------------
NUM=["satu","dua","tiga","empat","lima","enam","tujuh","lapan","sembilan","sepuluh"]
t0=words[find("base","Esrajos Ango memang popular")[2]][1]
numw=[i for i,w in enumerate(words) if w[0]>=t0 and re.fullmatch(r"\s*\d+[,.]?\s*",w[2])]
i1_=next(i for i in numw if re.sub(r"\D","",words[i][2])=="1"); i11=next(i for i in numw if re.sub(r"\D","",words[i][2])=="11")
for n,name in enumerate(NUM):
    i=next(i for i in numw if re.sub(r"\D","",words[i][2])==str(n+1)); emit(f"num_{n+1}","base",i,i,name,"number")

# ---- waiter phrases ---------------------------------------------------
phrase("greet_pagi","Selamat pagi | nak order apa hari ini",say="Selamat pagi, nak order apa hari ini?")
phrase("greet_tengahari","Selamat tengah hari | nak makan apa",say="Selamat tengah hari, nak makan apa?")
phrase("greet_petang","Selamat petang | jemput order",say="Selamat petang, jemput order.")
phrase("greet_malam","Selamat malam",say="Selamat malam.")
phrase("ask_order","Nak order apa",say="Nak order apa?")
phrase("intro","saya Aisyah | Boleh saya ambil pesanan anda",say="Saya Aisha. Boleh saya ambil pesanan anda?")
phrase("recommend","bestseller kami nasi ayam bawang | roti canai dan magi goreng",say="Bestseller kami nasi ayam bawang, roti canai dan maggi goreng.")
phrase("ack_catat","okey | saya catat",say="Okey, saya catat.",after=870)
phrase("ack_noted","Okey | noted",say="Okey, noted.",after=870)
phrase("ack_baik","Baik",say="Baik.",after=870)
phrase("more_1","ada lagi tak",say="Ada lagi tak?")
phrase("more_2","nak tambah apa-apa lagi",say="Nak tambah apa-apa lagi?")
phrase("more_3","Apa lagi nak order",stream="up2",say="Apa lagi nak order?")
phrase("more_4","Ada apa-apa lagi nak order",stream="up2",say="Ada apa-apa lagi nak order?")
phrase("takpe","Ok takpe",stream="up2",say="Okey, takpe.")
phrase("readback","Saya ulang pesanan ya",say="Saya ulang pesanan ya.")
phrase("order_is","Baik | pesanan anda ialah",say="Baik, pesanan anda ialah",after=870)
phrase("is_correct","betul ke pesanan ni",say="Betul ke pesanan ni?")
phrase("that_all","Itu sahaja",say="Itu sahaja?")
phrase("confirmed","pesanan anda sudah confirm",say="Pesanan anda sudah confirm.")
phrase("sent_kitchen","pesanan sudah dihantar ke dapur",say="Pesanan sudah dihantar ke dapur.")
phrase("wait","Tunggu sekejap ya | anggaran tunggu 10 hingga 15 minit",say="Tunggu sekejap ya, anggaran tunggu sepuluh hingga lima belas minit.")
phrase("thanks","Terima kasih banyak-banyak",say="Terima kasih banyak-banyak.")
phrase("cancel_that","Okey | cancel yang tu",say="Okey, cancel yang tu.",after=870)
phrase("removed","Saya buang dari order",say="Saya buang dari order.")
phrase("changed","Saya tukar pesanan anda",say="Saya tukar pesanan anda.")
phrase("updated","saya update pesanan",say="Saya update pesanan.")
phrase("added","Saya tambah dalam order",say="Saya tambah dalam order.")
phrase("unclear_1","Maaf | saya tak berapa faham | Boleh ulang",say="Maaf, saya tak berapa faham. Boleh ulang?",after=927)
phrase("unclear_2","Boleh cakap sekali lagi",say="Boleh cakap sekali lagi?")
phrase("unclear_3","Boleh cakap perlahan sikit",say="Boleh cakap perlahan sikit?")
phrase("which_one","Maksud anda yang mana satu",say="Maksud anda yang mana satu?")
phrase("hot_or_cold","Panas atau ais",say="Panas atau ais?")
phrase("drink_first","Nak minum apa dulu",say="Nak minum apa dulu?")
emit("ask_drink","base",110,112,"Nak minum apa?","phrase")
phrase("add_drink","Nak tambah minuman",stream="up2",say="Nak tambah minuman?")

# ---- suggestions (offer, mode, clip text) ------------------------------
SUG=[ # trigger keys, stream, spoken span, offer key, mode, display text
 (["roti canai"],"up1","Nak try roti canai telur | lagi sedap sikit","roti telur","swap","Nak try roti canai telur? Lagi sedap sikit."),
 (["naan biasa"],"up1","Naan cheese garlic memang sedap nak upgrade","naan cheese garlic","swap","Naan cheese garlic memang sedap, nak upgrade?"),
 (["naan cheese"],"up1","Nak try non-cheese double | Extra cheese lagi power","naan cheese double","swap","Nak try naan cheese double? Extra cheese, lagi power."),
 (["naan garlic"],"up1","Naan cheese garlic lagi sedap | Nak tambah cheese","naan cheese garlic","swap","Naan cheese garlic lagi sedap, nak tambah cheese?"),
 (["nasi ayam"],"up1","Nasi ayam bawang pun popular | Nak try","nasi ayam bawang","swap","Nasi ayam bawang pun popular, nak try?"),
 (["nasi ayam bawang"],"up1","Tambah sayur sekali | Nasi ayam bawang sayur | Memang favourite ramai","nasi ayam bawang sayur","swap","Tambah sayur sekali? Nasi ayam bawang sayur memang favourite ramai."),
 (["briyani ayam"],"up1","Biryani ayam bawang set paling laris | nak try set","briyani ayam bawang set","swap","Briyani ayam bawang set paling laris, nak try set?"),
 (["briyani telur"],"up1","biryani ayam telur | lagi power | nak upgrade","briyani ayam telur","swap","Briyani ayam telur lagi power, nak upgrade?"),
 (["briyani kambing"],"up1","biryani kambing set datang | lengkap | nak ambil set","briyani kambing set","swap","Briyani kambing set datang lengkap, nak ambil set?"),
 (["nasi goreng biasa"],"up1","nasi goreng kampung paling popular | nak tukar","nasi goreng kampung","swap","Nasi goreng kampung paling popular, nak tukar?"),
 (["nasi goreng cina"],"up1","Nasi goreng seafood lagi best | Nak upgrade","nasi goreng seafood","swap","Nasi goreng seafood lagi best, nak upgrade?"),
 (["nasi goreng mamak"],"up1","Nasi goreng pataya lagi special | Nak try","nasi goreng pattaya","swap","Nasi goreng pattaya lagi special, nak try?"),
 (["kuey teow goreng"],"up1","Kueh tiao goreng daging lagi puas nak upgrade","kuey teow goreng daging","swap","Kuey teow goreng daging lagi puas, nak upgrade?"),
 (["maggi goreng"],"up1","Maggi goreng seafood pun power | Nak try","maggi goreng seafood","swap","Maggi goreng seafood pun power, nak try?"),
 (["teh ais"],"up2","teh ais jumbo lagi puas | nak upgrade","teh ais jumbo","swap","Teh ais jumbo lagi puas, nak upgrade?"),
 (["teh o ais"],"up2","teh o limau ais pun | refreshing nak try","teh o limau ais","swap","Teh o limau ais pun refreshing, nak try?"),
 (["@naan"],"up2","Teh tarik dengan naan | memang sedap nak tambah","teh tarik","add","Teh tarik dengan naan memang sedap, nak tambah?"),
 (["@maggi"],"up2","milo ais pun best dengan Maggi nak tambah","milo ais","add","Milo ais pun best dengan maggi, nak tambah?"),
]
sugg=[]
for trig,st,span,offer,mode,disp in SUG:
    if offer not in MENU or any(t not in MENU for t in trig if not t.startswith("@")): problems.append(("sug-menu",offer,trig)); continue
    cid="sug_"+slug(trig[0])+"__"+slug(offer); n=len(problems)
    phrase(cid,span,stream=st,say=disp,kind="suggest")
    if len(problems)==n: sugg.append({"when":trig,"clip":cid,"offer":offer,"mode":mode})

# ---- manual fixes (word indices / times checked by hand) ----------------
def emit_t(cid, stream, a, b, text, kind="item"):
    x=S[stream][0]; seg=x[int(a*SR):int(b*SR)].astype(np.float32); f=int(0.012*SR)
    seg[:f]*=np.linspace(0,1,f); seg[-f:]*=np.linspace(1,0,f)
    save(seg.astype(np.int16), f"{OUT}/{cid}.wav")
    manifest[cid]={"text":text,"kind":kind,"src":[stream,a,b],"dur":round(len(seg)/SR,2),"heard":text}
for key,i0,i1 in [("teh masala",1782,1783),("tea masala",1782,1783),("teh o",1667,1669),("teh tarik",1659,1660),("teh ais",1758,1759),("milo",1852,1852),("milo panas",1852,1852),("teh o limau ais",1673,1676),("kopi o",1794,1795),("jumbo kopi o ais",1843,1846),("teh c",1701,1702),("horlicks ais",1896,1897)]:
    if key in MENU: emit("item_"+slug(key),"base",i0,i1,key,"item"); item_clip[key]="item_"+slug(key)
if "air panas" in MENU: emit_t("item_air_panas","base",805.39,806.32,"air panas"); item_clip["air panas"]="item_air_panas"
json.dump({"clips":manifest,"items":item_clip,"suggestions":sugg},open(f"{OUT}/manifest.json","w"),ensure_ascii=False,indent=1)
print("clips",len(manifest),"items",len(item_clip),"/",len(MENU),"suggestions",len(sugg))
print("PROBLEMS",problems)
print("NO CLIP:",[k for k in MENU if k not in item_clip])

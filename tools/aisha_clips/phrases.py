import json, numpy as np, sys, re, io, wave
SR=22050
def load(name):
    x=np.load(name+".npy"); r=json.load(open(name+"_align.json"))
    words=[w for s in r for w in s["w"]]   # [start,end,text,prob]
    return x, words
def energy(x, t0, t1, frame=0.005):
    n=int(SR*frame); a=max(0,int(t0*SR)); b=min(len(x),int(t1*SR))
    if b-a<n: return np.array([0.0]), a
    seg=x[a:b].astype(np.float32); nf=len(seg)//n
    return np.sqrt((seg[:nf*n].reshape(nf,n)**2).mean(1)), a
def snap(x, t_prev_end, t_next_start, margin=0.12):
    """Quietest instant in the gap between two words (searched a little beyond the reported times)."""
    lo=min(t_prev_end,t_next_start)-margin; hi=max(t_prev_end,t_next_start)+margin
    e,a=energy(x,lo,hi)
    k=5
    if len(e)>k: e=np.convolve(e,np.ones(k)/k,mode="same")
    i=int(np.argmin(e)); return a/SR + i*0.005
def phrases(x, words, gap=0.22):
    out=[]; cur=[]
    for i,w in enumerate(words):
        cur.append(i)
        nxt=words[i+1] if i+1<len(words) else None
        punct=bool(re.search(r"[,.?!/]\s*$", w[2]))
        if nxt is None or punct or nxt[0]-w[1]>=gap:
            out.append((cur[0],cur[-1])); cur=[]
    return out
def cut(x, words, i0, i1, pad=0.04):
    a=snap(x, words[i0-1][1], words[i0][0]) if i0>0 else max(0,words[i0][0]-0.1)
    b=snap(x, words[i1][1], words[i1+1][0]) if i1+1<len(words) else min(len(x)/SR, words[i1][1]+0.15)
    seg=x[int(a*SR):int(b*SR)].copy()
    # trim leading/trailing near-silence, then pad + short fades
    e=np.abs(seg.astype(np.float32)); thr=max(250, 0.04*e.max())
    nz=np.where(e>thr)[0]
    if len(nz): seg=seg[max(0,nz[0]-int(pad*SR)):min(len(seg),nz[-1]+int((pad+0.03)*SR))]
    f=int(0.008*SR)
    if len(seg)>2*f:
        seg=seg.astype(np.float32); seg[:f]*=np.linspace(0,1,f); seg[-f:]*=np.linspace(1,0,f); seg=seg.astype(np.int16)
    return seg
def text(words,i0,i1): return re.sub(r"\s+"," ","".join(w[2] for w in words[i0:i1+1])).strip()
def save(seg, path):
    w=wave.open(path,"wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(seg.tobytes()); w.close()
if __name__=="__main__":
    for name in ("base","up1","up2"):
        x,words=load(name); ph=phrases(x,words)
        res=[{"i":k,"w0":a,"w1":b,"t":text(words,a,b),"dur":round(words[b][1]-words[a][0],2)} for k,(a,b) in enumerate(ph)]
        json.dump(res,open(name+"_phrases.json","w"),ensure_ascii=False)
        print(name,len(words),"words",len(res),"phrases")

# ---- pause-snapped cutting ----------------------------------------------
_SIL={}
def silences(x, key, frame=0.005, min_len=0.085):
    if key in _SIL: return _SIL[key]
    n=int(SR*frame); nf=len(x)//n
    e=np.sqrt((x[:nf*n].astype(np.float32).reshape(nf,n)**2).mean(1))
    thr=0.045*np.percentile(e,95)
    q=e<thr; out=[]; s=None
    for i,v in enumerate(q):
        if v and s is None: s=i
        elif not v and s is not None:
            if (i-s)*frame>=min_len: out.append((s*frame,i*frame))
            s=None
    if s is not None: out.append((s*frame,nf*frame))
    _SIL[key]=out; return out
def cut2(x, words, i0, i1, key):
    sil=silences(x,key); ws=words[i0][0]; we=words[i1][1]
    prev_mid=(words[i0-1][0]+words[i0-1][1])/2 if i0>0 else 0
    next_mid=(words[i1+1][0]+words[i1+1][1])/2 if i1+1<len(words) else len(x)/SR
    ca=[s for s in sil if ws-0.40<=s[1]<=ws+0.22 and s[1]>=prev_mid-0.05]
    cb=[s for s in sil if we-0.22<=s[0]<=we+0.45 and s[0]<=next_mid+0.05 and s[0]>ws+0.15]
    clean=[bool(ca),bool(cb)]
    a=min(ca,key=lambda s:abs(s[1]-ws))[1]-0.03 if ca else (snap(x,words[i0-1][1],ws) if i0>0 else max(0,ws-0.05))
    b=min(cb,key=lambda s:abs(s[0]-we))[0]+0.06 if cb else (snap(x,we,words[i1+1][0]) if i1+1<len(words) else we+0.1)
    seg=x[max(0,int(a*SR)):int(b*SR)].astype(np.float32)
    f=int(0.008*SR)
    if len(seg)>2*f: seg[:f]*=np.linspace(0,1,f); seg[-f:]*=np.linspace(1,0,f)
    return seg.astype(np.int16), clean

# ---- valley-snapped cutting ---------------------------------------------
_ENV={}
def envelope(x, key, frame=0.005):
    if key not in _ENV:
        n=int(SR*frame); nf=len(x)//n
        e=np.sqrt((x[:nf*n].astype(np.float32).reshape(nf,n)**2).mean(1))
        _ENV[key]=np.convolve(e,np.ones(7)/7,mode="same")
    return _ENV[key]
def valley(x, key, lo, hi, frame=0.005):
    e=envelope(x,key); a=max(0,int(lo/frame)); b=min(len(e),int(hi/frame))
    if b<=a: return lo
    return (a+int(np.argmin(e[a:b])))*frame
def cut3(x, words, i0, i1, key):
    ws=words[i0][0]; we=words[i1][1]
    a=valley(x,key,ws-0.18,ws+0.035) if i0>0 else max(0,ws-0.08)
    b=valley(x,key,max(we-0.035,ws+0.2),we+0.22) if i1+1<len(words) else we+0.12
    seg=x[max(0,int(a*SR)):int(b*SR)].astype(np.float32)
    f=int(0.012*SR)
    if len(seg)>2*f: seg[:f]*=np.linspace(0,1,f); seg[-f:]*=np.linspace(1,0,f)
    return seg.astype(np.int16)
def split_valleys(x, key, t0, t1, n, min_gap=0.22, frame=0.005):
    """Split [t0,t1] into n pieces at the n-1 deepest, well separated energy dips."""
    e=envelope(x,key); a=int(t0/frame); b=int(t1/frame); seg=e[a:b]
    order=np.argsort(seg); cuts=[]
    for i in order:
        t=(a+i)*frame
        if t-t0<0.15 or t1-t<0.15: continue
        if all(abs(t-c)>=min_gap for c in cuts): cuts.append(t)
        if len(cuts)==n-1: break
    return sorted(cuts)

def cut4(x, words, i0, i1, key):
    ws=words[i0][0]; we=words[i1][1]
    if i0>0:
        pe=min(words[i0-1][1],ws); a=valley(x,key,pe-0.02,ws+0.02) if ws-pe>0.01 else valley(x,key,ws-0.04,ws+0.02)
        a=max(a,ws-0.25)
    else: a=max(0,ws-0.08)
    if i1+1<len(words):
        ns=max(words[i1+1][0],we); b=valley(x,key,we-0.02,ns+0.02) if ns-we>0.01 else valley(x,key,we-0.02,we+0.04)
        b=min(b,we+0.30)
    else: b=we+0.12
    seg=x[max(0,int(a*SR)):int(b*SR)].astype(np.float32)
    f=int(0.012*SR)
    if len(seg)>2*f: seg[:f]*=np.linspace(0,1,f); seg[-f:]*=np.linspace(1,0,f)
    return seg.astype(np.int16)

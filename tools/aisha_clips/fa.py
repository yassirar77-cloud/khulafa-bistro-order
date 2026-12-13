import json, re, sys, numpy as np, torch, torchaudio
sys.path.insert(0,'.')
from build1 import merged_words
B=torchaudio.pipelines.MMS_FA; model=B.get_model(with_star=True).eval(); DICT=B.get_dict(star="*")
NUMW={0:"kosong",1:"satu",2:"dua",3:"tiga",4:"empat",5:"lima",6:"enam",7:"tujuh",8:"lapan",9:"sembilan",10:"sepuluh",11:"sebelas"}
def num_words(n):
    if n in NUMW: return NUMW[n]
    if n<20: return NUMW[n-10]+"belas"
    if n<100: return NUMW[n//10]+"puluh"+(NUMW[n%10] if n%10 else "")
    return "seratus"
def romanize(tok):
    t=tok.lower().strip()
    if re.fullmatch(r"\d+[,.]?",t): return num_words(int(re.sub(r"\D","",t)))
    if re.search(r"\d",t): return ""
    return re.sub(r"[^a-z']","",t)
def align_stream(x22, words):
    x=torch.tensor(x22.astype(np.float32)/32768)
    x16=torchaudio.functional.resample(x,22050,16000)
    out=[list(w) for w in words]; i=0; fixed=0
    while i<len(words):
        j=i
        while j+1<len(words) and words[j+1][1]-words[i][0]<22 : j+=1
        t0=max(0,words[i][0]-0.5); t1=min(len(x16)/16000,words[j][1]+0.5)
        wav=x16[int(t0*16000):int(t1*16000)].unsqueeze(0)
        idx=[k for k in range(i,j+1) if romanize(words[k][2])]
        toks=[[DICT["*"]]]+[[DICT[c] for c in romanize(words[k][2]) if c in DICT] for k in idx]+[[DICT["*"]]]
        with torch.inference_mode(): em,_=model(wav)
        try:
            flat=[t for w in toks for t in w]
            al,sc=torchaudio.functional.forced_align(em,torch.tensor([flat]),blank=0)
            spans=torchaudio.functional.merge_tokens(al[0],sc[0].exp())
            ratio=wav.shape[1]/em.shape[1]/16000
            p=0; wspans=[]
            for w in toks: wspans.append(spans[p:p+len(w)]); p+=len(w)
            for k,sp in zip(idx,wspans[1:-1]):
                if not sp: continue
                out[k][0]=t0+sp[0].start*ratio; out[k][1]=t0+sp[-1].end*ratio
                out[k]=out[k][:4]+[float(np.mean([s.score for s in sp]))]; fixed+=1
        except Exception as e: print("window fail",i,j,e)
        i=j+1
    print("aligned",fixed,"of",len(words)); return out
if __name__=="__main__":
    SP="/tmp/claude-0/s/726231609466/scratchpad/"
    bw,bse=merged_words(); res={"base":{"words":align_stream(np.load(SP+"base.npy"),bw),"segend":sorted(bse)}}
    for n in ("up1","up2"):
        r=json.load(open(SP+n+"_align.json")); w=[]; se=[]
        for s in r: w+=s["w"]; se.append(len(w)-1)
        res[n]={"words":align_stream(np.load(SP+n+".npy"),w),"segend":se}
    json.dump(res,open(SP+"fa.json","w"),ensure_ascii=False)

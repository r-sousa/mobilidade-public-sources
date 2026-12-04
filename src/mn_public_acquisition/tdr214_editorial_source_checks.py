"""Small bounded source checks for the current editorial reconstruction; no re-acquisition of cached data."""
import os,json,hashlib,base64,urllib.request,urllib.parse,subprocess,tempfile,pathlib,sys,time,re,concurrent.futures
REPO="r-sousa/EU-transp-weekly"
REF="norte2040-tdr214-visual-catalogue"
SRCREF="mobilidade-norte-recovery-20260919"
ROOT="statistics/assessments/norte2040-tdr214/visuals/"
DATA="statistics/assessments/norte-centro-2026-11-22/"
READ=os.environ.get("MN_PRIVATE_READ_TOKEN") or os.environ.get("MN_PRIVATE_SINK_TOKEN")
WRITE=os.environ.get("MN_PRIVATE_SINK_TOKEN")
if not READ or not WRITE:raise SystemExit("Private bridge tokens unavailable")
class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        nxt=super().redirect_request(req,fp,code,msg,headers,newurl)
        if nxt and urllib.parse.urlparse(newurl).hostname!=urllib.parse.urlparse(req.full_url).hostname:nxt.remove_header("Authorization")
        return nxt
opener=urllib.request.build_opener(SafeRedirect())
def gh(path,body=None,method="GET",write=False):
    h={"Authorization":"Bearer "+(WRITE if write else READ),"Accept":"application/vnd.github+json","User-Agent":"Norte2040-visual-render/1.0"}
    if body is not None:h["Content-Type"]="application/json"
    req=urllib.request.Request("https://api.github.com/repos/"+REPO+"/"+path,data=json.dumps(body).encode() if body is not None else None,headers=h,method=method)
    for n in range(3):
        try:
            with opener.open(req,timeout=120) as f:return json.load(f)
        except Exception:
            if write or n==2:raise
            time.sleep(2**n)
def blob(pin):
    z=gh("git/blobs/"+pin);b=base64.b64decode(z["content"])
    assert hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()==pin
    return b
def file(path,ref,pin=None):
    m=gh("contents/"+urllib.parse.quote(path,safe="/")+"?ref="+urllib.parse.quote(ref,safe=""))
    if pin:assert m["sha"]==pin
    return blob(m["sha"])
def sha(raw):return hashlib.sha256(raw).hexdigest()


OUT=ROOT+"editions/20261128/reconstructions/20261204/data/supplement-r2/"
def pack(x):return (json.dumps(x,ensure_ascii=False,indent=2)+"\n").encode()
def get(url):
    q=urllib.request.Request(url,headers={"User-Agent":"MobilidadeNorte-TdR214/1.0","Accept":"application/json"})
    with opener.open(q,timeout=22) as f:raw=f.read(2500001)
    assert len(raw)<2500001
    return raw
def rows(j):
    keys=j["id"];dims=j["dimension"];sizes=j["size"]
    cats=[]
    for k in keys:
        ix=dims[k]["category"]["index"];cats.append(sorted(ix,key=ix.get) if isinstance(ix,dict) else ix)
    out=[]
    for i,val in j["value"].items():
        n=int(i);co=[]
        for k in sizes[::-1]:co.append(n%k);n//=k
        out.append({**dict(zip(keys,[cats[k][i] for k,i in enumerate(co[::-1])])),"value":val,"flag":j.get("status",{}).get(i,"")})
    return out
rec={"run_id":os.environ.get("GITHUB_RUN_ID"),"sources":{},"scope":"F02 employment and F10 Portugal; preserve native responses and compare original labels; no silent replacement"};outputs={}
geos=["PT111","PT112","PT119","PT11A","PT11B","PT11C","PT11D","PT11E","PT11"]
try:
    u="https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/nama_10r_3empers?"+urllib.parse.urlencode([("lang","EN"),("nace_r2","B-E"),("wstatus","EMP"),("time","2023")]+[("geo",g) for g in geos]);raw=get(u);j=json.loads(raw);rr=rows(j);outputs["F02-employment-native.json"]=raw
    vals={r["geo"]:r["value"] for r in rr if r["geo"] in geos and r.get("nace_r2")=="B-E" and r.get("wstatus")=="EMP" and "thousand" in j["dimension"]["unit"]["category"]["label"].get(r.get("unit"),"").lower() and r.get("time")=="2023"};assert len(vals)==9
    expected={"PT11A":175.0,"PT119":77.1,"PT112":53.1,"PT11C":59.4,"PT111":24.3,"PT11D":7.7,"PT11E":3.7,"PT11B":3.4}
    match=all(abs(vals[k]-v)<.051 for k,v in expected.items())
    rec["sources"]["F02"]={"status":"MATCH_DISPLAYED" if match else "DIFFERENT_VINTAGE","url":u,"sha256":sha(raw),"values":vals,"rows":rr,"original_display":expected}
except Exception as e:rec["sources"]["F02"]={"status":"ERROR","detail":str(e)[:140]}
try:
    # Portugal geography 0 or PT determined from exact native INE metadata, not guessed.
    murl="https://www.ine.pt/ine/json_indicador/pindicaMeta.jsp?varcd=0014151&lang=PT";raw=get(murl);outputs["F10-INE-metadata.json"]=raw
    from mn_public_acquisition.ine_partitioned import _resolve_label,_period_labels,_flatten
    meta=json.loads(raw);g=_resolve_label(meta,2,"Portugal");p=next(k for k,v in _period_labels(meta).items() if v=="2024")
    u="https://www.ine.pt/ine/json_indicador/pindica.jsp?"+urllib.parse.urlencode({"op":"2","varcd":"0014151","lang":"PT","Dim1":p,"Dim2":g});raw=get(u);outputs["F10-Portugal-native.json"]=raw;rr=_flatten(json.loads(raw))
    rr=[z for z in rr if str(z.get("geocod"))==str(g) and str(z.get("period"))=="2024"];assert len(rr)==1
    v=float(str(rr[0]["valor"]).replace(",","."));rec["sources"]["F10"]={"status":"MATCH_DISPLAYED" if abs(v-65)<.5 else "DIFFERENT_VINTAGE","url":u,"sha256":sha(raw),"value":v,"native_row":rr[0],"original_display":65}
except Exception as e:rec["sources"]["F10"]={"status":"ERROR","detail":str(e)[:140]}
outputs["receipt.json"]=pack(rec)
entries=[]
for path,raw in outputs.items():
    z=gh("git/blobs",{"encoding":"base64","content":base64.b64encode(raw).decode()},"POST",True)["sha"];entries.append({"path":OUT+path,"mode":"100644","type":"blob","sha":z})
for i in range(3):
    head=gh("git/ref/heads/"+REF)["object"]["sha"];tree=gh("git/commits/"+head)["tree"]["sha"];nt=gh("git/trees",{"base_tree":tree,"tree":entries},"POST",True)["sha"];c=gh("git/commits",{"message":"Record targeted F02/F10 native evidence checks","tree":nt,"parents":[head]},"POST",True)["sha"]
    try:gh("git/refs/heads/"+REF,{"sha":c,"force":False},"PATCH",True);break
    except Exception:
        if i==2:raise
        time.sleep(2)
print("Targeted source checks:",{k:v["status"] for k,v in rec["sources"].items()},flush=True)

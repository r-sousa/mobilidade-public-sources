#!/usr/bin/env python3
"""Mobilidade Norte official BI-CSP fresh campaign. Public code, private evidence.
All provider requests are serial. No OSM, historical data or public artifacts.
"""
from __future__ import annotations
import argparse, base64, collections, csv, datetime as dt, gzip, hashlib, io, json
import os, random, re, sys, time, ssl, socket, subprocess, tempfile, urllib.error, urllib.parse, urllib.request
from email.utils import parsedate_to_datetime
from email.parser import Parser
from pathlib import Path

PROVIDER="https://bicsp.min-saude.pt"
HIERARCHY_URL=PROVIDER+"/pt/biufs/_vti_bin/SPMS.BICSP.SharePoint/Query.svc/GetUFS"
REGION="1"
ADJACENT_ULS={"921","925","928"}
CORE_TYPES={"USF","UCSP"}
FIELDS=("codLocalRnu","codPostal","codPostalLocalidade","codUfPoloh","codUfSedePolo",
        "dataInicioUf","desUfSedePolo","flagPoloSede","idUfSedePolo","idUnidade",
        "latitude","longitude","modelo","morada","tipoUnidade")
REPO="r-sousa/EU-transp-weekly"
BRANCH="mobilidade-norte-recovery-20260919"
BASE="statistics/derived/service-accessibility/csp-acquisition"
UA="Mobilidade-Norte official institutional directory research/1.0"
TERMINAL={"ok","empty","endpoint_not_found"}
TRANSIENT={408,429,500,502,503,504}
MAX_RESPONSE=4_000_000

def now(): return dt.datetime.now(dt.timezone.utc).isoformat()
def epoch(stamp): return dt.datetime.fromisoformat(stamp).timestamp()
def dump(value): return (json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True)+"\n").encode()
def gz(raw): return gzip.compress(raw,compresslevel=6,mtime=0)
def sha(raw): return hashlib.sha256(raw).hexdigest()
def gitsha(raw): return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
def csv_bytes(rows,fields):
    f=io.StringIO(newline="")
    w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore",lineterminator="\n")
    w.writeheader();w.writerows(rows);return f.getvalue().encode("utf-8")

class RedirectGuard(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        old=urllib.parse.urlparse(req.full_url);new=urllib.parse.urlparse(newurl)
        if new.scheme!="https" or new.hostname!=old.hostname:raise urllib.error.URLError("cross-origin redirect refused")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

OPENER=urllib.request.build_opener(RedirectGuard())

def provider_fetch(url):
    q=urllib.parse.urlparse(url)
    if q.scheme!="https" or q.hostname!="bicsp.min-saude.pt":raise ValueError("provider host mismatch")
    req=urllib.request.Request(url,headers={"Accept":"application/json;odata=verbose","User-Agent":UA})
    with OPENER.open(req,timeout=45) as f:
        raw=f.read(MAX_RESPONSE+1)
    if len(raw)>MAX_RESPONSE:raise ValueError("provider response size limit exceeded")
    return json.loads(raw),sha(raw)

class CurlTransportError(urllib.error.URLError):
    def __init__(self, code):
        super().__init__("curl transport failed")
        self.curl_exit_code=code

def approved_proxy_environment():
    proxy=os.environ.get("BI_CSP_APPROVED_HTTPS_PROXY","")
    try:
        q=urllib.parse.urlparse(proxy)
        if q.scheme!="https" or not q.hostname or q.path not in ("","/") or q.query or q.fragment:
            raise ValueError("approved HTTPS proxy configuration absent or invalid")
        _=q.port
    except ValueError:
        raise ValueError("approved HTTPS proxy configuration absent or invalid") from None
    # Deliberately do not forward private repository tokens, inherited
    # proxy settings, API credentials or unrelated workflow secrets.
    env={k:os.environ[k] for k in ("PATH","HOME","LANG","LC_ALL","TMPDIR") if k in os.environ}
    env["https_proxy"]=proxy
    return env

def provider_fetch_curl_tls12(url):
    return provider_fetch_curl(url,force_tls12=True)

def provider_fetch_approved_proxy(url):
    return provider_fetch_curl(url,approved_proxy=True)

def provider_fetch_curl(url,force_tls12=False,approved_proxy=False):
    q=urllib.parse.urlparse(url)
    if q.scheme!="https" or q.hostname!="bicsp.min-saude.pt":raise ValueError("provider host mismatch")
    with tempfile.TemporaryDirectory() as d:
        body=Path(d)/"body";headers=Path(d)/"headers"
        args=["curl","--disable","--silent","--show-error","--proto","=https"]
        if force_tls12:args+=["--tlsv1.2","--tls-max","1.2"]
        if approved_proxy:args+=["--noproxy",""]
        args+=["--connect-timeout","12","--max-time","45","--max-filesize",str(MAX_RESPONSE),
              "--header","Accept: application/json;odata=verbose","--user-agent",UA,
              "--output",str(body),"--dump-header",str(headers),"--write-out","%{http_code}",url]
        kwargs={"capture_output":True,"timeout":60}
        if approved_proxy:kwargs["env"]=approved_proxy_environment()
        p=subprocess.run(args,**kwargs)
        if p.returncode:raise CurlTransportError(p.returncode)
        status=int(p.stdout.decode("ascii"))
        blocks=re.split(r"\r?\n\r?\n",headers.read_text(encoding="iso-8859-1").strip())
        block=blocks[-1].splitlines()
        h=Parser().parsestr("\n".join(block[1:]))
        if not 200<=status<300:raise urllib.error.HTTPError(url,status,"provider HTTP response",h,None)
        raw=body.read_bytes()
        if len(raw)>MAX_RESPONSE:raise ValueError("provider response size limit exceeded")
        return json.loads(raw),sha(raw)

def classify_error(e):
    status=e.code if isinstance(e,urllib.error.HTTPError) else None
    retry=e.headers.get("Retry-After") if isinstance(e,urllib.error.HTTPError) and e.headers else None
    if status in (401,403):kind="access_denied"
    elif status in (404,410):kind="endpoint_not_found"
    elif status in TRANSIENT or isinstance(e,(urllib.error.URLError,TimeoutError)):kind="transient_error"
    else:kind="schema_or_http_error"
    reason=getattr(e,"reason",e)
    detail={"reason_type":type(reason).__name__}
    if isinstance(e,CurlTransportError):detail.update(network_class={5:"PROXY_DNS",6:"DNS_RESOLUTION",7:"TCP_CONNECTION",28:"TIMEOUT",35:"TLS_NEGOTIATION",56:"TLS_OR_RECEIVE_RESET",60:"TLS_CERTIFICATE",97:"PROXY_HANDSHAKE"}.get(e.curl_exit_code,"CURL_TRANSPORT"),curl_exit_code=e.curl_exit_code)
    elif isinstance(reason,socket.gaierror):detail.update(network_class="DNS_RESOLUTION",network_errno=reason.errno)
    elif isinstance(reason,ssl.SSLCertVerificationError):detail.update(network_class="TLS_CERTIFICATE",tls_verify_code=reason.verify_code)
    elif isinstance(reason,ssl.SSLError):detail.update(network_class="TLS_PROTOCOL",network_errno=reason.errno)
    elif isinstance(reason,(TimeoutError,socket.timeout)):detail.update(network_class="TIMEOUT")
    elif isinstance(reason,ConnectionError):detail.update(network_class="TCP_CONNECTION",network_errno=getattr(reason,"errno",None))
    elif isinstance(reason,OSError):detail.update(network_class="NETWORK_OS_ERROR",network_errno=reason.errno)
    elif str(reason)=="cross-origin redirect refused":detail.update(network_class="CROSS_ORIGIN_REDIRECT")
    elif isinstance(e,urllib.error.HTTPError):detail.update(network_class="HTTP_RESPONSE")
    else:detail.update(network_class="OTHER")
    return {"status":kind,"http_status":status,"retry_after":retry,"error_type":type(e).__name__}|detail

def retry_delay(rec,base=300):
    retry=rec.get("retry_after");delay=float(max(base,300))
    if retry:
        try:delay=max(delay,float(retry))
        except (ValueError,TypeError):
            try:delay=max(delay,parsedate_to_datetime(retry).timestamp()-epoch(rec["retrieved_at"]))
            except (ValueError,TypeError,OverflowError):pass
    return delay

def hierarchy_filter(j):
    keys=("ARSList","ACESList","UFList","ULSList")
    if not isinstance(j,dict) or not all(isinstance(j.get(k),list) for k in keys):
        raise ValueError("BI-CSP hierarchy schema changed")
    out={k:[{q:x[q] for q in ("Code","ParentCode","Title","URL")} for x in j[k]] for k in keys}
    if not out["UFList"]:raise ValueError("empty BI-CSP hierarchy")
    return out

def directory(h):
    ars={str(x["Code"]):x["Title"] for x in h["ARSList"]}
    uls={str(x["Code"]):x["Title"] for x in h["ULSList"]}
    areas={str(x["Code"]):x["Title"] for x in h["ACESList"]}
    rows=[]
    for x in h["UFList"]:
        kind=x["Title"].split()[0]
        if kind not in CORE_TYPES:continue
        m=re.fullmatch(r"/pt/biufs/(\d+)/(\d+)/(\d+)/(\d+)",x["URL"])
        if not m:raise ValueError("invalid native unit URL")
        region,ul,area,code=m.groups()
        if code!=str(x["Code"]) or region not in ars or ul not in uls or area not in areas:
            raise ValueError("inconsistent native hierarchy")
        phase=1 if region==REGION else (2 if ul in ADJACENT_ULS else 0)
        rows.append(dict(unit_code=code,unit_type=kind,unit_name=x["Title"],
                         health_region_code=region,health_region=ars[region],
                         uls_code=ul,uls=uls[ul],area_code=area,area=areas[area],
                         unit_url=PROVIDER+x["URL"],priority_phase=phase))
    if len({r["unit_code"] for r in rows})!=len(rows):raise ValueError("duplicate USF/UCSP unit codes")
    return sorted(rows,key=lambda x:(x["priority_phase"] or 3,int(x["uls_code"]),int(x["unit_code"])))

def latest_units(state):return {e["unit_code"]:e for e in state["attempts"] if e["event"]=="address"}
def last_event(state):return state["attempts"][-1] if state["attempts"] else None
def selected(state):return [r for r in directory(state["hierarchy"]) if r["priority_phase"]] if state.get("hierarchy") else []
def next_unit(state):
    latest=latest_units(state)
    return next((r for r in selected(state) if latest.get(r["unit_code"],{}).get("status") not in TERMINAL),None)

def institutional_rows(obj):
    if not isinstance(obj,dict) or obj.get("Success") is not True:raise ValueError("source Success not true")
    if "MoradasUF" not in obj:raise ValueError("missing MoradasUF")
    rows=obj["MoradasUF"]
    if rows is None:rows=[]
    if not isinstance(rows,list) or any(not isinstance(x,dict) for x in rows):raise ValueError("invalid MoradasUF")
    out=[]
    for r in rows:
        rec={k:r.get(k) for k in FIELDS}
        if any(isinstance(v,(dict,list)) for v in rec.values()):raise ValueError("non-scalar institutional field")
        out.append(rec)
    return out

def new_state(cfg):
    return {"schema_version":1,"campaign_id":cfg["campaign_id"],"created_at":now(),
            "policy":{"minimum_gap_seconds_after_completion":8,"minimum_transient_cooldown_seconds":300,
                      "concurrency":1,"phases":[{"phase":1,"health_region":"Norte"},{"phase":2,"adjacent_uls":sorted(ADJACENT_ULS)}],
                      "source":"BI-CSP official current only","fresh_acquisition":True},
            "hierarchy":None,"hierarchy_meta":None,"attempts":[],"windows_started":0,
            "status":"NEW","reason":"","publication_authorized":False}

def attempt(state,record_type,fetch,url,unit=None,transport="urllib"):
    rec={"event":record_type,"source_url":url,"request_started_at":now(),"run_id":os.environ.get("GITHUB_RUN_ID","local"),"transport":transport}
    if unit:rec["unit_code"]=unit["unit_code"];rec["phase"]=unit["priority_phase"]
    st=time.monotonic()
    try:
        obj,digest=fetch(url)
        if record_type=="hierarchy":
            h=hierarchy_filter(obj);d=directory(h)
            if not any(r["priority_phase"]==1 for r in d) or {r["uls_code"] for r in d if r["priority_phase"]==2}!=ADJACENT_ULS:
                raise ValueError("priority directory scope absent or changed")
            state["hierarchy"]=h
            rec.update(status="ok",source_sha256=digest)
        else:
            rows=institutional_rows(obj);rec.update(status="ok" if rows else "empty",source_sha256=digest,rows=rows)
    except (urllib.error.HTTPError,urllib.error.URLError,TimeoutError,ValueError,KeyError,TypeError) as e:
        rec.update(classify_error(e))
    rec["retrieved_at"]=now();rec["request_elapsed_seconds"]=round(time.monotonic()-st,3)
    if record_type=="hierarchy" and rec["status"]=="ok":
        state["hierarchy_meta"]={k:rec[k] for k in ("source_url","request_started_at","retrieved_at","source_sha256")}
    state["attempts"].append(rec)
    return rec

def counts(state):
    rows=selected(state);latest=latest_units(state);result=[]
    for phase in (1,2):
        ps=[x for x in rows if x["priority_phase"]==phase]
        status=collections.Counter(latest.get(x["unit_code"],{}).get("status","not_attempted") for x in ps)
        result.append({"phase":phase,"units":len(ps),"status":dict(status),
                        "terminal_responses":sum(status[t] for t in TERMINAL),
                        "address_rows":sum(len(latest.get(x["unit_code"],{}).get("rows",[])) for x in ps)})
    return result

def valid_coord(row):
    try:return -10<float(row["longitude"])<-6 and 36<float(row["latitude"])<43
    except (ValueError,TypeError):return False

def outputs(state):
    latest=latest_units(state);units=directory(state["hierarchy"]) if state.get("hierarchy") else []
    by={r["unit_code"]:r for r in units};sites=[];receipts=[]
    for k,e in sorted(latest.items()):
        receipts.append({q:e.get(q) for q in ("unit_code","phase","status","source_url","request_started_at","retrieved_at","source_sha256","http_status","retry_after","error_type","request_elapsed_seconds")}|{"site_rows":len(e.get("rows",[]))})
        for row in e.get("rows",[]):
            sites.append(by[k]|row|{"retrieved_at":e["retrieved_at"],"source_url":e["source_url"],"source_sha256":e["source_sha256"]})
    phases=counts(state)
    if sum(x["address_rows"] for x in phases)!=len(sites):raise ValueError("address counts do not reconcile")
    if not set(latest)<=set(by):raise ValueError("address checkpoint outside directory")
    if any(by[k]["priority_phase"]==0 for k in latest):raise ValueError("out of scope address checkpoint")
    coords={ (float(r["longitude"]),float(r["latitude"])) for r in sites if valid_coord(r)}
    start=state["attempts"][0]["request_started_at"] if state["attempts"] else None
    end=last_event(state)["retrieved_at"] if last_event(state) else None
    check_pairs=[(a,b) for a,b in zip(state["attempts"],state["attempts"][1:])]
    gaps=[epoch(b["request_started_at"])-epoch(a["retrieved_at"]) for a,b in check_pairs]
    if gaps and min(gaps)<7.95:raise ValueError("recorded provider pacing violates eight-second policy")
    qa={"schema_version":1,"campaign_id":state["campaign_id"],"status":state["status"],"reason":state["reason"],
        "as_of":now(),"collection_window":{"from":start,"to":end},"directory_retrieved":state["hierarchy_meta"],
        "directory_records":len(state["hierarchy"]["UFList"]) if state["hierarchy"] else None,
        "phase1_terminal_completion":state.get("phase1_terminal_completion"),
        "core_mainland_units":len(units),"phases":phases,"attempts":len(state["attempts"]),
        "address_rows":len(sites),"valid_coordinate_rows":sum(valid_coord(r) for r in sites),
        "distinct_candidate_coordinate_pairs":len(coords),"observed_min_gap_seconds":round(min(gaps),3) if gaps else None,
        "source_errors":dict(collections.Counter(e["status"] for e in state["attempts"] if e["status"] not in ("ok","empty"))),
        "source_error_classes":dict(collections.Counter(e.get("network_class","UNCLASSIFIED_PREVIOUS") for e in state["attempts"] if e["status"] not in ("ok","empty"))),
        "no_old_or_osm_data":True,"routing_eligible":False,"public_data_publication_authorized":False,
        "limits":["Directory membership does not establish active operation or access entitlement.","Coordinate pairs are candidate locations, not confirmed distinct buildings.","No NUTS spatial attribution or road routing is performed by this acquisition worker.","Empty/error/not-found responses are unresolved service-location evidence."]}
    fields=["unit_code","unit_type","unit_name","health_region_code","health_region","uls_code","uls","area_code","area","unit_url","priority_phase"]
    rfields=["unit_code","phase","status","source_url","request_started_at","retrieved_at","source_sha256","http_status","retry_after","error_type","request_elapsed_seconds","site_rows"]
    files={"state.json.gz":gz(dump(state)),"qa.json":dump(qa),
           "bicsp_primary_units_mainland.csv.gz":gz(csv_bytes(units,fields)),
           "bicsp_primary_sites_candidate.csv.gz":gz(csv_bytes(sites,fields+list(FIELDS)+["retrieved_at","source_url","source_sha256"])),
           "bicsp_query_receipts.csv.gz":gz(csv_bytes(receipts,rfields)),
           "attempts.json.gz":gz(dump(state["attempts"]))}
    if state.get("hierarchy"):files["bicsp_hierarchy.json.gz"]=gz(dump(state["hierarchy"]))
    files["manifest.json"]=dump({"campaign_id":state["campaign_id"],"fresh_official_only":True,"source":HIERARCHY_URL,
        "snapshot_start":start,"status":state["status"],"collection_window_end":end,"publication_authorized":False,
        "files":[{"path":k,"bytes":len(v),"sha256":sha(v),"git_blob_sha":gitsha(v)} for k,v in sorted(files.items())]})
    return files,qa

class GitHubSink:
    """Private repository only. Never print HTTP response bodies or tokens."""
    def __init__(self,root,campaign):
        self.root=root;self.campaign=campaign
        self.read=os.environ.get("MN_PRIVATE_READ_TOKEN") or os.environ.get("MN_PRIVATE_SINK_TOKEN")
        self.write=os.environ.get("MN_PRIVATE_SINK_TOKEN")
        if not self.read or not self.write:raise RuntimeError("private bridge tokens unavailable")
        self.saved_blob=None
        meta=self.gh("")
        if meta.get("private") is not True:raise RuntimeError("private sink visibility check failed")
        self.head()
    def gh(self,path,body=None,method="GET",write=False):
        url="https://api.github.com/repos/"+REPO+("/"+path if path else "")
        h={"Authorization":"Bearer "+(self.write if write else self.read),"Accept":"application/vnd.github+json","User-Agent":"Mobilidade-Norte-BICSP/1.0","X-GitHub-Api-Version":"2022-11-28"}
        if body is not None:h["Content-Type"]="application/json"
        request=urllib.request.Request(url,data=json.dumps(body).encode() if body is not None else None,headers=h,method=method)
        for i in range(3 if method=="GET" else 1):
            try:
                with OPENER.open(request,timeout=90) as f:return json.load(f)
            except urllib.error.HTTPError as e:
                if method!="GET" or e.code not in (500,502,503,504) or i==2:raise
                time.sleep(2**i)
    def head(self):return self.gh("git/ref/heads/"+urllib.parse.quote(BRANCH,safe="/"))["object"]["sha"]
    def state_blob(self,ref):
        try:return self.gh("contents/"+urllib.parse.quote(self.root+"/state.json.gz",safe="/")+"?ref="+urllib.parse.quote(ref,safe=""))["sha"]
        except urllib.error.HTTPError as e:
            if e.code==404:return None
            raise
    def load(self):
        blob=self.state_blob(self.head());self.saved_blob=blob
        if not blob:return None
        raw=base64.b64decode(self.gh("git/blobs/"+blob)["content"])
        if gitsha(raw)!=blob:raise ValueError("private checkpoint hash mismatch")
        state=json.loads(gzip.decompress(raw))
        if state.get("campaign_id")!=self.campaign or state.get("policy",{}).get("fresh_acquisition") is not True:
            raise ValueError("checkpoint belongs to a different campaign")
        return state
    def commit(self,state):
        files,qa=outputs(state); entries=[]
        for k,raw in files.items():
            b=self.gh("git/blobs",{"encoding":"base64","content":base64.b64encode(raw).decode()},"POST",True)["sha"]
            if gitsha(raw)!=b:raise ValueError("private sink blob verification failed")
            entries.append({"path":self.root+"/"+k,"mode":"100644","type":"blob","sha":b})
        target_blob=gitsha(files["state.json.gz"])
        for attempt_no in range(3):
            head=self.head()
            if self.state_blob(head)!=self.saved_blob:raise RuntimeError("campaign checkpoint modified by another writer")
            tree=self.gh("git/commits/"+head)["tree"]["sha"]
            tree=self.gh("git/trees",{"base_tree":tree,"tree":entries},"POST",True)["sha"]
            commit=self.gh("git/commits",{"message":"MN BI-CSP fresh official campaign: checkpoint "+str(len(state["attempts"])),"tree":tree,"parents":[head]},"POST",True)["sha"]
            try:
                self.gh("git/refs/heads/"+urllib.parse.quote(BRANCH,safe="/"),{"sha":commit,"force":False},"PATCH",True)
                if self.state_blob(commit)!=target_blob:raise RuntimeError("private checkpoint verification failed")
                self.saved_blob=target_blob;return qa
            except urllib.error.HTTPError as e:
                if e.code not in (409,422) or attempt_no==2:raise
                time.sleep(2)
        raise RuntimeError("private commit failed")

def progress(qa):
    # Only aggregate progress is public; no file content, unit identifiers, coordinates or URLs.
    print(json.dumps({k:qa[k] for k in ("status","reason","attempts","phases","address_rows","valid_coordinate_rows")},ensure_ascii=False),flush=True)

def parse_cfg(path):
    c=json.loads(Path(path).read_text())
    if not re.fullmatch(r"bicsp-fresh-\d{8}-v\d+",c["campaign_id"]):raise ValueError("invalid campaign id")
    if c["private_repo"]!=REPO or c["private_branch"]!=BRANCH:raise ValueError("unexpected private sink")
    if not re.fullmatch(r"\d{8}",c["campaign_id"].split("-")[2]):raise ValueError("invalid campaign date")
    c["root"]=BASE+"/"+c["campaign_id"].split("-")[2]+"/"+c["campaign_id"]
    for k,v,lo,hi in (("job_budget_minutes",c["job_budget_minutes"],10,220),("checkpoint_every",c["checkpoint_every"],1,10),("max_windows",c["max_windows"],1,5 if c.get("transport")=="curl_approved_https_proxy" else 4)):
        if not isinstance(v,int) or not lo<=v<=hi:raise ValueError("invalid bounded campaign setting: "+k)
    if c.get("transport","urllib") not in ("urllib","curl_tls12","curl_approved_https_proxy"):raise ValueError("invalid transport")
    return c

def set_output(resume):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("resume="+("true" if resume else "false")+"\n")

def run(cfg):
    if cfg.get("transport")=="curl_approved_https_proxy":approved_proxy_environment()
    sink=GitHubSink(cfg["root"],cfg["campaign_id"]);state=sink.load() or new_state(cfg)
    if state["status"]=="COMPLETE_WITH_GAPS":
        print("Campaign already completed; no provider requests.",flush=True);set_output(False);return 0
    if state["windows_started"]>=cfg["max_windows"]:
        print("Campaign execution-window cap reached; manual review required.",flush=True);set_output(False);return 0
    state["windows_started"]+=1;prior_attempts=len(state["attempts"])
    state["status"]="RUNNING";state["reason"]="";progress(sink.commit(state))
    deadline=time.monotonic()+cfg["job_budget_minutes"]*60
    dirty=0;consecutive_transient=0;resume=False
    transport=cfg.get("transport","urllib")
    fetch={"curl_tls12":provider_fetch_curl_tls12,"curl_approved_https_proxy":provider_fetch_approved_proxy,"urllib":provider_fetch}[transport]
    try:
        while True:
            unit=next_unit(state) if state["hierarchy"] else None
            if state["hierarchy"] and unit is None:
                state["status"]="COMPLETE_WITH_GAPS";state["reason"]="All scoped unit endpoints reached a terminal response; unresolved empty/not-found/coordinate/operation gates remain."
                break
            prev=last_event(state);delay=0
            if prev:
                if prev["status"] in ("access_denied","schema_or_http_error"):
                    state["status"]="PAUSED_SOURCE_REVIEW";state["reason"]="Access denial or schema/error gate; no further source requests.";break
                gap=retry_delay(prev,prev.get("cooldown_seconds",300)) if prev["status"]=="transient_error" else 8+random.uniform(0,0.5)
                delay=max(0,epoch(prev["retrieved_at"])+gap-time.time())
            # Reserve at least 3 minutes to checkpoint and shut down before workflow timeout.
            if time.monotonic()+delay+180>=deadline:
                state["status"]="PAUSED_TIME_BUDGET";state["reason"]="Bounded execution window exhausted; resume from same fresh campaign."
                resume=state["windows_started"]<cfg["max_windows"] and len(state["attempts"])>prior_attempts
                break
            if delay:
                if delay>=60:print("Provider cooldown; checkpoint retained; sleeping "+str(round(delay))+" seconds.",flush=True)
                time.sleep(delay)
            if state["hierarchy"] is None:
                e=attempt(state,"hierarchy",fetch,HIERARCHY_URL,transport=transport)
            else:
                url=unit["unit_url"]+"/_vti_bin/SPMS.BICSP.SharePoint/biufs.svc/addresses/UF/"+unit["unit_code"]
                e=attempt(state,"address",fetch,url,unit,transport=transport)
            dirty+=1
            if e["status"]=="transient_error":
                if cfg.get("single_connectivity_pilot") and len(state["attempts"])==prior_attempts+1 and e.get("http_status") is None:
                    e["cooldown_seconds"]=300
                    state["status"]="PAUSED_CONNECTIVITY";state["reason"]="Single verified transport pilot failed before HTTP; no further source requests."
                    break
                consecutive_transient+=1
                e["cooldown_seconds"]=300*(2**(consecutive_transient-1))
                state["reason"]="Transient provider error; cooling down before controlled retry."
                if consecutive_transient>=3:
                    state["status"]="PAUSED_PROVIDER_CIRCUIT_BREAKER";state["reason"]="Three consecutive transient responses; provider review required."
                    break
            elif e["status"] in ("access_denied","schema_or_http_error") or (e["event"]=="hierarchy" and e["status"]!="ok"):
                state["status"]="PAUSED_SOURCE_REVIEW";state["reason"]="Provider access/schema or hierarchy failure; retained evidence, no further requests."
                break
            else:
                consecutive_transient=0;state["reason"]=""
            phase1_now=False
            if state["hierarchy"] and state.get("phase1_terminal_completion") is None:
                p1=counts(state)[0]
                if p1["units"] and p1["terminal_responses"]==p1["units"]:
                    state["phase1_terminal_completion"]={"completed_at":now(),"status":p1,"meaning":"Every priority-one unit has a terminal endpoint response; empty/not-found/operation gates remain."}
                    phase1_now=True
                    print("Priority-one terminal-response milestone reached; checkpointing before phase two.",flush=True)
            if phase1_now or e["event"]=="hierarchy" or e["status"] not in ("ok","empty") or dirty>=cfg["checkpoint_every"]:
                progress(sink.commit(state));dirty=0
    except Exception as e:
        # Keep error details private; public logs show only class.
        state["status"]="PAUSED_EXECUTION_ERROR";state["reason"]="Adapter runtime error: "+type(e).__name__
        progress(sink.commit(state));set_output(False);return 1
    qa=sink.commit(state);progress(qa);set_output(resume)
    return 0 if state["status"] in ("COMPLETE_WITH_GAPS","PAUSED_TIME_BUDGET","PAUSED_PROVIDER_CIRCUIT_BREAKER","PAUSED_SOURCE_REVIEW") else 1

def main():
    p=argparse.ArgumentParser();p.add_argument("--request",required=True);a=p.parse_args()
    try:return run(parse_cfg(a.request))
    except Exception as e:
        # No credentials or private paths/contents in exception output.
        print("Worker preflight/checkpoint failed: "+type(e).__name__,file=sys.stderr,flush=True)
        return 1

if __name__=="__main__":sys.exit(main())

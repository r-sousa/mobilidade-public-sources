"""One read-only diagnostic of the documented public SDM hierarchy page.
No authenticated requests, redirect following, or address ingestion.
"""
import datetime as dt, json, os, re, time, urllib.error, urllib.request, urllib.parse
URL="https://sdm.min-saude.pt/hierarquia.aspx"
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def main():
    not_before=dt.datetime.fromisoformat(os.environ["SDM_NOT_BEFORE"]).timestamp()
    delay=max(0,not_before-time.time())
    if delay>600:raise ValueError("unreasonable diagnostic cooldown")
    if delay:print("Waiting for SDM provider cooldown.",flush=True);time.sleep(delay)
    op=urllib.request.build_opener(NoRedirect())
    req=urllib.request.Request(URL,headers={"User-Agent":"Mobilidade-Norte official institutional directory research/1.0"})
    receipt={"diagnostic_only":True,"source":URL,"started_at":dt.datetime.now(dt.timezone.utc).isoformat()}
    try:
        with op.open(req,timeout=30) as f:
            raw=f.read(4_000_001)
            if len(raw)>4_000_000:raise ValueError("response size gate")
            t=raw.decode("utf-8","replace")
            receipt.update(http_status=f.status,content_type=f.headers.get("Content-Type"),bytes=len(raw),login_form=bool(re.search(r'type=["\']password',t,re.I)),address_label=bool(re.search(r"morada",t,re.I)),coordinate_label=bool(re.search(r"latitude|longitude|coordenadas",t,re.I)),unit_label=bool(re.search(r"unidade funcional|unidades funcionais|UCSP|USF",t,re.I)))
    except urllib.error.HTTPError as e:
        receipt.update(http_status=e.code,retry_after=e.headers.get("Retry-After"))
        if 300<=e.code<400:
            location=urllib.parse.urlparse(e.headers.get("Location",""))
            receipt["redirect_observed"]=True;receipt["redirect_host"]=location.hostname
    except (OSError,ValueError) as e:
        reason=getattr(e,"reason",e)
        receipt.update(error_type=type(e).__name__,reason_type=type(reason).__name__,errno=getattr(reason,"errno",None))
    receipt["finished_at"]=dt.datetime.now(dt.timezone.utc).isoformat()
    print(json.dumps(receipt,sort_keys=True),flush=True)
    return 0 if receipt.get("http_status")==200 and not receipt.get("login_form") else 1
if __name__=="__main__":raise SystemExit(main())

"""Offline-only checks using fictional institutional directory records."""
import datetime as dt, gzip, json, os, pathlib, sys, tempfile, unittest, urllib.error, socket, ssl
from unittest.mock import patch
try:from mn_public_acquisition import bicsp_fresh as b
except ImportError:import bicsp_fresh as b

def item(code,parent,title,url):
    return {"Code":code,"ParentCode":parent,"Title":title,"URL":url}
def hfixture():
    return {"ARSList":[item(1,-1,"Norte","/pt/biufs/1"),item(2,-1,"Centro","/pt/biufs/2")],
            "ULSList":[item(811,1,"ULS Example Norte","/pt/biufs/1/811"),item(921,2,"ULS Example Guarda","/pt/biufs/2/921"),item(925,2,"ULS Example Viseu","/pt/biufs/2/925"),item(928,2,"ULS Example Aveiro","/pt/biufs/2/928"),item(922,2,"ULS Example Other","/pt/biufs/2/922")],
            "ACESList":[item(9001,811,"Area A","/pt/biufs/1/811/9001"),item(9002,921,"Area B","/pt/biufs/2/921/9002"),item(9003,922,"Other","/pt/biufs/2/922/9003"),item(9004,925,"Area C","/pt/biufs/2/925/9004"),item(9005,928,"Area D","/pt/biufs/2/928/9005")],
            "UFList":[item(100,921,"UCSP Test B","/pt/biufs/2/921/9002/100"),item(200,811,"USF Test A","/pt/biufs/1/811/9001/200"),item(201,811,"UCSP Test A2","/pt/biufs/1/811/9001/201"),item(300,811,"UCC Test excluded","/pt/biufs/1/811/9001/300"),item(400,922,"USF Test other","/pt/biufs/2/922/9003/400"),item(500,925,"USF Test C","/pt/biufs/2/925/9004/500"),item(600,928,"USF Test D","/pt/biufs/2/928/9005/600")]}
def state():
    s=b.new_state({"campaign_id":"bicsp-fresh-20261218-v1"});s["hierarchy"]=b.hierarchy_filter(hfixture());return s
def event(code,status,seq=0,rows=None):
    t=dt.datetime(2026,1,1,tzinfo=dt.timezone.utc)+dt.timedelta(seconds=seq*12)
    return {"event":"address","unit_code":code,"status":status,"request_started_at":t.isoformat(),"retrieved_at":(t+dt.timedelta(seconds=2)).isoformat(),"source_url":"https://bicsp.min-saude.pt/","source_sha256":"a"*64,"rows":rows or []}
class TestAdapter(unittest.TestCase):
    def test_strict_scope_and_priority(self):
        r=b.directory(hfixture());self.assertEqual([x["unit_code"] for x in r],["200","201","100","500","600","400"])
        s=state()
        self.assertEqual(len(b.selected(s)),5);self.assertEqual(b.next_unit(s)["unit_code"],"200")
        s["attempts"]=[event("200","ok"),event("201","empty",1)]
        self.assertEqual(b.next_unit(s)["unit_code"],"100")
    def test_transient_pending_preserves_priority(self):
        s=state();s["attempts"]=[event("200","transient_error")]
        self.assertEqual(b.next_unit(s)["unit_code"],"200")
    def test_no_old_records(self):
        s=b.new_state({"campaign_id":"bicsp-fresh-20261218-v1"})
        self.assertEqual(s["attempts"],[]);self.assertIsNone(s["hierarchy"])
        self.assertTrue(s["policy"]["fresh_acquisition"])
    def test_core_duplicate_fail_closed(self):
        h=hfixture();h["UFList"].append(h["UFList"][1].copy())
        with self.assertRaises(ValueError):b.directory(h)
    def test_unrelated_fields_not_persisted(self):
        z=b.institutional_rows({"Success":True,"MoradasUF":[{"longitude":-8.1,"latitude":41.2,"staff_name":"not retained"}]})
        self.assertNotIn("staff_name",z[0]);self.assertEqual(set(z[0]),set(b.FIELDS))
    def test_empty_vs_schema(self):
        self.assertEqual(b.institutional_rows({"Success":True,"MoradasUF":[]}),[])
        with self.assertRaises(ValueError):b.institutional_rows({"Success":True})
    def test_503_retry_after(self):
        e=urllib.error.HTTPError("https://bicsp.min-saude.pt/",503,"",{"Retry-After":"900"},None)
        r=b.classify_error(e);r["retrieved_at"]="2026-01-01T00:00:00+00:00"
        self.assertEqual(r["status"],"transient_error");self.assertEqual(b.retry_delay(r),900)
    def test_underlying_dns_and_tls_classification(self):
        e=urllib.error.URLError(socket.gaierror(-2,"name resolution"))
        self.assertEqual(b.classify_error(e)["network_class"],"DNS_RESOLUTION")
        e=urllib.error.URLError(ssl.SSLError("TLS error"))
        self.assertEqual(b.classify_error(e)["network_class"],"TLS_PROTOCOL")
    def test_access_denial_not_retryable(self):
        e=urllib.error.HTTPError("https://bicsp.min-saude.pt/",403,"",{},None)
        self.assertEqual(b.classify_error(e)["status"],"access_denied")
    def test_private_export_and_reconciliation(self):
        s=state();s["attempts"]=[event("200","ok",0,[{"latitude":41.2,"longitude":-8.1}]),event("201","empty",1)]
        files,q=b.outputs(s)
        self.assertEqual(q["address_rows"],1);self.assertEqual(q["valid_coordinate_rows"],1)
        self.assertEqual(q["phases"][0]["terminal_responses"],2);self.assertEqual(q["phases"][1]["terminal_responses"],0)
        self.assertEqual(json.loads(gzip.decompress(files["state.json.gz"]))["campaign_id"],s["campaign_id"])
        self.assertFalse(q["public_data_publication_authorized"]);self.assertFalse(q["routing_eligible"])
    def test_pacing_audit_rejects_overlap(self):
        s=state();s["attempts"]=[event("200","ok",0),event("201","empty",0)]
        with self.assertRaises(ValueError):b.outputs(s)
    def test_end_to_end_offline_retry_and_phase_order(self):
        class Clock:
            def __init__(self):self.t=0.0
            def time(self):return 1767225600+self.t
            def sleep(self,x):self.t+=x
            def now(self):return dt.datetime.fromtimestamp(self.time(),dt.timezone.utc).isoformat()
        clock=Clock();calls=[];snapshots=[]
        class Sink:
            def __init__(self,*args):pass
            def load(self):return None
            def commit(self,s):
                qa=b.outputs(s)[1]
                snapshots.append(json.loads(json.dumps(s)))
                return qa
        def fetch(url):
            calls.append(url);clock.t+=1
            if url==b.HIERARCHY_URL:return hfixture(),"a"*64
            code=url.rsplit("/",1)[1]
            if code=="200" and sum(x.endswith("/UF/200") for x in calls)==1:
                raise urllib.error.HTTPError(url,503,"",{},None)
            return {"Success":True,"MoradasUF":[{"longitude":-8.1,"latitude":41.2}]},"b"*64
        cfg={"root":"private/test","campaign_id":"bicsp-fresh-20261218-v1","max_windows":3,"job_budget_minutes":30,"checkpoint_every":2}
        with patch.object(b,"GitHubSink",Sink),patch.object(b,"provider_fetch",fetch),patch.object(b,"now",clock.now),patch.object(b.time,"time",clock.time),patch.object(b.time,"monotonic",lambda:clock.t),patch.object(b.time,"sleep",clock.sleep),patch.object(b,"progress"),patch.object(b,"set_output"):
            self.assertEqual(b.run(cfg),0)
        final=snapshots[-1];self.assertEqual(final["status"],"COMPLETE_WITH_GAPS")
        self.assertEqual([x.rsplit("/",1)[1] for x in calls[1:]],["200","200","201","100","500","600"])
        self.assertEqual(len([v for v in final["attempts"] if v["status"]=="transient_error"]),1)
        self.assertGreaterEqual(b.epoch(final["attempts"][2]["request_started_at"])-b.epoch(final["attempts"][1]["retrieved_at"]),300)
    def test_curl_transport(self):
        import subprocess
        def fake(args,**kw):
            self.assertIn("--tls-max",args);self.assertNotIn("--insecure",args)
            pathlib.Path(args[args.index("--output")+1]).write_bytes(b'{"Success":true}')
            pathlib.Path(args[args.index("--dump-header")+1]).write_text("HTTP/1.1 200 OK\nContent-Type: application/json\n\n")
            return subprocess.CompletedProcess(args,0,b"200",b"")
        with patch.object(b.subprocess,"run",fake):
            self.assertEqual(b.provider_fetch_curl_tls12(b.HIERARCHY_URL)[0],{"Success":True})
        with patch.object(b.subprocess,"run",return_value=subprocess.CompletedProcess([],35,b"000",b"")):
            with self.assertRaises(b.CurlTransportError) as ctx:b.provider_fetch_curl_tls12(b.HIERARCHY_URL)
            self.assertEqual(b.classify_error(ctx.exception)["network_class"],"TLS_NEGOTIATION")
    def test_standard_transport_single_pilot_stops_before_http(self):
        snapshots=[]; calls=[]
        class Sink:
            def __init__(self,*args):pass
            def load(self):
                s=state();s["windows_started"]=3;s["status"]="PAUSED_SESSION_INTERRUPTED"
                return s
            def commit(self,s):
                snapshots.append(json.loads(json.dumps(s)))
                return b.outputs(s)[1]
        def fetch(url):
            calls.append(url)
            raise urllib.error.URLError(ConnectionResetError(104,"reset"))
        cfg={"root":"private/test","campaign_id":"bicsp-fresh-20261218-v1","max_windows":4,"job_budget_minutes":30,"checkpoint_every":10,"single_connectivity_pilot":True}
        with patch.object(b,"GitHubSink",Sink),patch.object(b,"provider_fetch",fetch),patch.object(b,"progress"),patch.object(b,"set_output"):
            self.assertEqual(b.run(cfg),1)
        self.assertEqual(len(calls),1)
        self.assertEqual(snapshots[-1]["status"],"PAUSED_CONNECTIVITY")
        self.assertEqual(snapshots[-1]["windows_started"],4)
    def test_scoped_approved_proxy_transport(self):
        import subprocess
        proxy="https://fictional.example:443"
        def fake(args,**kw):
            self.assertEqual(args[:2],["curl","--disable"])
            self.assertNotIn(proxy,args)
            self.assertNotIn("--insecure",args)
            self.assertNotIn("--proxy-insecure",args)
            self.assertEqual(kw["env"]["https_proxy"],proxy)
            self.assertNotIn("MN_PRIVATE_SINK_TOKEN",kw["env"])
            self.assertNotIn("GITHUB_TOKEN",kw["env"])
            self.assertNotIn("HTTPS_PROXY",kw["env"])
            pathlib.Path(args[args.index("--output")+1]).write_bytes(b'{"Success":true}')
            pathlib.Path(args[args.index("--dump-header")+1]).write_text("HTTP/1.1 200 Connection established\n\nHTTP/1.1 200 OK\nContent-Type: application/json\n\n")
            return subprocess.CompletedProcess(args,0,b"200",b"")
        with patch.dict(os.environ,{"BI_CSP_APPROVED_HTTPS_PROXY":proxy,"MN_PRIVATE_SINK_TOKEN":"fictional-token","GITHUB_TOKEN":"fictional-token","HTTPS_PROXY":"https://unrelated.example"}):
            with patch.object(b.subprocess,"run",fake):
                self.assertEqual(b.provider_fetch_approved_proxy(b.HIERARCHY_URL)[0],{"Success":True})
        with patch.dict(os.environ,{"BI_CSP_APPROVED_HTTPS_PROXY":"http://fictional.example"}):
            with self.assertRaises(ValueError):b.approved_proxy_environment()
        with patch.dict(os.environ,{"BI_CSP_APPROVED_HTTPS_PROXY":""}):
            with self.assertRaises(ValueError):b.approved_proxy_environment()
    def test_public_relay_strict_metadata_and_digest(self):
        from email.utils import formatdate
        from io import BytesIO
        url=b.PROVIDER+"/pt/biufs/1/811/9001/200/_vti_bin/SPMS.BICSP.SharePoint/biufs.svc/addresses/UF/200"
        raw=b'{"Success":true,"MoradasUF":[]}'
        class Response(BytesIO):
            status=200
            headers={"X-Cors-Source":"upstream","Cache-Control":"no-store, no-transform","Date":formatdate(usegmt=True),"Content-Type":"application/json"}
        def fake(req,timeout):
            self.assertEqual(req.full_url,"https://proxy.cors.dev/"+url)
            self.assertIsNone(req.get_header("Authorization"))
            return Response(raw)
        with patch.object(b.RELAY_OPENER,"open",fake):
            obj,digest,meta=b.relay_pilot_fetch(url,url,b.sha(raw))
            self.assertTrue(meta["reference_digest_match"])
            self.assertEqual(digest,b.sha(raw))
            with self.assertRaises(b.RelayGateError) as ctx:b.relay_pilot_fetch(url,url,"0"*64)
            self.assertEqual(ctx.exception.reason_code,"RELAY_PILOT_HASH_MISMATCH")
        with patch.object(b.RELAY_OPENER,"open",fake):
            Response.headers["Age"]="100"
            with self.assertRaises(b.RelayGateError) as ctx:b.provider_fetch_public_relay(url)
            self.assertEqual(ctx.exception.reason_code,"RELAY_CACHE_GATE")
            Response.headers.pop("Age")
            Response.headers["X-Cors-Source"]="gateway"
            with self.assertRaises(b.RelayGateError):b.provider_fetch_public_relay(url)
        with self.assertRaises(b.RelayGateError):b.provider_fetch_public_relay("https://example.com/")
    def test_public_relay_owner_optout_stops(self):
        url=b.PROVIDER+"/pt/biufs/1/811/9001/200/_vti_bin/SPMS.BICSP.SharePoint/biufs.svc/addresses/UF/200"
        e=urllib.error.HTTPError("https://proxy.cors.dev",403,"",{"X-Cors-Source":"gateway","X-Cors-Error":"owner_opted_out"},None)
        with patch.object(b.RELAY_OPENER,"open",side_effect=e):
            with self.assertRaises(b.RelayGateError) as ctx:b.provider_fetch_public_relay(url)
        self.assertEqual(b.classify_error(ctx.exception)["status"],"access_denied")
    def test_public_relay_pilot_rejects_whole_campaign_on_mismatch(self):
        snapshots=[];calls=[]
        class Sink:
            def __init__(self,*args):pass
            def load(self):
                s=state();s["windows_started"]=4;s["status"]="PAUSED_CONNECTIVITY";return s
            def commit(self,s):
                snapshots.append(json.loads(json.dumps(s)))
                return b.outputs(s)[1]
        url=b.PROVIDER+"/pt/biufs/1/811/9001/200/_vti_bin/SPMS.BICSP.SharePoint/biufs.svc/addresses/UF/200"
        def fake(u):
            calls.append(u);return {"Success":True,"MoradasUF":[]},"b"*64,{"relay_source":"upstream"}
        cfg={"root":"private/test","campaign_id":"bicsp-fresh-20261218-v1","max_windows":5,"job_budget_minutes":30,"checkpoint_every":10,"transport":"cors_public_json"}
        with patch.object(b,"GitHubSink",Sink),patch.object(b,"verified_relay_reference",return_value=(url,"a"*64)),patch.object(b,"provider_fetch_public_relay",fake),patch.object(b,"progress"),patch.object(b,"set_output"):
            self.assertEqual(b.run(cfg),1)
        self.assertEqual(calls,[url])
        self.assertEqual(snapshots[-1]["status"],"PAUSED_RELAY_PILOT")
        self.assertEqual(snapshots[-1]["attempts"][-1]["status"],"schema_or_http_error")
        self.assertNotIn("rows",snapshots[-1]["attempts"][-1])
    def test_provider_host_rejects_nonofficial(self):
        with self.assertRaises(ValueError):b.provider_fetch("https://example.com/")
if __name__=="__main__":unittest.main()

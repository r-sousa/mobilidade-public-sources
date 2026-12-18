#!/usr/bin/env python3
"""Public connectivity diagnostics. Does not request BI-CSP HTTP data.
Direct DNS/TCP/TLS plus public DNS comparison; no credentials or proxy values logged.
"""
import argparse, ipaddress, json, shutil, socket, ssl, subprocess
import urllib.parse, urllib.request, urllib.error

HOST="bicsp.min-saude.pt"
def system_dns(host):
    try:
        x=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        ips={v[4][0] for v in x}
        return {"ok":True,"ipv4":sum(ipaddress.ip_address(a).version==4 for a in ips),"ipv6":sum(ipaddress.ip_address(a).version==6 for a in ips)}
    except socket.gaierror as e:return {"ok":False,"error_type":"gaierror","errno":e.errno}
    except OSError as e:return {"ok":False,"error_type":type(e).__name__,"errno":e.errno}

def public_dns(provider,endpoint,typ):
    try:
        url=endpoint+"?"+urllib.parse.urlencode({"name":HOST,"type":typ})
        req=urllib.request.Request(url,headers={"Accept":"application/dns-json","User-Agent":"Mobilidade-Norte public DNS diagnostic/1.0"})
        with urllib.request.urlopen(req,timeout=12) as res:raw=res.read(100_000)
        obj=json.loads(raw);typnum={"A":1,"AAAA":28}[typ]
        answers=[a for a in obj.get("Answer",[]) if a.get("type")==typnum]
        global_count=0
        for a in answers:
            try:global_count+=int(ipaddress.ip_address(a["data"]).is_global)
            except ValueError:pass
        return {"provider":provider,"type":typ,"dns_rcode":obj.get("Status"),"address_records":len(answers),"global_addresses":global_count,"ad":obj.get("AD")}
    except (OSError,ValueError,urllib.error.URLError) as e:
        return {"provider":provider,"type":typ,"error_type":type(e).__name__,"http_status":getattr(e,"code",None)}

def tcp_tls():
    result={"tcp":False,"tls":False}
    try:
        with socket.create_connection((HOST,443),timeout=12) as sock:
            result["tcp"]=True
            with ssl.create_default_context().wrap_socket(sock,server_hostname=HOST) as tls:
                result["tls"]=True;result["protocol"]=tls.version()
    except ssl.SSLCertVerificationError as e:result.update(error_type=type(e).__name__,verify_code=e.verify_code)
    except OSError as e:result.update(error_type=type(e).__name__,errno=e.errno)
    return result

def diagnose():
    # Report only whether a standard proxy applies; never print proxy URLs or credentials.
    proxies=urllib.request.getproxies()
    proxy_used=bool(proxies.get("https") or proxies.get("all")) and not urllib.request.proxy_bypass(HOST)
    dns=system_dns(HOST);control=system_dns("api.github.com")
    result={"host":HOST,"proxy_available_for_https":proxy_used,"system_dns":dns,"control_github_dns":control,"tls":tcp_tls() if dns["ok"] else {"skipped":"system DNS unresolved"},"public_dns":[]}
    if not dns["ok"]:
        for provider,endpoint in (("google","https://dns.google/resolve"),("cloudflare","https://cloudflare-dns.com/dns-query")):
            for typ in ("A","AAAA"):
                result["public_dns"].append(public_dns(provider,endpoint,typ))
    if shutil.which("curl"):
        s=subprocess.run(["curl","--version"],capture_output=True,text=True,timeout=5,check=True)
        result["curl_available"]=True;result["curl_version"]=s.stdout.splitlines()[0].split()[1]
    else:result["curl_available"]=False
    result["route_status"]="DIRECT_TLS_OK" if result["tls"].get("tls") else ("PROXY_ROUTE_REQUIRES_HTTP_TEST" if proxy_used else "DIRECT_ROUTE_UNAVAILABLE")
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument("--require-route",action="store_true");a=p.parse_args()
    result=diagnose()
    print(json.dumps(result,sort_keys=True),flush=True)
    # A proxy can resolve the provider itself; lack of direct DNS does not rule out proxy HTTP.
    return 2 if a.require_route and result["route_status"]=="DIRECT_ROUTE_UNAVAILABLE" else 0
if __name__=="__main__":raise SystemExit(main())

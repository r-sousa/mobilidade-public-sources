"""Non-HTTP control tests against official Portuguese health hosts.

No requests to BI-CSP: the existing acquisition circuit remains closed.
No proxy credentials, machine addresses, or raw exception messages are logged.
"""
import json, socket, ssl, urllib.request, hashlib, platform
HOSTS=("www.spms.min-saude.pt","transparencia.sns.gov.pt","www.ers.pt")
def test(host):
    r={"host":host,"dns":False,"tcp":False,"tls":False}
    try:
        addr=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        r.update(dns=True,ipv4=sum(x[0]==socket.AF_INET for x in set(addr)),ipv6=sum(x[0]==socket.AF_INET6 for x in set(addr)))
        with socket.create_connection((host,443),timeout=10) as s:
            r["tcp"]=True
            with ssl.create_default_context().wrap_socket(s,server_hostname=host) as t:
                r.update(tls=True,protocol=t.version(),leaf_certificate_sha256=hashlib.sha256(t.getpeercert(binary_form=True)).hexdigest())
    except OSError as e:r.update(error=type(e).__name__,errno=e.errno)
    return r
if __name__=="__main__":
    print(json.dumps({"platform":platform.system(),"python":platform.python_version(),"openssl":ssl.OPENSSL_VERSION,"https_proxy_configured":bool(urllib.request.getproxies().get("https")),"controls":[test(h) for h in HOSTS]},sort_keys=True),flush=True)

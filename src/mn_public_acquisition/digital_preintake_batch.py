"""Isolated pre-intake batch: public statistical products, private-only preservation.
Uses Mobilidade Norte's existing adapters, hashing and immutable release helpers.
No Fxx assignment, catalogue mutations, public releases, public data artifacts or secrets in output.
"""
from __future__ import annotations
import contextlib, csv, hashlib, io, json, os, re, sys, tempfile, time
from pathlib import Path
from urllib.parse import urlparse
import requests
from mn_public_acquisition.adapters import acquire, sha256, session
from mn_public_acquisition.core import fingerprint
from mn_public_acquisition.sinks import (
    API, headers, req, create_release, release_for_tag, upload_or_verify, verify_asset
)
from datetime import datetime, timezone

REPO = "r-sousa/EU-transp-weekly"
TARGET = "c43069f9bb323180c52949d2109328cde5e1508d"
EU_LICENSE = "https://ec.europa.eu/eurostat/help/copyright-notice"
INE_POLICY = "https://www.ine.pt/"
EU = ["isoc_r_broad_h","isoc_r_gov_i","isoc_r_iacc_h","isoc_r_iuse_i","isoc_r_ci_in_en2",
      "isoc_ciegi_pb22","dsb_icteg05","isoc_ciegi_rtx","isoc_r_dskl_i","isoc_ciegi_ac"]
INE = ["0011401","0011403","0011409","0014493","0014494","0014497","0014498","0014516"]
UDATA = [
 ("atendimentos-de-servicos-publicos","service-daily"),
 ("indicadores-dos-atendimentos-das-lojas-de-cidadao-anual","service-monthly"),
 ("servicos-agregados","service-annual"),
 ("metricas-de-execucao-de-servicos-publicos-digitais-prr","digital-service-initiations"),
 ("enti-indicadores-para-monitorizacao-e-avaliacao-da-implementacao-da-estrategia-nacional-de-territorios-inteligentes-1","territorial-indicators"),
 ("687052ad8c1cd0da86631b1a","official-form-indicator"),
]
OPEN_LICENSES = {"cc-by","cc-by-4.0","cc-zero","cc0","cc0-1.0","odc-by","odbl","etalab-2.0"}
def timestamp(): return datetime.now(timezone.utc).isoformat()
def safe(s): return re.sub(r"[^a-zA-Z0-9._-]+","-",str(s))[:100]
def official_url(u):
    p=urlparse(u)
    return p.scheme=="https" and bool(p.hostname) and not p.username and not p.password and not p.query and not p.fragment
def run_adapter(spec, work):
    # Existing adapter may print producer metadata (do not republish it).
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        result=acquire(spec,work)
    if not result.get("assets"): raise RuntimeError("empty")
    for x in result["assets"]:
        p=work/x["path"]
        if not p.is_file() or p.stat().st_size != int(x["bytes"]) or sha256(p)!=x["sha256"]: raise RuntimeError("checksum")
    return result
def jsonprofile(p):
    o=json.loads(p.read_text(encoding="utf-8-sig"))
    if isinstance(o,dict) and isinstance(o.get("dimension"),dict) and "value" in o:
        ids=o.get("id",[])
        dim={}
        for d in ids:
            cat=o["dimension"][d].get("category",{})
            ix=cat.get("index",{})
            keys=list(ix) if isinstance(ix,(dict,list)) else []
            dim[d]={"count":len(keys),"code_sample":keys[:12]}
            if d in ("geo","time"): dim[d]["codes"]=keys
        vals=o["value"]
        return {"format":"JSON-stat","observations_present":len(vals),"dimension_ids":ids,
          "dimensions":dim,"label":o.get("label"),"updated":o.get("updated"),"status_count":len(o.get("status",{})),
          "extension":{k:v for k,v in (o.get("extension") or {}).items() if k in ("id","lang")}}
    def find_data(x):
        if isinstance(x,dict):
            for k,v in x.items():
                if str(k).lower()=="dados" and isinstance(v,dict):
                    return v
                z=find_data(v)
                if z is not None:return z
        elif isinstance(x,list):
            for item in x:
                z=find_data(item)
                if z is not None:return z
        return None
    d=find_data(o)
    if d is not None:
        counts={str(k):len(v) for k,v in d.items() if isinstance(v,list)}
        fields=sorted({str(k) for v in d.values() if isinstance(v,list) for item in v[:1] if isinstance(item,dict) for k in item})
        geography={}
        for v in d.values():
            if isinstance(v,list):
                for item in v:
                    if isinstance(item,dict):
                        cod=item.get("geocod") or item.get("GeoCod")
                        if cod is not None: geography[str(cod)]=True
        return {"format":"INE JSON","period_counts":counts,"fields":fields,"geographic_code_count":len(geography),
                "geographic_codes_sample":list(geography)[:30]}
    return {"format":"JSON","top_level":type(o).__name__,"top_level_count":len(o) if isinstance(o,(dict,list)) else None,
            "keys":list(o)[:35] if isinstance(o,dict) else None}
def tableprofile(p,fmt):
    if fmt in ("json","json-stat/json"):return jsonprofile(p)
    if fmt=="csv":
        raw=p.read_bytes()
        for enc in ("utf-8-sig","cp1252"):
            try: txt=raw.decode(enc);break
            except UnicodeDecodeError:continue
        dialect=csv.Sniffer().sniff(txt[:8192],delimiters=";,|\t")
        r=csv.reader(io.StringIO(txt),dialect);cols=next(r);counts=0;bad=0
        if not cols or len(cols)<2: raise RuntimeError("invalid_csv")
        for row in r:
            if row:
                counts+=1
                if len(row)!=len(cols):bad+=1
        return {"format":"CSV","encoding":enc,"delimiter":dialect.delimiter,"columns":cols,"rows":counts,"irregular_rows":bad}
    if fmt=="xlsx":
        import openpyxl
        w=openpyxl.load_workbook(p,read_only=True,data_only=True)
        try:
            sheets=[]
            for s in w:
                h=next(s.iter_rows(min_row=1,max_row=1,values_only=True),())
                sheets.append({"sheet":s.title,"rows_including_header":s.max_row,"columns":s.max_column,
                               "header":[str(x) if x is not None else None for x in h]})
            return {"format":"XLSX","sheets":sheets}
        finally:w.close()
    return {"format":fmt}
def native_rows(result,work,code):
    out=[]
    for a in result["assets"]:
        p=work/a["path"]
        fmt=(a.get("format") or p.suffix[1:]).lower()
        profile=tableprofile(p,fmt)
        out.append({**a,"asset_name":safe(code)+"__"+safe(a["name"]),
                    "profile":profile,"_path":str(p)})
    return out
def europe(code,work):
    # Complete producer dataset when the API materializes it; do not silently substitute samples.
    spec={"adapter":"eurostat","parameters":{"dataset_code":code,"query":{}}}
    result=run_adapter(spec,work)
    rows=native_rows(result,work,code)
    if not rows[0]["profile"].get("observations_present"):raise RuntimeError("no_observations")
    return rows,{"product_key":"eurostat::"+code,"producer":"Eurostat","license":EU_LICENSE,
      "access":"public aggregate statistical data","scope":"complete API result; dimensions/flags preserved","validation":result["validation_result"]}
def ine(code,work):
    # Runtime resolves official Dim1 codes. Its existing limit refuses >24 periods.
    spec={"adapter":"ine_json","parameters":{"indicator":code,"spacing_seconds":2.5}}
    result=run_adapter(spec,work)
    rows=native_rows(result,work,code)
    if not any(x["profile"].get("period_counts") for x in rows):raise RuntimeError("no_native_data")
    return rows,{"product_key":"ine.pt::"+code,"producer":"Instituto Nacional de Estatística",
       "license_evidence":INE_POLICY,"access":"public aggregate official indicator API; internal-only storage; no redistribution declaration",
       "scope":"all period members resolved by existing bounded adapter, or blocked","validation":result["validation_result"]}
def udata(slug,kind,work,only_ids=None):
    base="https://dados.gov.pt/api/1/datasets/"+slug+"/"
    result=run_adapter({"adapter":"rest_json","parameters":{"url":base,"key":"metadata",
      "expected_top_level":"object"}},work)
    # Some API deployments return the dataset directly, others use data.
    m=json.loads((work/result["assets"][0]["path"]).read_text())
    if not isinstance(m,dict) or not isinstance(m.get("resources"),list):raise RuntimeError("metadata_not_dataset")
    lic=m.get("license")
    if isinstance(lic,dict):lic=lic.get("id") or lic.get("slug")
    lic=str(lic or "").lower()
    if lic not in OPEN_LICENSES:
        return [],{"product_key":"dados.gov.pt::"+str(m.get("id") or slug),"state":"HOLD_LICENSE","license":lic or None,
          "producer":(m.get("organization") or {}).get("name"),"resource_count":len(m["resources"]),"metadata_url":base}
    candidates=[]
    for a in m["resources"]:
        fmt=str(a.get("format") or "").lower().strip(".")
        u=a.get("url") or ""
        if fmt not in ("csv","xlsx","json") or not official_url(u):continue
        size=a.get("filesize")
        if not isinstance(size,int) or not 0<size<=100_000_000:continue
        name=safe(str(a.get("id") or len(candidates)))+"."+fmt
        candidates.append((a,{"url":u,"key":name,"filename":name,"format":fmt,"min_bytes":20}))
    # Prefer newest bounded editions if very many; retain explicit omitted count.
    if only_ids is not None: candidates=[t for t in candidates if str(t[0].get("id")) in only_ids]
    candidates.sort(key=lambda t:(str(t[0].get("last_modified") or t[0].get("created_at") or ""),str(t[0].get("id"))),reverse=True)
    total=len(candidates); candidates=candidates[:24]
    if not candidates:return [],{"product_key":"dados.gov.pt::"+str(m.get("id") or slug),"state":"HOLD_NO_BOUNDED_STRUCTURED_RESOURCE",
      "license":lic,"metadata_url":base,"resource_count":len(m["resources"])}
    rows=[] if only_ids is not None else native_rows(result,work,kind)
    errors=[]
    for a,item in candidates:
        try:
            r=run_adapter({"adapter":"static_http","parameters":{"assets":[item]}},work)
            got=native_rows(r,work,kind)
            # Do not preserve records with potentially identifying fields in aggregate datasets.
            for x in got:
                profile=x["profile"]
                cols=profile.get("columns",[])
                if isinstance(cols,list) and any(re.search(r"(^|[_ -])(nif|email|telefone|nome[_ -]?utente|citizen_id|person_id)([_ -]|$)",str(c),re.I) for c in cols):
                    raise RuntimeError("sensitive_column")
                x["resource_id"]=str(a.get("id") or "")
            rows+=got
        except Exception as e: errors.append({"resource_id":str(a.get("id") or ""),"state":"FAIL_VALIDATION","error_class":type(e).__name__})
        time.sleep(2.5)
    if len(rows)<(1 if only_ids is not None else 2):return [],{"product_key":"dados.gov.pt::"+str(m.get("id") or slug),"state":"FAIL_ALL_RESOURCES",
      "license":lic,"metadata_url":base,"errors":errors,"resource_count":len(m["resources"])}
    return rows,{"product_key":"dados.gov.pt::"+str(m.get("id") or slug),"producer":(m.get("organization") or {}).get("name"),
      "title":m.get("title"),"license":lic,"metadata_url":base,"resource_count":len(m["resources"]),
      "eligible_resources":total,"attempted_resources":len(candidates),"omitted_eligible_resources":total-len(candidates),
      "errors":errors,"scope":"published structured aggregate resources within size and format gate; preserve exact producer bytes"}

def catalog_metadata(slug,work):
    import xml.etree.ElementTree as ET
    from urllib.parse import parse_qsl,urlencode,urlunparse
    base="https://dados.gov.pt/api/1/datasets/"+slug+"/"
    result=run_adapter({"adapter":"rest_json","parameters":{"url":base,"key":"metadata","expected_top_level":"object"}},work)
    m=json.loads((work/result["assets"][0]["path"]).read_text())
    if not isinstance(m.get("resources"),list):raise RuntimeError("metadata_not_dataset")
    lic=m.get("license");lic=(lic.get("id") or lic.get("slug")) if isinstance(lic,dict) else lic
    # Public publisher-issued catalogue metadata, not address data, network topology or subscriber records.
    rows=native_rows(result,work,slug)
    info={"product_key":"dados.gov.pt::"+str(m.get("id") or slug),"producer":(m.get("organization") or {}).get("name"),
          "title":m.get("title"),"license":lic,"metadata_url":base,"resource_inventory":[],"state":"METADATA_VERIFIED_ONLY"}
    for i,a in enumerate(m["resources"]):
        u=str(a.get("url") or "");fmt=str(a.get("format") or "").lower()
        p=urlparse(u);qs=dict(parse_qsl(p.query))
        safe_public=p.scheme=="https" and bool(p.hostname) and not p.username and not p.password and not any(re.search("token|key|auth|signature|secret",k,re.I) for k in qs)
        item={"resource_id":a.get("id"),"format":fmt,"url":u if safe_public else None,"filesize":a.get("filesize"),"title":a.get("title"),"state":"METADATA_ONLY"}
        if safe_public and ("wms" in fmt or "wms" in u.lower()) and p.hostname and (p.hostname.endswith(".anacom.pt") or p.hostname=="anacom.pt"):
            try:
                # Coverage portrayal only: never convert WMS pixels to observations.
                q={k:v for k,v in qs.items() if k.lower() not in ("service","request","version")}
                q.update({"SERVICE":"WMS","REQUEST":"GetCapabilities"})
                endpoint=urlunparse(p._replace(query=urlencode(q),fragment=""))
                x=run_adapter({"adapter":"static_http","parameters":{"assets":[{"url":endpoint,"key":"capabilities-"+str(i),"filename":"capabilities-"+str(i)+".xml","format":"XML","min_bytes":100}]}},work)
                a0=x["assets"][0];fp=work/a0["path"];o=ET.parse(fp).getroot()
                if "capabilities" not in o.tag.lower():raise RuntimeError("not_capabilities")
                layer_count=sum(1 for elem in o.iter() if elem.tag.split("}")[-1]=="Layer")
                if layer_count<1:raise RuntimeError("empty_capabilities")
                rows.append({**a0,"asset_name":safe(slug)+"__wms-"+str(i)+".xml","profile":{"format":"WMS capabilities XML","layer_count":layer_count,
                    "service_version":o.attrib.get("version")},"_path":str(fp)})
                item.update({"state":"WMS_CAPABILITIES_PASS_NOT_ANALYTIC_DATA","layer_count":layer_count,"getcapabilities":endpoint})
            except Exception as e:item.update({"state":"WMS_CAPABILITIES_FAIL","error_class":type(e).__name__})
        info["resource_inventory"].append(item)
    return rows,info

def eubook(code,url,work):
    import zipfile
    # Exact download links from the Commission release pages, private internal preservation only.
    x=run_adapter({"adapter":"static_http","parameters":{"assets":[{"key":code,"url":url,"filename":code+".bin","format":"binary","min_bytes":100}]}},work)
    a=x["assets"][0];p=work/a["path"]
    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            if z.testzip() is not None:raise RuntimeError("zip_corrupt")
            members=z.namelist()
        if "[Content_Types].xml" in members and "xl/workbook.xml" in members:
            # use renamed file for openpyxl type detection
            target=p.with_suffix(".xlsx");p.rename(target);p=target
            profile=tableprofile(p,"xlsx");ext="xlsx"
        elif any(n.lower().endswith((".csv",".xlsx",".tsv",".json")) for n in members):
            profile={"format":"ZIP","member_count":len(members),"members":members[:100],"archive_integrity":"PASS"};ext="zip"
        else:raise RuntimeError("zip_no_structured_data")
    else:
        if p.read_bytes()[:8].startswith((b"%PDF",b"<!DOCTYPE",b"<html")):raise RuntimeError("not_data")
        profile=tableprofile(p,"csv");ext="csv"
        if not profile.get("rows"):raise RuntimeError("empty")
    r={**a,"name":code+"."+ext,"asset_name":code+"."+ext,"profile":profile,"format":ext.upper(),"_path":str(p)}
    return [r],{"product_key":"ec-dgconnect::"+code,"producer":"European Commission DG CONNECT",
        "source_url":url,"rights":"Commission-public download; internal preservation only; check study-specific third-party reuse terms before redistribution",
        "scope":"complete published workbook/archive; no inference of regionality beyond source sheets","validation":"PASS_NATIVE_STRUCTURED_DOWNLOAD"}


def probe_receipt(code,work,receipt):
    p=work/"probe-receipt.json";p.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n")
    return [{"path":p.name,"name":p.name,"sha256":sha256(p),"bytes":p.stat().st_size,"format":"JSON",
             "source_url":receipt["url"],"role":"technical_metadata","asset_name":safe(code)+"__probe.json",
             "profile":{"format":"JSON","technical_receipt":True},"_path":str(p)}],{
        "product_key":"preflight::"+code,"state":receipt["state"],"url":receipt["url"],"scope":"technical evidence only; no source payload retained"}
def pdf_probe(code,url,work):
    # Public aggregate reports; validate format and identify table-bearing pages without publishing report bytes.
    from pypdf import PdfReader
    rec={"url":url,"candidate":code,"tested_at":timestamp(),"state":"PDF_PROBE_FAILED"}
    try:
        x=run_adapter({"adapter":"static_http","parameters":{"assets":[{"url":url,"key":code,"filename":"report.pdf","format":"binary","min_bytes":100}]}},work)
        a=x["assets"][0];p=work/a["path"]
        if p.read_bytes()[:4]!=b"%PDF":raise RuntimeError("not_pdf")
        pdf=PdfReader(p); pages=[];table=[]
        for i,page in enumerate(pdf.pages):
            t=page.extract_text() or ""
            if t.strip():pages.append(i+1)
            if re.search(r"\b(Tabela|Quadro|Table|Anexo|Annex)\s+\d+",t,re.I):table.append(i+1)
        rec.update({"state":"PDF_TABLE_ROUTE_UNVALIDATED" if table else "PDF_TEXT_ONLY_UNVALIDATED","pages":len(pdf.pages),
             "text_pages":len(pages),"table_label_pages":table,"raw_bytes":a["bytes"],"source_sha256":a["sha256"],
             "limitation":"Page labels are not extracted data or proof of complete tables; full source report not deposited."})
    except Exception as e:rec["error_class"]=type(e).__name__
    return probe_receipt(code,work,rec)
def web_probe(code,url,work):
    from html.parser import HTMLParser
    from urllib.parse import urljoin,parse_qsl
    class Anchor(HTMLParser):
        def __init__(self):super().__init__();self.links=[];self.href=None;self.buf=[]
        def handle_starttag(self,tag,attrs):
            if tag=="a":self.href=dict(attrs).get("href");self.buf=[]
        def handle_data(self,data):
            if self.href:self.buf.append(data)
        def handle_endtag(self,tag):
            if tag=="a" and self.href:
                self.links.append((self.href," ".join(self.buf).strip()));self.href=None;self.buf=[]
    rec={"url":url,"candidate":code,"tested_at":timestamp(),"state":"WEB_ROUTE_FAILED"}
    try:
        se=session(read_retries=0);response=se.get(url,timeout=60)
        response.raise_for_status()
        p=Anchor();p.feed(response.text)
        good=[];origin=urlparse(response.url).hostname
        for href,label in p.links:
            dst=urljoin(response.url,href);u=urlparse(dst)
            if u.scheme!="https" or not u.hostname or any(re.search("token|key|auth|signature|secret",k,re.I) for k,v in parse_qsl(u.query)):continue
            if re.search(r"csv|xlsx|dados.abertos|open.data|download|export|api|swagger|indicador|estat.stica|dataset|relat.rio",label+" "+href,re.I):
                if u.hostname==origin or u.hostname.endswith((".gov.pt",".anacom.pt",".europa.eu",".ine.pt")):
                    good.append({"url":dst,"label":label[:140]})
        rec.update({"state":"PUBLIC_PAGE_LINKS_VERIFIED_ONLY","http_status":response.status_code,"content_type":response.headers.get("Content-Type"),
          "link_count":len(p.links),"candidate_links":list({x["url"]:x for x in good}.values())[:75],
          "limitation":"Links and documentation only; no login, no private or unpublished API, no inference of machine data."})
    except Exception as e:rec["error_class"]=type(e).__name__
    return probe_receipt(code,work,rec)

def copy_private_manifests():
    # Verified private release assets to isolated private control branch, not the catalogue branch.
    import base64
    token=os.environ.get("MN_PRIVATE_SINK_TOKEN","")
    if not token or req("GET",f"{API}/repos/{REPO}",token).json().get("private") is not True:raise RuntimeError("private_sink_unavailable")
    branch=os.environ["GITHUB_REF_NAME"]
    if branch!="mn-preintake-digital-20261221":raise RuntimeError("wrong_branch")
    rels=req("GET",f"{API}/repos/{REPO}/releases?per_page=100",token).json()
    for rel in rels:
        if not rel["tag_name"].startswith("mn-preintake-digital-"):continue
        assets=req("GET",f"{API}/repos/{REPO}/releases/{rel['id']}/assets?per_page=100",token).json()
        a=next((x for x in assets if x["name"]=="batch-manifest.json"),None)
        if not a:continue
        rsp=req("GET",f"{API}/repos/{REPO}/releases/assets/{a['id']}",token,headers={"Accept":"application/octet-stream"})
        raw=rsp.content; obj=json.loads(raw); digest=hashlib.sha256(raw).hexdigest()
        if not obj.get("tag")==rel["tag_name"] or a.get("digest") and a["digest"]!="sha256:"+digest:raise RuntimeError("manifest_readback_mismatch")
        path="statistics/assessments/digital-preintake-20261221/receipts/"+safe(rel["tag_name"])+".json"
        url=f"{API}/repos/{REPO}/contents/{path}"
        g=requests.get(url,params={"ref":branch},headers=headers(token),timeout=90)
        if g.status_code==200:
            if base64.b64decode(g.json()["content"])!=raw:raise RuntimeError("immutable_conflict")
        elif g.status_code==404:
            req("PUT",url,token,json={"message":"Preserve verified private pre-intake batch manifest","branch":branch,"content":base64.b64encode(raw).decode()})
        else:raise RuntimeError("manifest_read_failed")
        back=req("GET",url,token,params={"ref":branch}).json()
        if base64.b64decode(back["content"])!=raw:raise RuntimeError("branch_readback_failed")
        print("PRIVATE_MANIFEST_READBACK_PASS "+rel["tag_name"],flush=True)

def main(batch):
    token=os.environ.get("MN_PRIVATE_SINK_TOKEN","")
    # Fail closed for all external writes. Continue safe in-memory acquisition without preservation if sink is unavailable.
    sink=False
    if token:
        try: sink=req("GET",f"{API}/repos/{REPO}",token).json().get("private") is True
        except Exception: sink=False
    if not sink:print("PRIVATE_SINK_UNAVAILABLE; no repository write will be attempted",flush=True)
    if batch=="readback":return copy_private_manifests()
    selections=([(s,lambda w,s=s,k=k,ids=ids:udata(s,k,w,only_ids=ids)) for s,k,ids in [("atendimentos-de-servicos-publicos","service-daily",{"0921d638-e6a1-428a-81fd-9087e048918d","ae3839d1-cf87-45ec-b06b-192fa6d1c867"}),("indicadores-dos-atendimentos-das-lojas-de-cidadao-anual","service-monthly",{"46740a54-e0de-47f5-aa41-17ed713513c4"}),("servicos-agregados","service-annual",{"4f449e93-7d64-40ae-83b0-49afba4a2c33"})]] if batch=="udata-service-retry" else
                [(c,lambda w,c=c:europe(c,w)) for c in EU] if batch=="eurostat" else
                [(c,lambda w,c=c:ine(c,w)) for c in (INE if batch=="ine" else ["0007949","0012749","0012670","0012712"])] if batch in ("ine","ine-extra") else
                [(s,lambda w,s=s,k=k:udata(s,k,w)) for s,k in (UDATA[:3] if batch=="udata-services" else UDATA[3:])] if batch in ("udata-services","udata-territory") else
                [("enti-delimitation",lambda w:udata("enti-delimitacao-das-regioes-de-portugal-para-apoio-a-interpretacao-dos-indicadores-de-monitorizacao-da-estrategia-nacional-de-territorios-inteligentes","enti-delimitation",w))] if batch=="crosswalk" else 
                [(s,lambda w,s=s:catalog_metadata(s,w)) for s in ["cobertura-da-rede-fixa-de-comunicacoes-eletronicas","cobertura-da-rede-movel-de-comunicacoes-eletronicas","cobertura-de-servicos-de-acesso-a-internet-por-satelite","areas-ardidas-desde-1975"]] if batch=="geo-metadata" else
                [(c,lambda w,c=c,u=u:pdf_probe(c,u,w)) for c,u in [
 ("anacom-rav-2025q4","https://www.anacom.pt/streaming/RAV4T2025.pdf?contentId=1828525&field=ATTACHED_FILE"),
 ("anacom-rav-2026q1","https://stat.anacom.pt/_api/cr8db_stat_staticreports(67793ce1-2786-ef11-ac21-002248a2e6c8)/cr8db_filept/$value"),
 ("anacom-fixed-2026q1","https://stat.anacom.pt/_api/cr8db_stat_staticreports(cc2bd9a9-2786-ef11-ac21-002248a2e6c8)/cr8db_filept/$value"),
 ("anacom-prices-2026-06","https://stat.anacom.pt/_api/cr8db_stat_staticreports(31a17f78-2886-ef11-ac21-002248a2e6c8)/cr8db_filept/$value"),
 ("anacom-consumer-2025","https://www.anacom.pt/streaming/Oconsumidordecomunicacoeseletronicas2025.pdf?contentId=1828502&field=ATTACHED_FILE"),
 ("anacom-5g-2025q1","https://www.anacom.pt/streaming/Desenvolvimento5G1T2025.pdf?contentId=1813004&field=ATTACHED_FILE"),
 ("anacom-open-internet-2025","https://www.anacom.pt/streaming/RelatorioInternetAberta2024_2025.pdf?contentId=1812412&field=ATTACHED_FILE"),
 ("anacom-security-2024","https://anacom.pt/streaming/Relatorio_Notificacoes_2024.pdf?contentId=1808048&field=ATTACHED_FILE"),
 ("enisa-security-2024","https://www.enisa.europa.eu/sites/default/files/2025-07/ENISA_Telecom_Security_Incidents_2024_en_1.pdf"),
 ("ipic-2025","https://unu.edu/sites/default/files/2026-12/Ipic2025_FINALparaPUB-19.04.2026.pdf")
 ]] if batch=="pdf-probes" else
 [(c,lambda w,c=c,u=u:web_probe(c,u,w)) for c,u in [
 ("stat-anacom","https://stat.anacom.pt/pt-PT/"),
 ("netmede","https://netmede.pt/"),
 ("anacom-qoe","https://www.anacom.pt/render.jsp?categoryId=427123"),
 ("anacom-5g","https://www.anacom.pt/render.jsp?categoryId=436771"),
 ("desi","https://digital-decade-desi.digital-strategy.ec.europa.eu/datasets/desi/metadata"),
 ("cusp-doc","https://guias.mosaico.gov.pt/plataformas-comuns-da-administracao-publica/catalogo-unico-de-servicos-publicos-cusp/quais-os-pre-requisitos-tecnicos-de-adesao"),
 ("opl","https://territoriosinteligentes.gov.pt/comunidade/projetos/observatorio-do-poder-local-opl"),
 ("identi-digital","https://digital.gov.pt/pt/servicos-publicos-digitais/identidade-digital"),
 ("icnf-fire","https://www.icnf.pt/florestas/gfr/gfrgestaoinformacao/dfciinformacaocartografica"),
 ("ipma-fwi","https://www.ipma.pt/pt/riscoincendio/fwi/")
 ]] if batch=="web-probes" else
 [(c,lambda w,c=c,u=u:eubook(c,u,w)) for c,u in [
                    ("connectivity-2025-full","https://ec.europa.eu/newsroom/dae/redirection/document/129761"),
                    ("connectivity-2025-kpis","https://ec.europa.eu/newsroom/dae/redirection/document/129743"),
                    ("egovernment-benchmark-2026-results","https://ec.europa.eu/newsroom/dae/redirection/document/129575"),
                    ("egovernment-benchmark-2026-machine-readable","https://ec.europa.eu/newsroom/dae/redirection/document/129574")]])
    results=[]; records=[]
    with tempfile.TemporaryDirectory(prefix="mn-preintake-") as root:
        base=Path(root)
        for i,(c,fn) in enumerate(selections):
            w=base/safe(c);w.mkdir()
            try:
                rows,info=fn(w)
                state=info.get("state","ACQUIRED_VALIDATED") if rows else info.get("state","HOLD")
                results.append({"candidate":c,"state":state,"metadata":info,"asset_count":len(rows)})
                records.extend([{**r,"candidate":c} for r in rows])
                print(f"{c}: {state} assets={len(rows)}",flush=True)
            except Exception as e:
                results.append({"candidate":c,"state":"FAIL_VALIDATION","error_class":type(e).__name__})
                print(f"{c}: FAIL_VALIDATION {type(e).__name__}",flush=True)
            time.sleep(2.5)
        if not records or not sink:
            print(f"BATCH {batch} acquired={sum(x['state']=='ACQUIRED_VALIDATED' for x in results)} preserved=0",flush=True)
            return
        names=[r["asset_name"] for r in records]
        if len(set(names))!=len(names): raise RuntimeError("duplicate_asset_names")
        sign=[{"name":r["asset_name"],"sha256":r["sha256"],"bytes":r["bytes"]} for r in sorted(records,key=lambda r:r["asset_name"])]
        sig=hashlib.sha256(json.dumps(sign,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        tag=f"mn-preintake-digital-{batch}-{sig[:20]}"
        rel=create_release(REPO,tag,token,target=TARGET,name=f"MN pre-intake digital statistical products — {batch}",
                           body="Private source-native preservation only; no Fxx, catalogue acceptance, publication or production pipeline change.")
        uploaded=[]
        for r in records:
            a=upload_or_verify(REPO,rel,Path(r["_path"]),r["asset_name"],token,r["sha256"],r["bytes"])
            uploaded.append({**{k:v for k,v in r.items() if k!="_path"},"asset_id":a["id"],"release_asset":a["name"],
                             "readback_sha256_verified":True})
        manifest={"schema":"mn-preintake-private-batch-v1","batch":batch,"state":"ACQUIRED_VALIDATED_PRIVATE_ASSETS_READBACK_PASS",
         "repository":REPO,"target_commit":TARGET,"release_id":rel["id"],"tag":tag,"source_assets_signature":sig,
         "started_or_verified_at":timestamp(),"acquisition_code_commit":os.environ.get("GITHUB_SHA"),
         "workflow_run_id":os.environ.get("GITHUB_RUN_ID"),"workflow_run_attempt":os.environ.get("GITHUB_RUN_ATTEMPT"),
         "request_id":f"preintake-digital-{batch}-{os.environ.get('GITHUB_RUN_ID')}",
         "results":results,"assets":uploaded,"canonical_mutation":False,"public_redistribution":False}
        existing=req("GET",f"{API}/repos/{REPO}/releases/{rel['id']}/assets?per_page=100",token).json()
        prior=next((x for x in existing if x["name"]=="batch-manifest.json"),None)
        if prior:
            got=req("GET",f"{API}/repos/{REPO}/releases/assets/{prior['id']}",token,headers={"Accept":"application/octet-stream"}).json()
            if got.get("source_assets_signature")!=sig:raise RuntimeError("manifest_conflict")
        else:
            p=base/"batch-manifest.json";p.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
            upload_or_verify(REPO,rel,p,p.name,token,sha256(p),p.stat().st_size)
        print(f"BATCH {batch}: RELEASED_PRIVATE tag={tag} assets={len(records)} verified_manifest=1",flush=True)
if __name__=="__main__":
    if len(sys.argv)!=2 or sys.argv[1] not in ("eurostat","ine","udata-services","udata-territory","geo-metadata","crosswalk","eu-workbooks","readback","ine-extra","pdf-probes","web-probes","udata-service-retry"):raise SystemExit("select one named batch")
    try: main(sys.argv[1])
    except Exception as e:
        print("BATCH FAILED: "+type(e).__name__,flush=True)
        raise SystemExit(1)

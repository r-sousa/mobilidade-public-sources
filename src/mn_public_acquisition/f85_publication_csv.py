"""F85 final bounded documentation QA: exact published CSV alternative and preserved PDF."""
import csv,io,json,os,re,subprocess,unicodedata,zipfile,hashlib
import requests
from mn_public_acquisition.digital_icnf_historical import preserve, req, API, REPO
from mn_public_acquisition.digital_resistance_recovery import write_asset
URL="https://www.ine.pt/ngt_server/attachfileu.jsp?look_parentBoui=673105674&att_display=n&att_download=y"
DISCOVERY="https://www.ine.pt/xportal/xmain?xpid=INE&xpgid=ine_publicacoes&PUBLICACOESpub_boui=439486878&PUBLICACOESmodo=2"
PDF_ID=925085673
PDF_SHA="2be8a83213206d305d35881a7e68ba018083f3e56958f19e30c5a0985ef42960"
def norm(x):return " ".join("".join(c for c in unicodedata.normalize("NFKD",str(x).lower()) if not unicodedata.combining(c)).split())
def js(x):return (json.dumps(x,ensure_ascii=False,indent=2,default=str)+"\n").encode()
def run(work):
    a=[];p={"state":"HOLD","object":"C04 / F85","edition":"2022/2023","scope":"Existing preserved methodological PDF and exact public aggregate CSV equivalent advertised by INE. No indicator request, transport query, XLSX retry or individual records.","source_url":URL,"official_discovery_url":DISCOVERY,"denominator":"NOT_VALIDATED_NO_AFFORDABILITY_RATIO"}
    def add(name,b,u,role,profile,fmt="JSON"):
        a.append(write_asset(work,name,b,u,fmt,role,profile))
    try:
        # Only the already preserved private PDF; verify content hash, never fetch again from producer.
        pdf=req("GET",f"{API}/repos/{REPO}/releases/assets/{PDF_ID}",os.environ["MN_PRIVATE_SINK_TOKEN"],headers={"Accept":"application/octet-stream"}).content
        assert hashlib.sha256(pdf).hexdigest()==PDF_SHA
        q=work/"inspection.pdf";q.write_bytes(pdf)
        txt=subprocess.run(["pdftotext","-layout",str(q),"-"],capture_output=True,timeout=45,check=True).stdout.decode(errors="replace")
        match=[]
        for i,page in enumerate(txt.split("\f"),1):
            lines=page.splitlines();nn=norm(page)
            if not any(w in nn for w in ("informacao e comunicacao","telecomunicac","coeficiente de variacao","rendimento medio","rendimento anual")): continue
            hits=[]
            for j,line in enumerate(lines):
                n=norm(line)
                if any(w in n for w in ("informacao e comunicacao","telecomunicac","coeficiente de variacao","rendimento medio","rendimento anual")):
                    hits.append({"line":j+1,"text":line.strip()[:500],"context_before":lines[max(0,j-2):j],"context_after":lines[j+1:j+3]})
            if hits:
                match.append({"pdf_page":i,"has_norte":"norte" in nn,"first_lines":[l.strip() for l in lines[:12]],"hits":hits[:12]})
        p["pdf_qa"]={"asset_id":PDF_ID,"sha256":PDF_SHA,"pages":len(txt.split("\f"))-1,"matching_pages":match}
        add("F85-preserved-PDF-qualification.json",js(p["pdf_qa"]),DISCOVERY,"derived_structural_qa_only",{"matching_pages":len(match),"source_pdf_verified":True})
    except Exception as e:p["pdf_qa_error"]=type(e).__name__+":"+str(e)[:250]
    try:
        with requests.get(URL,headers={"User-Agent":"MobilidadeNorte-public-statistics/1.0","Accept":"*/*"},timeout=(12,45),allow_redirects=False,stream=True) as r:
            p.update(http_status=r.status_code,content_type=r.headers.get("Content-Type"));r.raise_for_status();assert r.status_code==200
            chunks=[];size=0
            for b in r.iter_content(65536):
                size+=len(b);assert size<=10_000_000;chunks.append(b)
        raw=b"".join(chunks);assert raw.startswith(b"PK")
        profiles=[];matched=[]
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            files=[x for x in z.infolist() if not x.is_dir()]
            assert 0<len(files)<=100 and sum(x.file_size for x in files)<=25_000_000
            assert all(x.filename.lower().endswith((".csv",".txt")) for x in files),"unexpected archive contents"
            for f in files:
                bb=z.read(f)
                try: tt=bb.decode("utf-8-sig")
                except UnicodeDecodeError:tt=bb.decode("cp1252")
                try: dialect=csv.Sniffer().sniff(tt[:10000],delimiters=";,\t")
                except csv.Error:dialect=csv.excel;dialect.delimiter=";"
                rows=csv.reader(io.StringIO(tt),dialect);heads=[];region=[];comm=[];income=[];cv=[];count=0
                for i,row in enumerate(rows,1):
                    count=i; n=norm(" ".join(row));item={"row":i,"cells":row}
                    if i<=16:heads.append(item)
                    if re.search(r"\bnorte\b",n):region.append(item)
                    if "comunica" in n or "telecom" in n:comm.append(item)
                    if "rendimento" in n or "recursos monetarios" in n:income.append(item)
                    if "coeficiente de variacao" in n or "coeficientes de variacao" in n:cv.append(item)
                zsum={"file":f.filename,"rows":count,"norte_hits":len(region),"communication_hits":len(comm),"income_hits":len(income),"cv_hits":len(cv)}
                profiles.append(zsum)
                if comm or income or region and cv:matched.append({**zsum,"headers":heads,"norte_rows":region[:12],"communication_rows":comm[:30],"income_rows":income[:15],"cv_rows":cv[:8]})
        p["csv_profiles"]=profiles;p["csv_matches"]=matched
        assert any(z["communication_hits"] for z in profiles),"no communication-related rows"
        add("IDEF-2022-2023-official-tables-csv.zip",raw,URL,"official_aggregate_tables_and_cv",{"files":len(profiles),"communication_files":[z["file"] for z in profiles if z["communication_hits"]],"income_files":[z["file"] for z in profiles if z["income_hits"]]},"ZIP")
        add("F85-official-CSV-structure.json",js({"profiles":profiles,"matches":matched}),URL,"derived_structural_qa_only",{"files":len(profiles),"matched":len(matched)})
        p["state"]="ACQUIRED_VALIDATED_OFFICIAL_TABLES"
    except Exception as e:p["csv_error"]=type(e).__name__+":"+str(e)[:250]
    if p["state"]=="HOLD" and p.get("pdf_qa"):p["state"]="PRESERVED_PDF_QA_ONLY_CSV_HOLD"
    add("F85-final-documentation-qa-receipt.json",js(p),DISCOVERY,"technical_receipt",{"state":p["state"]})
    return a,p
if __name__=="__main__":preserve("f85-publication-csv-20261223",run)

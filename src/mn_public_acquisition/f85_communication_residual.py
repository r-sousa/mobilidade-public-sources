"""CP-TDR339-010 / F85: one bounded household survey edition, private preservation only."""
import io, json, os, re, sys, time, unicodedata, subprocess, hashlib
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit
import requests
from bs4 import BeautifulSoup
from openpyxl import load_workbook
from mn_public_acquisition import ine_partitioned as ip
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import write_asset

BASE=ip.BASE; CODE="0013516"; PUB="https://www.ine.pt/xurl/pub/439486878"
def norm(x):return " ".join("".join(c for c in unicodedata.normalize("NFKD",str(x).lower()) if not unicodedata.combining(c)).split())
def label(x):return str(x.get("categ_dsg") or x.get("Designacao") or x.get("Descricao") or x.get("label") or "")
def js(x):return (json.dumps(x,ensure_ascii=False,indent=2,default=str)+"\n").encode()
def run(work):
    s=requests.Session(); s.headers.update({"User-Agent":ip.UA,"Accept":"*/*"}); assets=[]; attempts=[]; last=0
    info={"state":"HOLD","object":"C04 / AMP-005 / F85","indicator":CODE,"edition":"2022/2023","scope":"Norte NUTS 2013, total TUA, official aggregate; communications division and any explicitly available telecommunications subcategory. No transport query. No personal data.","publication":PUB,"denominator":"NOT_VALIDATED_NO_AFFORDABILITY_RATIO","canonical_promotion":False}
    def get(url,limit=20_000_000):
        nonlocal last
        for retry in range(2):
            time.sleep(max(0,2.5-(time.monotonic()-last)));last=time.monotonic()
            t={"url":url,"attempt":retry+1};attempts.append(t)
            try:
                # Official INE locations only; no cross-domain redirects or authentication.
                u=url
                for hop in range(4):
                    p=urlsplit(u)
                    if p.scheme!="https" or p.hostname not in ("www.ine.pt","ine.pt"):raise ValueError("unapproved official host")
                    r=s.get(u,timeout=(12,35),allow_redirects=False,stream=True)
                    if r.is_redirect:
                        u=urljoin(u,r.headers["Location"]);r.close();continue
                    break
                else:raise ValueError("redirect limit")
                with r:
                    t.update(http_status=r.status_code,final_url=u,content_type=r.headers.get("Content-Type"))
                    if r.status_code!=200:
                        if r.status_code in (429,503) and retry==0:
                            a=r.headers.get("Retry-After","15")
                            if a.isdigit() and int(a)<=60:time.sleep(max(15,int(a)));continue
                        return None,t
                    b=bytearray()
                    for chunk in r.iter_content(65536):
                        b.extend(chunk)
                        if len(b)>limit:raise ValueError("size limit")
                    t.update(bytes=len(b),sha256=hashlib.sha256(b).hexdigest())
                    return bytes(b),t
            except Exception as e:
                t.update(error=type(e).__name__+":"+str(e)[:160])
                if isinstance(e,requests.RequestException) and retry==0:time.sleep(15);continue
                return None,t
        return None,t
    def add(name,b,url,role,profile,fmt="JSON"):
        assets.append(write_asset(work,name,b,url,fmt,role,profile))
    mu=BASE+"/pindicaMeta.jsp?"+urlencode({"varcd":CODE,"lang":"PT"})
    b,t=get(mu); info["metadata_attempt"]=t
    if b:
        try:
            meta=json.loads(b);dims=ip._dimensions(meta);ps=ip._period_labels(meta);ml=ip._member_label_map(meta)
            members={d:{k:label(v) for k,v in ip._dimension_items(meta,int(d[3:])).items()} for d in dims}
            info["native_members"]=members
            assert set(dims)=={"Dim1","Dim2","Dim3","Dim4"}, "unexpected dimension structure"
            assert "7A2023_4" in dims["Dim1"] and "2023" in ps.get("7A2023_4",""),"edition not confirmed"
            assert members["Dim2"].get("11") and norm(members["Dim2"]["11"])=="norte","Norte 11 not confirmed"
            totals=[k for k,v in members["Dim4"].items() if norm(v) in ("total","total de areas urbanas","total das areas urbanas")]
            assert len(totals)==1,"total typology not uniquely verified"
            categories=[k for k,v in members["Dim3"].items() if ("comunica" in norm(v) or "telecom" in norm(v)) and "transporte" not in norm(v)]
            info["selected_categories"]={k:members["Dim3"][k] for k in categories}
            assert 0<len(categories)<=8,"no bounded communication category"
            fields={k:v for k,v in ip._record(meta).items() if k not in ("Dimensoes","dimensoes") and isinstance(v,(str,int,float))}
            info["metadata_fields"]=fields
            add(CODE+"-metadata.json",b,mu,"source_native_metadata",{"indicator":CODE,"dimension_members":members,"fields":fields})
            observed=[]
            for category in categories:
                selection={"Dim1":["7A2023_4"],"Dim2":["11"],"Dim3":[category],"Dim4":totals}
                params={"op":"2","varcd":CODE,"lang":"PT",**{k:v[0] for k,v in selection.items()}}
                u=BASE+"/pindica.jsp?"+urlencode(params); body,test=get(u)
                if body is None:continue
                try:
                    obj=json.loads(body);raw=ip._flatten(obj);rows,coords=ip._validate_rows(raw,selection,ps,ml)
                    assert len(rows)==1 and len(raw)==1 and all(set(coords[k])==set(v) for k,v in selection.items())
                    source_row=rows[0];record=ip._record(obj)
                    row={"selection":selection,"labels":{"period":ps.get("7A2023_4"),"geo":"Norte","category":members["Dim3"][category],"typology":members["Dim4"][totals[0]]},"native_unit":"EUR/household/year per indicator title","native_row":source_row,"response_header":{k:v for k,v in record.items() if k!="Dados"}}
                    observed.append(row)
                    add(CODE+"-norte-communication-"+re.sub(r"[^A-Za-z0-9_-]","_",category)+".json",body,u,"source_native_exact_aggregate",{"selection":selection,"confirmed_coordinates":coords,"rows":1,"classification_label":members["Dim3"][category]})
                except Exception as e:test["validation_error"]=type(e).__name__+":"+str(e)[:200]
            info["observations"]=observed
            if observed:
                info["state"]="ACQUIRED_VALIDATED" if len(observed)==len(categories) else "ACQUIRED_VALIDATED_PARTIAL"
                add("F85-communication-exact-rows.json",js(observed),mu,"derived_exact_source_rows",{"rows":len(observed),"no_imputation":True,"not_affordability":True})
        except Exception as e:info["validation_error"]=type(e).__name__+":"+str(e)[:250]
    # Official publication discovery only; accept links clearly labeled as the edition PDF or table workbook.
    # Do not acquire another transport query or individual observations. Documents remain private.
    pub,pt=get(PUB,4_000_000); info["publication_attempt"]=pt
    if pub:
        soup=BeautifulSoup(pub,"html.parser")
        links=[];seen=set()
        for a in soup.find_all("a",href=True):
            href=a["href"];u=urljoin(pt["final_url"],href)
            if urlsplit(u).scheme!="https" or urlsplit(u).hostname not in ("ine.pt","www.ine.pt"):continue
            txt=" ".join([a.get_text(" ",strip=True),str(a.get("title",""))]+[str(i.get("alt",""))+" "+str(i.get("title","")) for i in a.find_all("img")])
            n=norm(txt);u0=norm(u)
            kind="pdf" if ("idef_20222023" in n or "idef_20222023.pdf" in u0 or ("pdf" in n and ("896" in n or "publicacao" in n))) else "xlsx" if ("xlsx" in n or ".xlsx" in u0) and ("932" in n or "excel" in n or "quadros" in n) else None
            if kind and u not in seen:seen.add(u);links.append({"kind":kind,"label":txt,"url":u})
        info["official_publication_links"]=links
        for kind in ("pdf","xlsx"):
            candidates=[a for a in links if a["kind"]==kind]
            if len(candidates)!=1:continue
            l=candidates[0];doc,dt=get(l["url"]); 
            if not doc:continue
            try:
                if kind=="pdf":
                    assert doc.startswith(b"%PDF-")
                    path=work/"publication-inspection.pdf";path.write_bytes(doc)
                    out=subprocess.run(["pdftotext","-layout",str(path),"-"],capture_output=True,timeout=45,check=True).stdout.decode(errors="replace")
                    nn=norm(out);assert "despesas das familias" in nn and "2022" in nn and "2023" in nn
                    add("IDEF-2022-2023-publication.pdf",doc,l["url"],"official_survey_methodology_and_aggregates",{"edition":"2022/2023","text_extraction_validated":True,"contains_methodology":("metodolog" in nn),"contains_coefficient_variation":("coeficiente" in nn and "variacao" in nn)},"PDF")
                else:
                    wb=load_workbook(io.BytesIO(doc),read_only=True,data_only=True)
                    profiles=[]; candidates_income=[];candidates_com=[]
                    for sh in wb:
                        nrow=0; relevant=[]
                        for i,row in enumerate(sh.iter_rows(values_only=True),1):
                            nrow+=1;vals=[str(x) for x in row if x is not None];n=norm(" ".join(vals))
                            if any(w in n for w in ("comunica","telecom","coeficiente de variacao","rendimento","norte")) and len(relevant)<30:relevant.append({"row":i,"values":vals[:30]})
                        joined=norm(" ".join(" ".join(x["values"]) for x in relevant))
                        if "rendimento" in joined:candidates_income.append(sh.title)
                        if "comunica" in joined or "telecom" in joined:candidates_com.append(sh.title)
                        profiles.append({"sheet":sh.title,"rows":nrow,"relevant_samples":relevant})
                    wb.close()
                    info["workbook_review"]={"sheets":profiles,"income_candidate_sheets":candidates_income,"communication_candidate_sheets":candidates_com}
                    # Preserve producer aggregate tables only when materiality is seen.
                    if candidates_com:
                        add("IDEF-2022-2023-official-tables.xlsx",doc,l["url"],"official_aggregate_tables_and_cv",{"sheets":len(profiles),"communication_candidate_sheets":candidates_com,"income_candidate_sheets":candidates_income},"XLSX")
            except Exception as e:dt["validation_error"]=type(e).__name__+":"+str(e)[:200]
    info["attempts"]=attempts
    info["rights"]={"D1_D8":"Preservation and internal qualification only; prior F85 source rights lineage retained; no automatic intake, publication, redistribution or derived affordability.","indicator_license":"CC BY 4.0 evidence in existing F85 manifest only for exact 0013516; separate documentation rights preserved as pending review."}
    add("F85-residual-receipt.json",js(info),mu,"technical_receipt",{"state":info["state"],"attempts":len(attempts)})
    return assets,info
if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="readback":
        from mn_public_acquisition.digital_preintake_batch import copy_private_manifests
        copy_private_manifests()
    else:preserve("f85-communication-residual-20261223",run)

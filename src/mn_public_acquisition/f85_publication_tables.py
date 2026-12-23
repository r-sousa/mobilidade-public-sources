"""F85 IDEF official aggregate workbook only: published URL discovered and verified in prior receipt."""
import io,json,sys,time,unicodedata,re,hashlib
import requests
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import write_asset
URL="https://www.ine.pt/ngt_server/attachfileu.jsp?look_parentBoui=673105596&att_display=n&att_download=y"
DISCOVERY="https://www.ine.pt/xportal/xmain?xpid=INE&xpgid=ine_publicacoes&PUBLICACOESpub_boui=439486878&PUBLICACOESmodo=2"
def norm(x):return " ".join("".join(c for c in unicodedata.normalize("NFKD",str(x).lower()) if not unicodedata.combining(c)).split())
def js(x):return (json.dumps(x,ensure_ascii=False,indent=2,default=str)+"\n").encode()
def run(work):
    a=[];p={"state":"HOLD","object":"C04 / AMP-005 / F85","edition":"2022/2023","scope":"Official aggregate workbook; no source indicator, PDF, transport query or individual record reacquisition.","source_url":URL,"official_discovery_url":DISCOVERY,"previous_receipt":"mn-preintake-digital-resistance-f85-publication-documentation-20261223-60f3bee17cf67d6deb85","denominator":"NOT_VALIDATED_NO_AFFORDABILITY_RATIO"}
    def add(name,b,role,profile,fmt="JSON"):
        a.append(write_asset(work,name,b,URL,fmt,role,profile))
    try:
        # Exact official HTTPS attachment, no alternate location or redirect.
        with requests.get(URL,headers={"User-Agent":"MobilidadeNorte-public-statistics/1.0","Accept":"*/*"},timeout=(12,45),allow_redirects=False,stream=True) as r:
            p.update(http_status=r.status_code,content_type=r.headers.get("Content-Type"));r.raise_for_status();assert r.status_code==200
            chunks=[];size=0
            for b in r.iter_content(65536):
                size+=len(b);assert size<=10_000_000;chunks.append(b)
        raw=b"".join(chunks);assert raw.startswith(b"PK")
        wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
        profiles=[]; matched=[]
        for sh in wb:
            rows=[]; heads=[]; maxcols=0; rowcount=0; region_rows=[]; category_rows=[]; income_rows=[]; cv_rows=[]
            for i,rr in enumerate(sh.iter_rows(values_only=True),1):
                rowcount=i
                vals={get_column_letter(j):v for j,v in enumerate(rr,1) if v is not None}
                if not vals:continue
                maxcols=max(maxcols,len(rr));n=norm(" ".join(str(x) for x in vals.values()))
                item={"row":i,"cells":vals}
                if i<=18:heads.append(item)
                if re.search(r"\bnorte\b",n):region_rows.append(item)
                if "comunica" in n or "telecom" in n:category_rows.append(item)
                if "rendimento" in n or "recursos monetarios" in n:income_rows.append(item)
                if "coeficiente de variacao" in n or "coeficientes de variacao" in n:cv_rows.append(item)
            summary={"sheet":sh.title,"max_columns":maxcols,"row_count":rowcount,"norte_hits":len(region_rows),"communication_hits":len(category_rows),"income_hits":len(income_rows),"cv_label_hits":len(cv_rows)}
            profiles.append(summary)
            if category_rows or income_rows or region_rows and cv_rows:
                matched.append({**summary,"header_rows":heads,"norte_rows":region_rows[:12],"communication_rows":category_rows[:30],"income_rows":income_rows[:15],"cv_rows":cv_rows[:8]})
        wb.close(); p["sheet_profiles"]=profiles
        p["relevant_sheet_samples"]=matched
        assert any(z["communication_hits"] for z in profiles),"no communication-related rows"
        add("IDEF-2022-2023-official-tables.xlsx",raw,"official_aggregate_tables_and_cv",{"sheets":len(profiles),"communication_sheets":[z["sheet"] for z in profiles if z["communication_hits"]],"income_sheets":[z["sheet"] for z in profiles if z["income_hits"]]},"XLSX")
        add("F85-official-table-structure.json",js({"profiles":profiles,"relevant_sheet_samples":matched}),"derived_structural_qa_only",{"sheets":len(profiles),"matched_sheets":len(matched)})
        p["state"]="ACQUIRED_VALIDATED_OFFICIAL_TABLES"
    except Exception as e:p["error"]=type(e).__name__+":"+str(e)[:250]
    add("F85-official-tables-receipt.json",js(p),"technical_receipt",{"state":p["state"]})
    return a,p
if __name__=="__main__":preserve("f85-publication-tables-20261223",run)

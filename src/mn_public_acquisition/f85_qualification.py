"""F85 qualification: exact extraction from existing hash-verified INE aggregate ZIP, no acquisition."""
import csv,io,json,os,re,hashlib,zipfile,unicodedata
from mn_public_acquisition.digital_icnf_historical import preserve, req, API, REPO
from mn_public_acquisition.digital_resistance_recovery import write_asset
SOURCE_ID=925101730
SOURCE_SHA="cc4bd490244accf37a376b1c67e4f6659ecc80f24baacbac05199645a63da40d"
URL="https://www.ine.pt/ngt_server/attachfileu.jsp?look_parentBoui=673105674&att_display=n&att_download=y"
def norm(x):return " ".join("".join(c for c in unicodedata.normalize("NFKD",str(x).lower()) if not unicodedata.combining(c)).split())
def js(x):return (json.dumps(x,ensure_ascii=False,indent=2,default=str)+"\n").encode()
def csvb(rows):
    f=io.StringIO();w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n");w.writeheader();w.writerows(rows);return f.getvalue().encode()
def run(work):
    a=[];p={"state":"HOLD","object":"F85 / C04","edition":"2022/2023","native_geography":"NUTS II (2013), Norte","source_asset_id":SOURCE_ID,"source_sha256":SOURCE_SHA,"scope":"Readback of previously preserved official public aggregate data. No producer acquisition or observation admission."}
    raw=req("GET",f"{API}/repos/{REPO}/releases/assets/{SOURCE_ID}",os.environ["MN_PRIVATE_SINK_TOKEN"],headers={"Accept":"application/octet-stream"}).content
    assert hashlib.sha256(raw).hexdigest()==SOURCE_SHA
    def add(name,b,role,profile,fmt="JSON"):a.append(write_asset(work,name,b,URL,fmt,role,profile))
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        def rows(name):
            b=z.read(name)
            try:t=b.decode("utf-8-sig")
            except UnicodeDecodeError:t=b.decode("cp1252")
            dialect=csv.Sniffer().sniff(t[:10000],delimiters=";,\t")
            return list(csv.reader(io.StringIO(t),dialect))
        def cell(r,c):return r[c] if c<len(r) else ""
        def extract(name,quintile=False):
            rr=rows(name);out={};q=None
            idxs=[j for j,c in enumerate(rr[3 if not quintile else 4]) if norm(c)=="norte"];assert idxs==[6]
            for i,r in enumerate(rr,1):
                if quintile:
                    for c in r:
                        m=re.search(r"Agregados do (\d)[ºo] quintil",c)
                        if m:q=int(m[1])
                k=cell(r,0).strip()
                if not re.fullmatch(r"08(?:\.\d+)*",k):continue
                if quintile:assert q in range(1,6) and k=="08";key=(q,k)
                else:key=k
                assert key not in out
                out[key]={"code":k,"label":cell(r,1),"value":cell(r,6),"flag":cell(r,7),"native_row_1based":i}
            foot=[]
            for i,r in enumerate(rr,1):
                n=norm(" ".join(r))
                if any(w in n for w in ("sinais convencionais","dado confidencial","valor nao disponivel","valor pouco fiavel","coeficiente de variacao elevado","dado nao disponivel","estimativa pouco fiavel","dado de qualidade")):
                    foot.append({"row":i,"cells":[v for v in r if v]})
            return out,foot
        maps=[];foot={}
        for name in ("Q.2.1.a.csv","Q.2.1.b.csv","Q.2.1.c.csv"):
            m,f=extract(name);maps.append(m);foot[name]=f
        assert set(maps[0])==set(maps[1])==set(maps[2])
        out=[]
        for code,x in maps[0].items():
            y=maps[1][code];v=maps[2][code];assert x["code"]==y["code"]==v["code"] and x["label"]==y["label"]==v["label"]
            out.append({"producer":"INE","source_id":"F85","period":"2022/2023","geo_native":"11","geography":"Norte","geography_vintage":"NUTS II 2013","coicop_hbs_2018":code,"category_native":x["label"],"annual_eur_per_household_native":x["value"],"annual_eur_flag_native":x["flag"],"share_total_expenditure_pct_native":y["value"],"share_flag_native":y["flag"],"cv_pct_native":v["value"],"cv_flag_native":v["flag"],"amount_table_row":x["native_row_1based"],"share_table_row":y["native_row_1based"],"cv_table_row":v["native_row_1based"]})
        assert next(x for x in out if x["coicop_hbs_2018"]=="08")["annual_eur_per_household_native"]=="845"
        assert next(x for x in out if x["coicop_hbs_2018"]=="08")["cv_pct_native"]=="2.31"
        qmaps=[]
        for name in ("Q.2.12.a.csv","Q.2.12.b.csv","Q.2.12.c.csv"):
            m,f=extract(name,True);assert set(m)=={(i,"08") for i in range(1,6)};qmaps.append(m);foot[name]=f
        qout=[]
        for i in range(1,6):
            x,y,v=[m[(i,"08")] for m in qmaps]
            qout.append({"producer":"INE","source_id":"F85","period":"2022/2023","geography":"Norte","geography_vintage":"NUTS II 2013","coicop_hbs_2018":"08","income_total_equivalent_quintile":i,"annual_eur_per_household_native":x["value"],"annual_eur_flag_native":x["flag"],"share_total_expenditure_pct_native":y["value"],"share_flag_native":y["flag"],"cv_pct_native":v["value"],"cv_flag_native":v["flag"],"amount_table_row":x["native_row_1based"],"share_table_row":y["native_row_1based"],"cv_table_row":v["native_row_1based"]})
        # Complete table-title index, not extrapolated from income classes.
        ix=rows("Indice_.csv");titles=[{"row":i,"title":next((v for v in r if re.match(r"\s*Q\.",v)),None)} for i,r in enumerate(ix,1)]
        titles=[x for x in titles if x["title"]]
        income=[x for x in titles if "rendimento" in norm(x["title"])]
        p.update(state="QUALIFIED_CANDIDATE",coicop_rows=out,quintile_rows=qout,footnotes=foot,income_related_published_table_titles=income,denominator="No regional mean monetary or total annual household income identified in published table titles; quintiles and class distribution not denominators. Do not compute affordability.")
        add("F85-norte-coicop08-exact.csv",csvb(out),"derived_exact_official_cells",{"rows":len(out),"table_amount":"Q.2.1.a.csv","table_share":"Q.2.1.b.csv","table_cv":"Q.2.1.c.csv","no_summing_hierarchy":True},"CSV")
        add("F85-norte-coicop08-income-quintiles.csv",csvb(qout),"derived_exact_official_cells",{"rows":len(qout),"tables":["Q.2.12.a.csv","Q.2.12.b.csv","Q.2.12.c.csv"],"share_denominator":"total expenditure, not income"},"CSV")
        add("F85-exact-qualification-receipt.json",js(p),"technical_receipt",{"state":p["state"],"rows":len(out),"quintiles":len(qout)})
    return a,p
if __name__=="__main__":preserve("f85-qualification-20261223",run)

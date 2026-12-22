"""Alternate public extraction and repository resolution after first-pass results."""
import re, json, io, sys, hashlib
from urllib.parse import urljoin,urlparse
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,get_json,failure,write_asset,receipt
from mn_public_acquisition.digital_priority_recovery import pdf_tables
from mn_public_acquisition.digital_preintake_batch import copy_private_manifests
from bs4 import BeautifulSoup
import pdfplumber
def icnf(w):
    root='https://www.icnf.pt/api/file/doc/'
    ids={'2025-01':'4aace2f9e74b15de','2025-02':'ddae506002987e09','2025-03':'946e6a3994af88c9','2025-04':'03cdece79debba1e','2025-05':'966ead6820230a66','2025-06':'310bec0066d41b81','2025-07':'2ddb8ceae473db04','2025-08':'2d5418de7e363d54'}
    rows=[];rs=[];districts=['Aveiro','Beja','Braga','Bragança','Castelo Branco','Coimbra','Évora','Faro','Guarda','Leiria','Lisboa','Portalegre','Porto','Santarém','Setúbal','Viana do Castelo','Vila Real','Viseu']
    num=r'[0-9][0-9 .\u00a0]*'
    def integer(x):return int(re.sub(r'[^0-9]','',x))
    def parse_line(line,label):
        t=line.strip()
        if not re.match(r'^'+re.escape(label)+r'\s+',t,re.I):return None
        parts=re.split(r'\s{2,}',t[len(label):].strip())
        if len(parts)==5 and all(re.fullmatch(num,p.strip()) for p in parts):
            nums=[integer(p) for p in parts]
        elif re.fullmatch(r'\d+(?:\s+\d+){4}',t[len(label):].strip()):
            nums=[int(x) for x in t[len(label):].split()]
        else:return None
        if abs(sum(nums[1:4])-nums[4])>2:return None
        return nums
    for ed,code in ids.items():
        u=root+code
        try:
            b,uu,_=public_get(u,max_bytes=30_000_000)
            with pdfplumber.open(io.BytesIO(b)) as pdf:
                p0=[];p1=[]
                for i,p in enumerate(pdf.pages[:5]):
                    t=p.extract_text() or '';p0.append(t);p1.append(p.extract_text(layout=True,x_density=3,y_density=12) or '')
                txt='\n'.join(p0)
                date=re.search(r'(?:entre|de)\s+1\s+de\s+janeiro\s+(?:e|a)\s+(\d{1,2})\s+de\s+(\w+)\s+de\s+2025',txt,re.I)
                a=re.search(r'total de\s+('+num+r')\s+incêndios rurais que resultaram em\s+('+num+r')\s+hectares de área ardida,\s+entre povoamentos\s*\(('+num+r')\s*ha\),\s*matos\s*\(('+num+r')\s*ha\)\s*e agricultura\s*\(('+num+r')\s*ha\)',re.sub(r'\s+',' ',txt),re.I)
                if not date or not a:raise RuntimeError('national_anchor_not_extracted')
                occ,area,forest,brush,agri=map(integer,a.groups())
                if abs(forest+brush+agri-area)>2:raise RuntimeError('national_component_sum')
                sha=hashlib.sha256(b).hexdigest();end=date[1]+' '+date[2]+' 2025'
                national={'report_edition':ed,'period_end_source_label':end,'reference_year':2025,'geographic_level':'Portugal Continental','geography':'Portugal Continental','occurrences':occ,'area_ha_total':area,'area_ha_povoamentos':forest,'area_ha_matos':brush,'area_ha_agricola':agri,'source_pdf_sha256':sha,'source_url':uu,'provisional':True,'source_table_or_summary':'published national summary'}
                local=[national];dd={}
                for i,p in enumerate(pdf.pages):
                    t=p.extract_text() or ''
                    if not re.search(r'Quadro\s+4\.1',t,re.I) or 'Distrito' not in t:continue
                    for ln in (p.extract_text(layout=True,x_density=3,y_density=12) or '').splitlines():
                        for d in districts:
                            a=parse_line(ln,d)
                            if a is not None:dd[d]=(a,i+1)
                if len(dd)==18 and sum(a[0][0] for a in dd.values())==occ and abs(sum(a[0][4] for a in dd.values())-area)<=18:
                    for d,(a,page) in dd.items():local.append({**national,'geographic_level':'district','geography':d,'occurrences':a[0],'area_ha_povoamentos':a[1],'area_ha_matos':a[2],'area_ha_agricola':a[3],'area_ha_total':a[4],'source_table_or_summary':'Quadro 4.1','pdf_page':page})
                # Same cumulative cut-off for prior 10 reference years, not annual full-year observations.
                yy={}
                for s in p1:
                    if not re.search(r'Quadro\s+1',s,re.I):continue
                    for ln in s.splitlines():
                        for yr in range(2015,2026):
                            a=parse_line(ln,str(yr))
                            if a is not None:yy[yr]=a
                if len(yy)==11 and yy[2025]==[occ,forest,brush,agri,area]:
                    for yr,a in yy.items():
                        if yr==2025:continue
                        local.append({**national,'reference_year':yr,'occurrences':a[0],'area_ha_povoamentos':a[1],'area_ha_matos':a[2],'area_ha_agricola':a[3],'area_ha_total':a[4],'source_table_or_summary':'Quadro 1','provisional':False})
                rows+=local;rs.append({'edition':ed,'state':'ACQUIRED_VALIDATED','period_end':end,'national_rows':sum(q['geographic_level']=='Portugal Continental' for q in local),'district_rows':sum(q['geographic_level']=='district' for q in local),'source_pdf_sha256':sha})
        except Exception as e:rs.append({'edition':ed,'state':'HOLD','error':failure(e)})
    info={'state':'ACQUIRED_VALIDATED' if rows else 'HOLD','producer':'ICNF','product_key':'icnf.pt::relatorios-incendios-rurais','rows':len(rows),'district_rows':sum(q['geographic_level']=='district' for q in rows),'results':rs,'scope':'2025 provisional report cumulative cut-offs; validated components and completeness; no district=NUTS assumption; never sum cumulative reports.'}
    aa=[write_asset(w,'icnf-rpir2025__validated-aggregates.jsonl',('\n'.join(json.dumps(q,ensure_ascii=False) for q in rows)+'\n').encode(),root,'JSONL','source_factual_aggregate_table',info)] if rows else []
    return aa+[receipt(w,'icnf-text-layout',info,root)],info
def idr(w):
    info={'producer':'GÁVEA / UMinho','product_key':'gavea::idr','edition':'2024','attempts':[]};urls=[]
    for host in ['https://repositorium.sdum.uminho.pt','https://repositorium.uminho.pt']:
        api=host+'/server/api'
        # Public HAL DSpace handle resolution independent from failed hdl.handle.net redirect.
        try:
            item,_=get_json(api+'/core/items/search/findByHandle',{'handle':'1822/97177'},max_bytes=3_000_000)
            if 'regional' not in str(item.get('name','')).lower():raise RuntimeError('wrong_handle')
            bundles,_=get_json(api+'/core/items/'+item['uuid']+'/bundles',max_bytes=3_000_000)
            for bu in bundles.get('_embedded',{}).get('bundles',[]):
                if bu.get('name')!='ORIGINAL':continue
                bits,_=get_json(api+'/core/bundles/'+bu['uuid']+'/bitstreams',max_bytes=3_000_000)
                for bit in bits.get('_embedded',{}).get('bitstreams',[]):
                    if str(bit.get('name','')).lower().endswith('.pdf'):urls.append(api+'/core/bitstreams/'+bit['uuid']+'/content')
        except Exception as e:info['attempts'].append({'route':api,'error':failure(e)})
    for url in urls[:5]:
        try:
            b,uu,_=public_get(url,max_bytes=60_000_000)
            aa,p=pdf_tables(w,'idr2024',uu,b,[r'Índice Digital Regional',r'2024'])
            info.update({'state':'ACQUIRED_VALIDATED','source_url':uu,'profile':p});return aa+[receipt(w,'idr-api',info,uu)],info
        except Exception as e:info['attempts'].append({'route':url,'error':failure(e)})
    info['state']='HOLD';return [receipt(w,'idr-api',info,'https://hdl.handle.net/1822/97177')],info
if __name__=='__main__':
    k=sys.argv[1]
    if k=='readback':copy_private_manifests()
    else:preserve('priority-deepening-'+k,{'icnf':icnf,'idr':idr}[k])

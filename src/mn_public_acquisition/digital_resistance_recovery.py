"""Public-source resistance recovery, isolated pre-intake only.
No catalogue edits, no credentials other than the existing private release sink.
All source HTTP requests run on GitHub Actions. No topology or subscriber data.
"""
from __future__ import annotations
import csv, hashlib, io, json, os, re, sys, tempfile, time
from pathlib import Path
from urllib.parse import urlparse, urljoin, parse_qsl
import requests
from mn_public_acquisition.adapters import sha256
from mn_public_acquisition.digital_preintake_batch import (
    API, REPO, TARGET, req, create_release, upload_or_verify, copy_private_manifests,
    timestamp, safe, tableprofile, run_adapter, native_rows
)
from defusedxml import ElementTree as ET

MAX=100_000_000
UA="MobilidadeNorte-public-statistics/1.0 (bounded reproducible research)"
def public_get(url,params=None,max_bytes=MAX):
    # No authentication, brute-force or access-control workarounds. Follow only HTTPS.
    u=urlparse(url)
    if u.scheme!='https' or not u.hostname or any(re.search('token|secret|signature|api.?key',k,re.I) for k,v in parse_qsl(u.query)): raise RuntimeError('unsafe_url')
    with requests.Session() as s:
        s.headers.update({'User-Agent':UA,'Accept':'*/*'})
        with s.get(url,params=params,timeout=(10,35),stream=True,allow_redirects=True) as r:
            r.raise_for_status()
            if urlparse(r.url).scheme!='https' or any(re.search('token|secret|signature|api.?key',k,re.I) for k,v in parse_qsl(urlparse(r.url).query)): raise RuntimeError('unsafe_redirect')
            if int(r.headers.get('Content-Length') or 0)>max_bytes: raise RuntimeError('bounded_size_limit')
            parts=[];n=0
            for b in r.iter_content(262144):
                n+=len(b)
                if n>max_bytes: raise RuntimeError('bounded_size_limit')
                parts.append(b)
            return b''.join(parts),r.url,r.headers.get('Content-Type','')
def failure(e):
    if isinstance(e,requests.HTTPError):return 'HTTP_'+str(e.response.status_code)
    return type(e).__name__+(':'+str(e) if isinstance(e,RuntimeError) and len(str(e))<90 else '')
def get_json(url,params=None,max_bytes=MAX):
    b,u,c=public_get(url,params,max_bytes)
    j=json.loads(b)
    if isinstance(j,dict) and j.get('error'):
        raise RuntimeError('producer_error_'+str(j['error'].get('code','unknown')) if isinstance(j['error'],dict) else 'producer_error')
    return j,u
def write_asset(work,name,content,url,fmt,role,profile=None):
    p=work/name
    p.write_bytes(content)
    return {'path':name,'name':name,'asset_name':name,'sha256':sha256(p),'bytes':p.stat().st_size,
      'source_url':url,'format':fmt,'role':role,'profile':profile or {},'_path':str(p)}
def receipt(work,key,info,url):
    return write_asset(work,safe(key)+'__recovery.json',(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode(),url,'JSON','technical_receipt',{'format':'JSON','technical_receipt':True})
def pdf_get(urls):
    errs=[]
    for url in urls:
        try:
            b,u,c=public_get(url,max_bytes=60_000_000)
            if not b.startswith(b'%PDF-'):raise RuntimeError('not_pdf')
            return b,u,errs
        except Exception as e:errs.append({'url':url,'result':failure(e)})
    return None,None,errs

# Official report's Annex B global IPIC ranking, factual scores only.
def ipic(work):
    import pdfplumber
    urls=['https://unu.edu/sites/default/files/2026-05/Relatorio%20IPIC2025.pdf',
          'https://unu.edu/sites/default/files/2026-12/Ipic2025_FINALparaPUB-19.04.2026.pdf',
          'https://www.cm-nazare.pt/cmnazare/uploads/writer_file/document/744/relatorio_ipic2025.pdf']
    info={'producer':'GÁVEA / UNU-EGOV / ARTE','scope':'Annex B global score/rank, factual numerical data; PDF not preserved; private internal evaluation; publication clearance pending','attempts':[]}
    pat=re.compile(r'^(.+?)\s+(\d{1,3})\s+(0[,.]\d{3}|1[,.]000)\s+([-+−]?\d{1,3}|na|n/a|—|–)\s+(\d{1,3}|na|n/a|—|–)\s+(0[,.]\d{3}|1[,.]000|na|n/a|—|–)\s+(\d{1,3}|na|n/a|—|–)\s+(0[,.]\d{3}|1[,.]000|na|n/a|—|–)$',re.I)
    def val(x):
        return None if x.lower() in ('na','n/a','—','–') else x.replace('−','-').replace(',','.')
    best=[];besturl=urls[0];besthash=None;bestpages=[]
    for src in urls:
      try:
        b,u,e=pdf_get([src]);info['attempts']+=e
        if b is None:continue
        with pdfplumber.open(io.BytesIO(b)) as pdf:
          rows=[];pages=[]
          for i,p in enumerate(pdf.pages):
            # Actual page numbers from publisher table; discover header to disambiguate annexes.
            txt=p.extract_text(x_tolerance=2,y_tolerance=3) or ''
            head=' '.join(txt.splitlines()[:9]).lower()
            if not ('rank' in head and 'ipic' in head and '2025' in head and '2023' in head and '2021' in head):continue
            pp=[]
            for line in txt.splitlines():
              line=' '.join(line.split())
              m=pat.fullmatch(line)
              if not m:continue
              name,r25,s25,d,r23,s23,r21,s21=m.groups()
              name=re.sub(r'^Câmara Municipal\s*','',name,flags=re.I).strip()
              if not name or len(name)>85 or not 1<=int(r25)<=308:continue
              d,r23,s23,r21,s21=map(val,[d,r23,s23,r21,s21])
              if d is not None and r23 is not None and int(r23)-int(r25)!=int(d):continue
              if any(x is not None and not 1<=int(x)<=308 for x in (r23,r21)):continue
              pp.append([name,int(r25),val(s25),d,r23,s23,r21,s21,i+1])
            if pp:rows+=pp;pages.append({'page':i+1,'rows':len(pp)})
          names=[r[0].casefold() for r in rows]
          # Anchors drawn from the published global ranking, no artificial values.
          anchors=[('Valongo',1,'0.773'),('Braga',5,'0.683'),('Porto',6,'0.665')]
          anch=all(any(r[:3]==list(a) for r in rows) for a in anchors)
          score_order=all(float(a[2])>=float(c[2]) and a[1]<=c[1] for a,c in zip(rows,rows[1:]))
          check={'url':u,'rows':len(rows),'unique_names':len(set(names)),'anchors_pass':anch,'score_rank_order':score_order,'pages':pages,'source_pdf_sha256':hashlib.sha256(b).hexdigest()}
          info['attempts'].append(check)
          if anch and score_order and len(names)==len(set(names)) and len(rows)>len(best):
            best=rows;besturl=u;besthash=check['source_pdf_sha256'];bestpages=pages
          if len(best)==308:break
      except Exception as e:info['attempts'].append({'url':src,'result':failure(e)})
    complete=len(best)==308 and best[0][1]==1 and best[-1][1]==308
    info.update({'rows':len(best),'expected':308,'source_pdf_sha256':besthash,'pages':bestpages,'state':'ACQUIRED_VALIDATED' if complete else 'TABLE_EXTRACTION_INCOMPLETE','complete_2025_universe':complete,'license':'Public factual numerical results; no raw PDF or text reproduced; internal only pending reuse review','source_url':besturl})
    assets=[]
    if complete:
      buf=io.StringIO();w=csv.writer(buf);w.writerow(['municipality_report_name','rank_2025','ipic_2025','rank_change_2023_2025','rank_2023','ipic_2023','rank_2021','ipic_2021','pdf_page']);w.writerows(best)
      assets.append(write_asset(work,'ipic-global-2025__municipal-ranks.csv',buf.getvalue().encode(),besturl,'CSV','derived_factual_table',{'rows':308,'municipality_names_unique':308,'missing_2023':sum(r[4] is None for r in best),'rank_score_anchors':'PASS','not_observed_usage':True,'municipal_geocodes_pending':True}))
    assets.append(receipt(work,'ipic-global-2025',info,besturl))
    return assets,info

def desi(work):
    # Producer API route identified in published DESI references; verify rather than infer.
    root='https://digital-decade-desi.digital-strategy.ec.europa.eu/api/v1/'
    tries=[(root+'chart-groups/desi/facts/',{'format':'csv'}),(root+'facts/',{'chart_group':'desi','country':'PT','format':'csv'}),(root+'facts/',{'chart_group':'desi','country':'PT','format':'xlsx'})]
    info={'producer':'European Commission','license':'European Union Public Licence per official DESI metadata; no public redistribution','attempts':[],'scope':'Producer export; country dimension not NUTS2'}
    for url,params in tries:
      try:
        b,u,ct=public_get(url,params,max_bytes=80_000_000)
        fmt=params['format']
        if fmt=='csv':
          t=b.decode('utf-8-sig')
          if t.lstrip().startswith(('<','{','[')):raise RuntimeError('not_csv_export')
          dia=csv.Sniffer().sniff(t[:8192],delimiters=',;\t')
          reader=csv.DictReader(io.StringIO(t),dialect=dia)
          fields=reader.fieldnames or [];norm=[f.lower().strip().replace(' ','_') for f in fields]
          def col(terms):return next((f for f,n in zip(fields,norm) if n in terms),None)
          cc=col({'country','country_code','country_name','geo','country_label'});ind=col({'indicator','indicator_code','indicator_name','indicator_label'});per=col({'period','desi_period','period_code','period_label','year'});value=col({'value','obs_value','observation','obs_value_numeric'})
          if not all([cc,ind,per,value]):raise RuntimeError('missing_export_dimensions')
          n=0;pt=0;periods=set();indicators=set();irreg=0
          for rr in reader:
            n+=1
            if None in rr or any(v is None for v in rr.values()):irreg+=1
            if str(rr.get(cc,'')).strip().casefold() in ('pt','portugal'):pt+=1;periods.add(rr.get(per));indicators.add(rr.get(ind))
          if n<20 or pt<20 or irreg:raise RuntimeError('export_coverage_or_shape')
          prof={'format':'CSV','fields':fields,'rows':n,'portugal_rows':pt,'portugal_periods':sorted(str(v) for v in periods),'portugal_indicators_count':len(indicators),'irregular_rows':irreg,'scope':'country export; no regional inference'}
        else:
          import openpyxl
          w=openpyxl.load_workbook(io.BytesIO(b),read_only=True,data_only=True)
          prof=None
          for sh in w:
            itr=sh.iter_rows(values_only=True);heads=next(itr,());norm=[str(x).lower().strip().replace(' ','_') for x in heads]
            if not all(any(term in n for n in norm) for term in ('country','indicator','period','value')):continue
            c=next(i for i,n in enumerate(norm) if n in ('country','country_code','country_name','country_label'))
            n=0;pt=0
            for rr in itr:
              n+=1
              if str(rr[c]).casefold() in ('pt','portugal'):pt+=1
            if pt>=20:prof={'format':'XLSX','sheet':sh.title,'fields':[str(x) for x in heads],'rows':n,'portugal_rows':pt};break
          w.close()
          if not prof:raise RuntimeError('xlsx_no_valid_facts')
        info.update({'state':'ACQUIRED_VALIDATED','source_url':u,'profile':prof,'full_export_route':params.get('country') is None})
        return [write_asset(work,'desi__producer-export.'+fmt,b,u,fmt.upper(),'source_native',prof),receipt(work,'desi',info,u)],info
      except Exception as e:info['attempts'].append({'url':url,'parameters':params,'result':failure(e)})
    info['state']='HOLD_EXPORT_NOT_VERIFIED'
    return [receipt(work,'desi',info,root)],info

def icnf(work):
    url='https://si.icnf.pt/wfs/areas_ardidas'
    info={'producer':'ICNF','rights':'ICNF geocatalogue https://geocatalogo.icnf.pt/catalogo_tema5.html; open data with source/layer/download URL/date attribution. Specific layer metadata https://geocatalogo.icnf.pt/metadados/area_ardida.html','attempts':[],'scope':'2025 annual burned-area polygon layer; Continental Portugal, not exact Norte only'}
    assets=[]
    try:
      cap,u,c=public_get(url,{'service':'WFS','version':'2.0.0','request':'GetCapabilities'},max_bytes=5_000_000)
      tree=ET.fromstring(cap)
      names=[]
      for node in tree.iter():
        if node.tag.rsplit('}',1)[-1]!='FeatureType':continue
        kv={e.tag.rsplit('}',1)[-1]:e.text for e in node}
        names.append({'name':kv.get('Name'),'title':kv.get('Title'),'default_crs':kv.get('DefaultCRS') or kv.get('DefaultSRS')})
      chosen=[x for x in names if x['name'] and '2025' in (x['name']+' '+str(x['title'])) and re.search(r'ardid|burn|\baa[_ ]?2025|area',x['name']+' '+str(x['title']),re.I)]
      if len(chosen)!=1:
        info.update({'state':'HOLD_UNAMBIGUOUS_LAYER','feature_type_count':len(names),'matching_2025':chosen})
        return [receipt(work,'icnf-burnt-2025',info,u)],info
      t=chosen[0]['name'];info['feature_type']=chosen[0];q={'service':'WFS','version':'2.0.0','request':'GetFeature','typeNames':t}
      hit,hu,hc=public_get(url,{**q,'resultType':'hits'},max_bytes=2_000_000)
      h=ET.fromstring(hit);raw=h.attrib.get('numberMatched') or h.attrib.get('numberOfFeatures');total=int(raw)
      info['expected_features']=total
      if not 0<total<=15000:raise RuntimeError('count_outside_bounded_annual_scope')
      all_features=[];ids=set();types={};offset=0
      while offset<total:
        body,pu,ct=public_get(url,{**q,'outputFormat':'application/json','count':1000,'startIndex':offset,'srsName':'EPSG:4326'},max_bytes=40_000_000)
        fc=json.loads(body);features=fc.get('features')
        if fc.get('type')!='FeatureCollection' or not features:raise RuntimeError('wfs_page_invalid')
        for f in features:
          g=f.get('geometry') or {};prop=f.get('properties') or {};k=f.get('id')
          if not k or k in ids or g.get('type') not in ('Polygon','MultiPolygon'):raise RuntimeError('invalid_geometry_or_duplicate_id')
          if any(re.search(r'nif|email|telefone|propriet|morada|responsavel|nome_pessoa',p,re.I) for p in prop):raise RuntimeError('sensitive_attributes')
          ids.add(k);types[g['type']]=types.get(g['type'],0)+1;all_features.append(f)
        offset+=len(features)
        if offset>total:raise RuntimeError('pagination_exceeds_count')
        time.sleep(0.7)
      if len(all_features)!=total:raise RuntimeError('count_mismatch')
      from shapely.geometry import shape
      invalid=0;bounds=[]
      for f in all_features:
        g=shape(f['geometry']);invalid+=not g.is_valid
        if g.is_empty:raise RuntimeError('empty_geometry')
        bounds.append(g.bounds)
      extent=[min(b[0] for b in bounds),min(b[1] for b in bounds),max(b[2] for b in bounds),max(b[3] for b in bounds)]
      if not (-11<extent[0]<-5 and 35<extent[1]<43 and -11<extent[2]<-5 and 35<extent[3]<43):raise RuntimeError('crs_or_extent_mismatch')
      out={'type':'FeatureCollection','features':all_features}
      info.update({'state':'ACQUIRED_VALIDATED','features':total,'unique_feature_ids':len(ids),'geometry_types':types,'invalid_geometries':invalid,'extent_epsg4326':extent,'attribution':f'ICNF, {t}, {url}, {timestamp()}','source_url':url,'limitation':'Complete bounded 2025 producer query recomposed; no clipping or repairs; review reported invalid geometries before spatial overlay.'})
      assets=[write_asset(work,'icnf-burnt-2025__features.geojson',json.dumps(out,ensure_ascii=False,separators=(',',':')).encode(),url,'GeoJSON','recomposed_source_features',{'features':total,'unique_ids':len(ids),'crs':'EPSG:4326','invalid_geometries':invalid,'geometry_types':types}),write_asset(work,'icnf-burnt-2025__capabilities.xml',cap,u,'XML','source_metadata')]
    except Exception as e:info.update({'state':'HOLD_WFS_ACQUISITION','error':failure(e)})
    assets.append(receipt(work,'icnf-burnt-2025',info,url))
    return assets,info

def geo(work,kind):
    slugs={'geo-fixed':'Rede_Fixa','geo-mobile':'Rede_M%C3%B3vel','geo-satellite':'Satelite'}
    service='https://geo.anacom.pt/server/rest/services/publico/'+slugs[kind]+'/MapServer'
    info={'producer':'ANACOM','license':'CC BY 4.0, applicable catalogue WMS service; REST same service identity to verify','service':service,'queries':[],'scope':'Public potential coverage products only, no location of network assets or subscriber/address records'}
    assets=[]
    try:
      m,u=get_json(service,{'f':'json'},max_bytes=3_000_000)
      leaves=[x for x in m.get('layers',[]) if not x.get('subLayerIds') and isinstance(x.get('id'),int)]
      # Only public coverage-related leaf metadata; no technical infrastructure layers.
      leaves=[x for x in leaves if not re.search(r'esta[cç][aã]o|antena|torre|backhaul|infraestrutur|ponto de rede|site',str(x.get('name')),re.I)]
      info['leaf_count']=len(leaves)
      for lay in leaves[:8]:
        lid=lay['id'];name=str(lay.get('name',''));layer=service+'/'+str(lid)
        item={'layer_id':lid,'name':name}
        try:
          md,_=get_json(layer,{'f':'json'},max_bytes=2_000_000)
          geom=md.get('geometryType');item.update({'geometry_type':geom,'capabilities':md.get('capabilities'),'max_record_count':md.get('maxRecordCount')})
          if not geom or 'Query' not in str(md.get('capabilities','')):raise RuntimeError('public_query_not_advertised')
          cnt,cu=get_json(layer+'/query',{'f':'json','where':'1=1','returnCountOnly':'true'},max_bytes=100000)
          count=int(cnt['count']);item['national_feature_count']=count
          # Never request fixed/mobile individual address or grid feature rows here.
          # Satellite coverage polygons only: no network sites, topology or subscriber data.
          if kind=='geo-satellite' and geom=='esriGeometryPolygon' and 0<count<=min(1500,int(md.get('maxRecordCount') or 1000)) and re.search(r'cobertura|sat[eé]lite',name,re.I):
            ff=md.get('fields',[])
            allow=[str(f['name']) for f in ff if f.get('type')=='esriFieldTypeOID' or re.search(r'^(cobertura|tecnologia|classe|operador|velocidade|servico|tipo)(_|$)',str(f.get('name')),re.I)]
            if not allow:raise RuntimeError('no_allowed_public_fields')
            fc,fu=get_json(layer+'/query',{'f':'geojson','where':'1=1','returnGeometry':'true','outSR':'4326','outFields':','.join(allow),'resultRecordCount':count},max_bytes=30_000_000)
            feats=fc.get('features',[])
            if fc.get('type')!='FeatureCollection' or len(feats)!=count or any((f.get('geometry') or {}).get('type') not in ('Polygon','MultiPolygon') for f in feats):raise RuntimeError('polygon_completeness_failure')
            if any(set((f.get('properties') or {}).keys())-set(allow) for f in feats):raise RuntimeError('unexpected_attribute')
            assets.append(write_asset(work,kind+'__layer-'+str(lid)+'.geojson',json.dumps(fc,ensure_ascii=False).encode(),fu,'GeoJSON','source_native_public_coverage_only',{'features':count,'layer_name':name,'geometry':'Polygon/MultiPolygon','crs':'EPSG:4326','fields':allow}))
            item['state']='ACQUIRED_PUBLIC_COVERAGE_POLYGONS'
          else:item['state']='QUERY_COUNT_PASS_ONLY'
        except Exception as e:item['state']='HOLD_QUERY';item['error']=failure(e)
        info['queries'].append(item)
      info['state']='ACQUIRED_VALIDATED' if assets else ('QUERY_COUNT_VERIFIED_ONLY' if any(x.get('state')=='QUERY_COUNT_PASS_ONLY' for x in info['queries']) else 'HOLD_QUERY')
    except Exception as e:info.update({'state':'HOLD_REST_SERVICE','error':failure(e)})
    # A query count does not equal coverage, nor is a count an analytical coverage dataset.
    assets.append(receipt(work,kind,info,service));return assets,info

def anacom_reports(work):
    # Public publisher alternate host (no login or access control bypass).
    import pdfplumber
    cases={
     'rav-2025q4':'https://anacom.pt/streaming/RAV4T2025.pdf?contentId=1828525&field=ATTACHED_FILE',
     'consumer-2025':'https://anacom.pt/streaming/Oconsumidordecomunicacoeseletronicas2025.pdf?contentId=1828502&field=ATTACHED_FILE',
     'open-internet-2025':'https://anacom.pt/streaming/RelatorioInternetAberta2024_2025.pdf?contentId=1812412&field=ATTACHED_FILE',
     '5g-2025q1':'https://anacom.pt/streaming/Desenvolvimento5G1T2025.pdf?contentId=1813004&field=ATTACHED_FILE',
     'rav-2026q1':'https://stat.anacom.pt/_api/cr8db_stat_staticreports(67793ce1-2786-ef11-ac21-002248a2e6c8)/cr8db_filept/$value',
     'fixed-2026q1':'https://stat.anacom.pt/_api/cr8db_stat_staticreports(cc2bd9a9-2786-ef11-ac21-002248a2e6c8)/cr8db_filept/$value',
    }
    # Output only short table candidates containing regional labels and numeric cells; not report prose or figures.
    assets=[];info={'producer':'ANACOM','scope':'PDF table candidates, semantic validation pending; raw PDFs not preserved; no individual network assets','results':[]}
    for key,url in cases.items():
      rec={'report':key,'source_url':url}
      try:
        b,u,errs=pdf_get([url]);rec['attempts']=errs
        if not b:raise RuntimeError('pdf_not_retrieved')
        rec['pdf_sha256']=hashlib.sha256(b).hexdigest();tabs=[]
        with pdfplumber.open(io.BytesIO(b)) as pdf:
          rec['pages']=len(pdf.pages)
          for i,p in enumerate(pdf.pages[:120]):
            txt=p.extract_text() or ''
            if not re.search(r'\bNorte\b|\bNUTS\b|munic[ií]pio|concelho',txt,re.I):continue
            for j,table in enumerate(p.extract_tables() or []):
              rows=[];num=0
              for row in table:
                cells=[re.sub(r'\s+',' ',str(x or '')).strip() for x in row]
                # keep numeric/statistical bounded tables, do not reproduce extended expressive wording
                if any(len(x)>90 for x in cells):continue
                num+=sum(bool(re.fullmatch(r'[-−+]?\d[\d .]*(?:,\d+)?%?',x)) for x in cells)
                if any(cells):rows.append(cells)
              if len(rows)>=3 and num>=6 and any(re.search(r'\bNorte\b|\bNUTS\b|concelho|munic[ií]pio',x,re.I) for row in rows for x in row):
                tabs.append({'pdf_page':i+1,'table_index':j+1,'cells':rows,'numeric_cell_count':num})
        rec['regional_table_candidates']=len(tabs)
        rec['state']='TABLE_CANDIDATES_NEED_SEMANTIC_QA' if tabs else 'NO_REGIONAL_TABLE_CONFIRMED'
        if tabs:assets.append(write_asset(work,'anacom-'+key+'__candidate-tables.json',json.dumps({'source_url':u,'source_pdf_sha256':rec['pdf_sha256'],'tables':tabs},ensure_ascii=False).encode(),u,'JSON','table_candidates_not_accepted',{'count':len(tabs),'note':'Regional labels found; validate units, columns, footnotes and page against original.'}))
      except Exception as e:rec.update({'state':'HOLD', 'error':failure(e)})
      info['results'].append(rec)
    info['state']='TABLE_CANDIDATES_NEED_SEMANTIC_QA' if assets else 'HOLD_TABLE_EXTRACTION'
    assets.append(receipt(work,'anacom-alt-reports',info,'https://anacom.pt/'));return assets,info

def stat_open(work,only=None):
    # Seven exact CSV download links observed in public STAT.ANACOM open data UI.
    import unicodedata
    root='https://stat.anacom.pt/_api/cr8db_stat_popupfileses('
    portal='https://stat.anacom.pt/pt-PT/Explora%C3%A7%C3%A3o-de-dados/Dados-abertos/'
    cases=[
      ('IndI_P002','Taxa de cobertura','87dfdb54-618b-f111-ab10-002248a0c859','2026-11-27','Cobertura de redes de alta velocidade'),
      ('IndI_P208','Número de alojamentos cablados','7571112a-618b-f111-ab10-002248a0c859','2026-11-27','Cobertura de redes de alta velocidade'),
      ('IndI_P210','Número de subscritores em pacote','50f9e6c6-a347-f011-8779-6045bddd5fd0','2026-05-26','Perspetiva regional'),
      ('IndI_P014','Número de acessos de serviços de alta velocidade em local fixo','272fb50e-a447-f011-8779-6045bddd5fd0','2026-11-24','Perspetiva regional'),
      ('IndI_P213','Número de acessos do serviço telefónico fixo','3721f324-a447-f011-8779-6045bddd5fd0','2026-05-26','Perspetiva regional'),
      ('IndI_P217','Número de acessos do serviço de Internet em local fixo','b8238244-a447-f011-8779-6045bddd5fd0','2026-05-26','Perspetiva regional'),
      ('IndI_P220','Número de acessos do serviço de distribuição de sinais de TV por subscrição','6c0cb663-a447-f011-8779-6045bddd5fd0','2026-05-26','Perspetiva regional')
    ]
    info={'producer':'ANACOM','portal':portal,'rights':'Public official open-data portal explicitly offers CSV downloads; internal pre-intake only; precise reuse terms and indicator methodology pending review','scope':'Public aggregated statistics, not underlying geographic coverage grids or individual subscribers','results':[]}
    assets=[]
    def norm(s):return ''.join(c for c in unicodedata.normalize('NFKD',str(s).casefold()) if not unicodedata.combining(c)).strip()
    for code,label,uid,modified,category in cases:
      if only and code!=only:continue
      url=root+uid+')/cr8db_file/$value'
      item={'indicator_code':code,'label':label,'portal_category':category,'portal_last_modified':modified,'source_url':url}
      try:
        b,u,ct=public_get(url,max_bytes=12_000_000)
        import zipfile,base64,binascii
        item['response_content_type']=ct
        item['response_bytes']=len(b)
        item['response_sha256']=hashlib.sha256(b).hexdigest()
        item['response_format']='zip' if b.startswith(b'PK\x03\x04') else ('pdf' if b.startswith(b'%PDF-') else ('html_or_xml' if b.lstrip().startswith(b'<') else ('json' if b.lstrip().startswith((b'{',b'[')) else ('utf16' if b.startswith((b'\xff\xfe',b'\xfe\xff')) else 'other'))))
        if item['response_format']=='json':
          j=json.loads(b)
          item['json_keys']=sorted(list(j))[:20] if isinstance(j,dict) else []
          if not isinstance(j,dict) or 'error' in j or not isinstance(j.get('value'),str):raise RuntimeError('not_public_file_envelope')
          try:b=base64.b64decode(j['value'],validate=True)
          except binascii.Error:raise RuntimeError('not_public_file_envelope')
          if len(b)>12_000_000:raise RuntimeError('bounded_decoded_size')
          item['response_format']='base64_file'
        if b.startswith(b'PK\x03\x04'):
          with zipfile.ZipFile(io.BytesIO(b)) as z:
            files=[f for f in z.infolist() if not f.is_dir() and f.filename.lower().endswith('.csv')]
            item['archive_csv_members']=[{'name':f.filename,'bytes':f.file_size} for f in files][:30]
            exact=[f for f in files if Path(f.filename).name.casefold()==(code+'_CSV_PT.csv').casefold()]
            selected=exact[0] if len(exact)==1 else files[0] if len(files)==1 else None
            bound=50_000_000 if code=='IndI_P002' else 12_000_000
            if selected is None or selected.file_size>bound or selected.flag_bits&1:raise RuntimeError('no_safe_bounded_portuguese_csv_in_zip')
            item['archive_member']=selected.filename
            b=z.read(selected)
        if b.lstrip().startswith(b'<'):raise RuntimeError('html_or_xml_not_an_authorized_file_download')
        t=None;enc=None
        for e in ('utf-8-sig','utf-16','utf-16-le','utf-16-be','cp1252'):
          try:
            tt=b.decode(e)
            if '\x00' not in tt and not tt.lstrip().startswith(('<','{','[')) and '\n' in tt:t,enc=tt,e;break
          except UnicodeError:pass
        if t is None:raise RuntimeError('not_csv_export')
        # Some CSV exports begin with an Excel delimiter hint.
        lines=t.splitlines()
        if lines[0].lower().startswith('sep='):lines=lines[1:]
        t='\n'.join(lines)
        dia=csv.Sniffer().sniff(t[:16384],delimiters=';,\t')
        r=csv.reader(io.StringIO(t),dialect=dia)
        fields=next(r);nf=[norm(f) for f in fields]
        if len(fields)<3 or len(set(nf))!=len(nf):raise RuntimeError('invalid_headers')
        if any(re.search(r'email|nif|morada|endereco|latitude|longitude|subscriber.?id|customer.?id',f) for f in nf):raise RuntimeError('unexpected_sensitive_columns')
        rows=0;bad=0;num=0;norte_rows=0;yearset=set();geos=set();missing=0
        geoidx=[i for i,f in enumerate(nf) if re.search(r'nuts|concelho|municip|regiao|geogra|territori|distrito|localiza|geo\b',f)]
        periodidx=[i for i,f in enumerate(nf) if re.search(r'period|ano\b|trimestr|year|data\b|date',f)]
        valueidx=[i for i,f in enumerate(nf) if re.search(r'valor|value|observa|resultado|taxa|numero|unidade',f)]
        for row in r:
          if not any(row):continue
          rows+=1
          if len(row)!=len(fields):bad+=1;continue
          cells=[norm(x) for x in row]
          if any(x=='norte' or x=='pt11' or x=='pt1a' or x.startswith('norte (') for x in cells):norte_rows+=1
          for i in geoidx:
            if len(geos)<10000:geos.add(cells[i])
          for i in periodidx:
            yearset.update(re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)',cells[i]))
          num+=sum(bool(re.fullmatch(r'[-+]?\d[\d .,]*(?:%)?',x)) for x in cells)
          if valueidx:missing+=any(not cells[i] for i in valueidx)
        if rows<10 or bad or num<rows:raise RuntimeError('invalid_csv_shape_or_values')
        prof={'format':'CSV','fields':fields,'encoding':enc,'delimiter':dia.delimiter,'rows':rows,'irregular_rows':bad,'numeric_cells':num,'norte_literal_rows':norte_rows,'geographical_fields':[fields[i] for i in geoidx],'distinct_geographical_values':len(geos),'period_fields':[fields[i] for i in periodidx],'years':sorted(yearset),'value_fields':[fields[i] for i in valueidx],'rows_with_blank_value_fields':missing}
        item.update({'state':'ACQUIRED_STRUCTURAL_VALIDATED','profile':prof,'resolved_url':u})
        assets.append(write_asset(work,'stat-anacom-'+code+'__producer-export.csv',b,u,'CSV','source_native_public_statistics',prof))
      except Exception as e:item.update({'state':'HOLD','error':failure(e)})
      info['results'].append(item)
    info['datasets_acquired']=len(assets);info['state']='ACQUIRED_VALIDATED' if len(assets)==(1 if only else len(cases)) else ('ACQUIRED_PARTIAL' if assets else 'HOLD_OPEN_CSV')
    assets.append(receipt(work,'stat-anacom-open',info,portal));return assets,info


def main(batch):
    token=os.environ.get('MN_PRIVATE_SINK_TOKEN','')
    if not token or req('GET',f'{API}/repos/{REPO}',token).json().get('private') is not True:raise RuntimeError('private_sink_unavailable')
    if batch=='readback':return copy_private_manifests()
    calls={'ipic':ipic,'desi':desi,'icnf':icnf,'geo-fixed':lambda w:geo(w,'geo-fixed'),'geo-mobile':lambda w:geo(w,'geo-mobile'),'geo-satellite':lambda w:geo(w,'geo-satellite'),'anacom-reports':anacom_reports,'stat-open':stat_open,'stat-coverage':lambda w:stat_open(w,'IndI_P002')}
    if batch not in calls:raise RuntimeError('invalid_batch')
    with tempfile.TemporaryDirectory(prefix='mn-resistance-') as tmp:
      work=Path(tmp);assets,info=calls[batch](work)
      sig=hashlib.sha256(json.dumps(sorted([{'name':a['asset_name'],'sha256':a['sha256'],'bytes':a['bytes']} for a in assets],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
      tag=f'mn-preintake-digital-resistance-{batch}-{sig[:20]}'
      rel=create_release(REPO,tag,token,target=TARGET,name='MN resistance recovery — '+batch,body='Private pre-intake. Candidate/data/receipt states specified in manifest; no canonical changes or publication.')
      uploaded=[]
      for a in assets:
        rr=upload_or_verify(REPO,rel,Path(a['_path']),a['asset_name'],token,a['sha256'],a['bytes'])
        uploaded.append({**{k:v for k,v in a.items() if k!='_path'},'candidate':batch,'asset_id':rr['id'],'release_asset':rr['name'],'readback_sha256_verified':True})
      manifest={'schema':'mn-preintake-private-batch-v1','batch':'resistance-'+batch,'state':'PRIVATE_ASSETS_READBACK_PASS','repository':REPO,'target_commit':TARGET,'release_id':rel['id'],'tag':tag,'source_assets_signature':sig,'started_or_verified_at':timestamp(),'acquisition_code_commit':os.environ.get('GITHUB_SHA'),'workflow_run_id':os.environ.get('GITHUB_RUN_ID'),'workflow_run_attempt':os.environ.get('GITHUB_RUN_ATTEMPT'),'request_id':'preintake-digital-resistance-'+batch+'-'+str(os.environ.get('GITHUB_RUN_ID')),'results':[{'candidate':batch,'state':info['state'],'metadata':info,'asset_count':len(assets)}],'assets':uploaded,'canonical_mutation':False,'public_redistribution':False}
      prior=next((x for x in req('GET',f'{API}/repos/{REPO}/releases/{rel["id"]}/assets?per_page=100',token).json() if x['name']=='batch-manifest.json'),None)
      if prior:
        old=req('GET',f'{API}/repos/{REPO}/releases/assets/{prior["id"]}',token,headers={'Accept':'application/octet-stream'}).json()
        if old.get('source_assets_signature')!=sig:raise RuntimeError('manifest_conflict')
      else:
        p=work/'batch-manifest.json';p.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        upload_or_verify(REPO,rel,p,p.name,token,sha256(p),p.stat().st_size)
      print('RESISTANCE '+batch+': '+info['state']+' RELEASED_PRIVATE tag='+tag+' assets='+str(len(assets))+' verified_manifest=1',flush=True)
if __name__=='__main__':
    try:main(sys.argv[1])
    except Exception as e:
      print('RESISTANCE_FAILED '+type(e).__name__,flush=True);raise SystemExit(1)

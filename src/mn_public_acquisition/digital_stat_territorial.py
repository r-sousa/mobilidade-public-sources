"""QA of preserved public STAT ANACOM tables (private runner only).
No re-download of already preserved statistics, no levels inferred by numeric observations.
"""
import csv, hashlib, io, json, os, re, sys, unicodedata, zipfile
from collections import Counter,defaultdict
from pathlib import Path
from urllib.parse import urljoin,urlparse
from html.parser import HTMLParser
import openpyxl
from mn_public_acquisition.digital_resistance_recovery import public_get, failure, write_asset, receipt
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_preintake_batch import API,REPO,req,copy_private_manifests
LAU_PAGE='https://ec.europa.eu/eurostat/web/nuts/local-administrative-units'
DGT25='https://www.dgterritorio.gov.pt/sites/default/files/ficheiros-cartografia/Areas_Freg_Mun_Dist_Pais_CAOP2025.zip'
DGT23='https://www.dgterritorio.gov.pt/sites/default/files/ficheiros-cartografia/InfExtra_Municipios_Freguesias_CAOP2023.zip'
EXPECTED=['IndI_P002','IndI_P208','IndI_P210','IndI_P014','IndI_P213','IndI_P217','IndI_P220']
def norm(x):return ''.join(c for c in unicodedata.normalize('NFKD',str(x if x is not None else '').strip().casefold()) if not unicodedata.combining(c))
def compact(x):return re.sub(r'[^a-z0-9]','',norm(x))
def code(x):
    s=str(x or '').strip().upper()
    if re.fullmatch(r'\d+\.0',s):s=s[:-2]
    return s
def mun_code(x,allow_parish=False):
    s=code(x).removeprefix('PT').strip()
    if re.fullmatch(r'\d{3,4}',s) and int(s)>0:return s.zfill(4)
    if allow_parish and re.fullmatch(r'\d{5,6}',s):return s.zfill(6)[:4]
    return ''
def nuts_code(x,level):
    s=code(x)
    if re.fullmatch(r'PT[A-Z0-9]{'+str(level)+'}',s):return s
    if re.fullmatch(r'[A-Z0-9]{'+str(level)+'}',s) and not re.fullmatch(r'0+',s) and s not in ('NA','NAN'):return 'PT'+s
    return ''
def write_json(work,name,data,source,role):
    return write_asset(work,name,(json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode(),source,'JSON',role)
class Links(HTMLParser):
    def __init__(self):super().__init__();self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            u=dict(attrs).get('href')
            if u:self.links.append(u)
def zip_files(b):
    with zipfile.ZipFile(io.BytesIO(b)) as z:
      items=[f for f in z.infolist() if not f.is_dir() and f.filename.lower().endswith(('.xlsx','.xls','.csv','.txt')) and not f.flag_bits&1 and f.file_size<=80_000_000]
      if len(items)>25:raise RuntimeError('reference_archive_member_count')
      return [(f.filename,z.read(f)) for f in items]
def all_rows(b,name):
    if name.lower().endswith('.xls'):
        import xlrd
        w=xlrd.open_workbook(file_contents=b,on_demand=True)
        for sh in w.sheets():
            yield sh.name,(tuple(sh.row_values(i)) for i in range(sh.nrows))
    elif name.lower().endswith('.xlsx') or b.startswith(b'PK\x03\x04'):
        w=openpyxl.load_workbook(io.BytesIO(b),read_only=True,data_only=True)
        for sh in w:
            if sh.max_row and sh.max_row>500000:continue
            yield sh.title,sh.iter_rows(values_only=True)
    else:
        t=None
        for e in ('utf-8-sig','cp1252'):
            try:t=b.decode(e);break
            except UnicodeError:pass
        if t:
            d=csv.Sniffer().sniff(t[:8192],delimiters=';,\t')
            yield name,csv.reader(io.StringIO(t),dialect=d)
def infer_reference(data,name,kind):
    out={};profiles=[];conflicts=[]
    for sheet,rowiter in all_rows(data,name):
      if kind.startswith('LAU') and norm(sheet) not in ('pt','portugal'):continue
      if kind.startswith('DGT') and 'municip' not in norm(sheet):continue
      header=None;indexes={};local={};n=0;sample=[];parish_codes=set();raw_codes=[]
      for row in rowiter:
        n+=1
        if n<=7:sample.append([str(x)[:90] if x is not None else '' for x in row[:14]])
        if header is None:
          if n>25:break
          hh=[compact(x) for x in row]
          def choose(pred):return next((i for i,h in enumerate(hh) if pred(h)),None)
          mi=choose(lambda h:h in ('laucod','laucode','lauid','lau','lau2code','natcode','dtmn','dico','dtmnfr','dicofre','codigoconcelho','codmunicipio','codigomunicipio','codconcelho','codigomunicipal','codigo'))
          ni=choose(lambda h:h in ('nuts3cod','nuts3','nutsiii','nuts3code','nutsiiicode','codigonutsiii','codnutsiii','nuts32024','nuts32021','nuts2024','nuts2021') or ('nuts3' in h and 'name' not in h and 'label' not in h and 'dsg' not in h))
          mn=choose(lambda h:h in ('launame','launameen','launamenational','launamelatin','lau2name','municipiodsg','designacaomunicipio','municipio','concelho','nomemunicipio','nomeconcelho','nomelau','name'))
          # DGT table often has code and name columns, or labels only. Preserve both for QA.
          n2=choose(lambda h:h in ('nuts2dsg','nutsii','nuts2','nome nuts ii','nuts2name','nutsiinome','nuts2label'))
          n3n=choose(lambda h:h in ('nuts3dsg','nuts3name','nutsiiinome','nuts3label','nomenutsiii','nomenuts3'))
          cc=choose(lambda h:h in ('cntrcode','countrycode','country','countryid','cntrid'))
          if mi is not None and (ni is not None or mn is not None) and (mn is not None or 'pt'==norm(sheet) or 'portugal' in norm(sheet) or cc is not None):
              header=hh;indexes={'mun':mi,'n3':ni,'name':mn,'n2':n2,'n3name':n3n,'country':cc}
          continue
        def v(key):
            i=indexes.get(key);return row[i] if i is not None and i<len(row) else None
        country=code(v('country'))
        if country and country not in ('PT','PRT','PORTUGAL'):continue
        n3=nuts_code(v('n3'),3)
        if kind.startswith('LAU') and not (n3.startswith('PT') and (country in ('PT','PRT','PORTUGAL') or norm(sheet) in ('pt','portugal') or code(v('n3')).startswith('PT'))):continue
        raw=code(v('mun')).removeprefix('PT')
        if len(raw_codes)<10:raw_codes.append(raw)
        parish_like=bool(re.fullmatch(r'\d{5,6}',raw))
        if parish_like:parish_codes.add(raw.zfill(6))
        m=mun_code(v('mun'),allow_parish=True)
        if not m:continue
        label='' if parish_like and kind.startswith('LAU') else str(v('name') or '').strip()
        n2label=str(v('n2') or '').strip()
        n3label=str(v('n3name') or (v('n3') if not n3 else '') or '').strip()
        key={'name':label,'nuts3':n3,'nuts2':n3[:4] if n3 else nuts_code(v('n2'),2),'nuts2_label':n2label,'nuts3_label':n3label}
        if m in local and local[m]!=key:
            conflicts.append({'municipality':m,'sheet':sheet});continue
        local[m]=key
      profiles.append({'sheet':sheet,'header':header,'municipalities':len(local),'indices':indexes,'raw_code_sample':raw_codes,'distinct_parish_codes':len(parish_codes),'initial_rows_sample':sample if not header or not local else []})
      # Only accept a fully enumerated Portugal municipal crosswalk, and not a parish-named table.
      if len(local)==308 and not any(x['sheet']==sheet for x in conflicts):
        if len([v for v in local.values() if v['nuts3']])==308 or kind.startswith('DGT'):
            if not out or sum(bool(x['nuts3']) for x in local.values())>sum(bool(x['nuts3']) for x in out.values()):out=local
    return out,profiles,conflicts[:20]
def refs(work):
    urls={}
    try:
        b,u,c=public_get(LAU_PAGE,max_bytes=5000000);p=Links();p.feed(b.decode('utf-8','replace'))
        for x in p.links:
            full=urljoin(u,x);s=full.lower()
            if urlparse(full).hostname=='ec.europa.eu' and 'lau' in s and '.xlsx' in s:
                if re.search(r'lau[-_ ]?2024',s) and 'nuts-2024' in s:urls['LAU_2024']=full
                if re.search(r'lau[-_ ]?2023',s) and 'nuts-2021' in s:urls['LAU_2021']=full
    except Exception:pass
    urls.setdefault('LAU_2021','https://ec.europa.eu/eurostat/documents/345175/501971/EU-27-LAU-2023-NUTS-2021.xlsx')
    # Published URL from the official DGT CAOP version table, a non-geometric admin reference.
    urls.update({'DGT_2025':DGT25,'DGT_2023':DGT23})
    rmap={};info=[];assets=[]
    for k,url in urls.items():
      rec={'reference':k,'source_url':url}
      try:
        b,u,c=public_get(url,max_bytes=40000000);rec['source_sha256']=hashlib.sha256(b).hexdigest();rec['bytes']=len(b)
        if k.startswith('DGT'):
            with zipfile.ZipFile(io.BytesIO(b)) as z:rec['archive_member_names']=[x.filename for x in z.infolist()][:35]
            members=zip_files(b)
        else:members=[(k+'.xlsx',b)]
        best={};prof=[];conf=[]
        for name,data in members:
            try: mm,pp,cc=infer_reference(data,name,k);prof+=pp;conf+=cc
            except Exception as e:prof.append({'member':name,'error':failure(e)});continue
            if len(mm)==308 and (not best or sum(bool(v['nuts3']) for v in mm.values())>sum(bool(v['nuts3']) for v in best.values())):best=mm
        rec.update({'profiles':prof,'conflicts_sample':conf[:20],'municipalities':len(best),'with_nuts3_codes':sum(bool(v['nuts3']) for v in best.values())})
        if len(best)==308:
            rmap[k]=best;rec['state']='REFERENCE_308_VALIDATED'
            assets.append(write_json(work,'crosswalk-'+k+'.json',{'source_url':u,'source_sha256':rec['source_sha256'],'reference':k,'municipalities':best},u,'derived_reference_crosswalk'))
        else:rec['state']='HOLD_REFERENCE_PARSE'
      except Exception as e:rec.update({'state':'HOLD_REFERENCE','error':failure(e)})
      info.append(rec)
    return rmap,info,assets
def get_existing(token):
    out={};rels=req('GET',f'{API}/repos/{REPO}/releases?per_page=100',token).json()
    for r in rels:
      if not r['tag_name'].startswith(('mn-preintake-digital-resistance-stat-open-','mn-preintake-digital-resistance-stat-coverage-','mn-preintake-digital-resistance-ipic-')):continue
      m=next((x for x in r['assets'] if x['name']=='batch-manifest.json'),None)
      if not m:continue
      body=req('GET',f'{API}/repos/{REPO}/releases/assets/{m["id"]}',token,headers={'Accept':'application/octet-stream'}).content
      if len(body)!=m['size'] or hashlib.sha256(body).hexdigest()!=m['digest'].removeprefix('sha256:'):raise RuntimeError('manifest_hash_mismatch')
      mf=json.loads(body)
      for a in mf['assets']:
        match=re.fullmatch(r'stat-anacom-(IndI_P\d+)__producer-export\.csv',a['asset_name'])
        cd=match[1] if match else 'IPIC' if a['asset_name']=='ipic-global-2025__municipal-ranks.csv' else None
        if not cd:continue
        prior=out.get(cd)
        if prior and prior['asset']['sha256']!=a['sha256']:raise RuntimeError('source_versions_conflict')
        out[cd]={'asset':a,'release_tag':r['tag_name']}
    if set(EXPECTED)-set(out):raise RuntimeError('prior_stat_assets_not_found')
    return out
def fetch_private(token,entry):
    a=entry['asset'];b=req('GET',f'{API}/repos/{REPO}/releases/assets/{a["asset_id"]}',token,headers={'Accept':'application/octet-stream'}).content
    if len(b)!=a['bytes'] or hashlib.sha256(b).hexdigest()!=a['sha256']:raise RuntimeError('prior_asset_digest_mismatch')
    return b
def aggregate_label(x):
    s=norm(x)
    return s in ('','0','00','000','0000','-','--','na','n/a','nan','null','total','todos','todas','portugal','nacional','nao aplicavel','não aplicável','continente','pt','pt0') or bool(re.fullmatch(r'0+',s))
def check(work):
    token=os.environ.get('MN_PRIVATE_SINK_TOKEN','')
    prior=get_existing(token);rmap,refinfo,assets=refs(work)
    # Official mutually independent vintage-specific crosswalks, when successfully parsed.
    info={'state':'QA_PARTIAL','scope':'Readback seven original CSVs, test geography and key uniqueness; no summing levels or changing data','reference_results':refinfo,'sources':[],'ipic':None}
    refs_codes=set().union(*(set(x) for x in rmap.values())) if rmap else set()
    rows_summary=[];map_rows=set()
    for cd in EXPECTED:
      a=prior[cd];b=fetch_private(token,a)
      r=csv.DictReader(io.StringIO(b.decode('utf-8-sig')),delimiter='\t')
      fields=r.fieldnames or []
      keys=[x for x in fields if x!='Valor' and not x.lower().endswith('_ordem')]
      if not {'codigoConcelho','Ds_Regional_Concelhos','codigoNUTI','codigoNUTII','codigoNUTIII','NUTS_I','NUTS_II','NUTS_III','Id_Periodo','Valor'}<=set(fields):raise RuntimeError('source_schema_changed')
      counts=Counter();levels=defaultdict(Counter);municipalities=defaultdict(set);norte=defaultdict(set);join=defaultdict(Counter);territorials=defaultdict(set);mismatches=defaultdict(list);keyvals={};dupes=0;conflicts=0;n=0;unmatched=set();unresolved=set();periods=set();value_formats=Counter();period_muni=defaultdict(set);period_norte=defaultdict(set);period_grains=defaultdict(Counter)
      for row in r:
        n+=1;period=row['Id_Periodo'];periods.add(period);yrmatch=re.search(r'(?:19|20)\d{2}',period);yr=yrmatch[0] if yrmatch else 'UNKNOWN'
        rawm=row['codigoConcelho'];label=row['Ds_Regional_Concelhos'];m=mun_code(rawm)
        codes=[nuts_code(row[k],i) for i,k in enumerate(['codigoNUTI','codigoNUTII','codigoNUTIII'],1)]
        labels=[row[k] for k in ['NUTS_I','NUTS_II','NUTS_III']]
        if m and m in refs_codes:
          grain='municipality_verified_code';municipalities[yr].add(m);period_muni[period].add(m)
          if codes[1]=='PT11' or norm(labels[1])=='norte':norte[yr].add(m);period_norte[period].add(m)
          for ref,mm in rmap.items():
            rr=mm.get(m)
            if rr is None:join[(yr,ref)]['code_missing']+=1;continue
            join[(yr,ref)]['code_matched']+=1
            if rr['name'] and compact(rr['name'])==compact(label):join[(yr,ref)]['name_matches']+=1
            elif rr['name']:join[(yr,ref)]['name_mismatch']+=1
            if rr['nuts3']:
              if codes[2]==rr['nuts3']:join[(yr,ref)]['nuts3_matches']+=1
              elif not codes[2]:join[(yr,ref)]['nuts3_source_blank']+=1
              else:
                join[(yr,ref)]['nuts3_mismatch']+=1
                t=(m,codes[2],rr['nuts3'])
                if len(mismatches[ref])<25 and t not in mismatches[ref]:mismatches[ref].append(t)
            if rr['nuts2'] and codes[1]==rr['nuts2']:join[(yr,ref)]['nuts2_matches']+=1
            elif rr['nuts2'] and not codes[1]:join[(yr,ref)]['nuts2_source_blank']+=1
            elif rr['nuts2']:join[(yr,ref)]['nuts2_mismatch']+=1
            if rr['nuts2_label'] and norm(rr['nuts2_label'])==norm(labels[1]):join[(yr,ref)]['nuts2_label_matches']+=1
            if rr['nuts3_label'] and norm(rr['nuts3_label'])==norm(labels[2]):join[(yr,ref)]['nuts3_label_matches']+=1
          map_rows.add((cd,yr,m,label,*codes,*labels))
        elif m and not aggregate_label(rawm) and not aggregate_label(label):
          grain='municipality_unverified_code';unmatched.add((rawm,label))
        elif aggregate_label(rawm) or aggregate_label(label):
          active=[i+1 for i,(c,l) in enumerate(zip(codes,labels)) if c and (not aggregate_label(l) or (i==0 and c=='PT1' and norm(l)=='continente'))]
          grain='nuts'+str(max(active))+'_aggregate' if active else 'national_or_unspecified_aggregate'
          territorial=tuple([*codes,*labels])
          territorials[grain].add(territorial)
        else:
          grain='unresolved_geography';unresolved.add((rawm,label))
        levels[yr][grain]+=1;counts[grain]+=1;period_grains[period][grain]+=1
        k=tuple(row[x] for x in keys);v=row['Valor']
        if k in keyvals:
            dupes+=1;conflicts+=keyvals[k]!=v
        else:keyvals[k]=v
        value_formats['numeric' if re.fullmatch(r'[-+]?\d[\d .,]*(?:%)?',v.strip()) else 'blank' if not v.strip() else 'non_numeric_marker']+=1
      summary={'indicator_code':cd,'release_tag':a['release_tag'],'source_sha256':a['asset']['sha256'],'rows':n,'periods':sorted(periods),'key_fields_excluding_order_and_value':keys,'duplicates':dupes,'conflicting_duplicate_values':conflicts,'value_format_counts':dict(value_formats),'geography_grain_counts':dict(counts),'per_year':[{'year':yr,'rows_by_grain':dict(c),'verified_municipality_count':len(municipalities[yr]),'norte_municipality_count':len(norte[yr])} for yr,c in sorted(levels.items())],
        'per_period':[{'period':p,'verified_municipality_count':len(period_muni[p]),'norte_municipality_count':len(period_norte[p]),'rows_by_grain':dict(g)} for p,g in sorted(period_grains.items())], 'verified_unique_municipalities':len(set().union(*municipalities.values())) if municipalities else 0,'verified_unique_norte_municipalities':len(set().union(*norte.values())) if norte else 0,'reference_comparisons':[{'year':yr,'reference':ref,**dict(c)} for (yr,ref),c in sorted(join.items())],
        'reference_code_mismatch_sample':dict(mismatches),'unmatched_municipal_codes_sample':sorted(unmatched)[:30],'unmatched_distinct_count':len(unmatched),'unresolved_geographies_sample':sorted(unresolved)[:30],'aggregate_code_label_examples':{g:sorted(v)[:20] for g,v in territorials.items()}}
      info['sources'].append(summary)
      for c in summary['per_year']:rows_summary.append([cd,c['year'],c['verified_municipality_count'],c['norte_municipality_count'],json.dumps(c['rows_by_grain'],ensure_ascii=False)])
    # Crosswalk candidate for IPIC: exact normalized names only; leave ambiguity unresolved.
    if 'IPIC' in prior and rmap:
      rm=max(rmap.values(),key=lambda m:sum(bool(v['name']) for v in m.values()))
      byname=defaultdict(list)
      for k,v in rm.items():
        if v['name']:byname[norm(v['name'])].append(k)
      rr=csv.DictReader(io.StringIO(fetch_private(token,prior['IPIC']).decode('utf-8-sig')))
      ir=[]
      for row in rr:
        name=row['municipality_report_name'];cand=byname[norm(name)];ir.append({'municipality_report_name':name,'code':cand[0] if len(cand)==1 else None,'matches':len(cand)})
      info['ipic']={'rows':len(ir),'exact_unique_name_matches':sum(x['matches']==1 for x in ir),'unmatched_or_ambiguous':[x for x in ir if x['matches']!=1]}
      assets.append(write_json(work,'ipic-municipality-crosswalk-candidate.json',ir,LAU_PAGE,'derived_reference_candidate'))
    out=io.StringIO();w=csv.writer(out);w.writerow(['indicator','year','verified_municipalities','verified_norte_municipalities','counts_by_grain_json']);w.writerows(rows_summary)
    assets.append(write_asset(work,'stat-anacom-territorial-per-year.csv',out.getvalue().encode(),LAU_PAGE,'CSV','derived_qa_summary',{'rows':len(rows_summary)}))
    out=io.StringIO();w=csv.writer(out);w.writerow(['indicator','year','municipality_code','municipality_name','nuts1_code','nuts2_code','nuts3_code','nuts1_label','nuts2_label','nuts3_label']);w.writerows(sorted(map_rows))
    assets.append(write_asset(work,'stat-anacom-observed-territorial-crosswalk.csv',out.getvalue().encode(),LAU_PAGE,'CSV','derived_qa_crosswalk',{'rows':len(map_rows)}))
    info['state']='QA_VERIFIED_SOURCE_STRUCTURE_AND_REFERENCE' if rmap and len(info['sources'])==7 and all(x['verified_unique_municipalities']>0 for x in info['sources']) else 'QA_PARTIAL'
    assets.append(receipt(work,'stat-anacom-territorial-qa',info,LAU_PAGE))
    return assets,info
if __name__=='__main__':
    try:
        if sys.argv[1]=='readback':copy_private_manifests()
        elif sys.argv[1]=='territorial-qa':preserve('territorial-qa',check)
        else:raise RuntimeError('invalid_batch')
    except Exception as e:
        print('RESISTANCE_FAILED '+type(e).__name__,flush=True);raise SystemExit(1)

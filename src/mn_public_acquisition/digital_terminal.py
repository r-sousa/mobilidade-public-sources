"""Bounded public aggregate acquisition and private-only data structural QA."""
import collections,csv,gzip,hashlib,io,json,math,os,re,sqlite3,sys,zipfile
from pathlib import Path
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,write_asset,receipt,failure
from mn_public_acquisition.digital_preintake_batch import API,REPO,req,udata,official_url,OPEN_LICENSES,copy_private_manifests
TOKEN=os.environ.get('MN_PRIVATE_SINK_TOKEN','')
def releases():
    for page in range(1,5):
        rr=req('GET',f'{API}/repos/{REPO}/releases?per_page=100&page={page}',TOKEN).json()
        for r in rr:
            if r['tag_name'].startswith('mn-preintake-digital-'):yield r
        if len(rr)<100:break
def get(a):
    b=req('GET',f'{API}/repos/{REPO}/releases/assets/{a["id"]}',TOKEN,headers={'Accept':'application/octet-stream'}).content
    if len(b)!=a['size'] or a.get('digest')!='sha256:'+hashlib.sha256(b).hexdigest():raise RuntimeError('readback_digest_mismatch')
    return b
def manifests(prefixes):
    for r in releases():
        if not any(r['tag_name'].startswith('mn-preintake-digital-'+p) for p in prefixes):continue
        assets={a['id']:a for a in req('GET',f'{API}/repos/{REPO}/releases/{r["id"]}/assets?per_page=100',TOKEN).json()}
        m=next((x for x in assets.values() if x['name']=='batch-manifest.json'),None)
        if not m:continue
        j=json.loads(get(m))
        if j['tag']!=r['tag_name']:raise RuntimeError('tag_mismatch')
        yield j,assets
def attendance(work,part):
    slug='atendimentos-de-servicos-publicos'
    url='https://dados.gov.pt/api/1/datasets/'+slug+'/'
    seen={a['resource_id'] for m,_ in manifests(['udata-services-','udata-service-retry-']) for a in m['assets'] if a.get('candidate')==slug and a.get('resource_id')}
    raw,_,_=public_get(url,max_bytes=5_000_000);m=json.loads(raw)
    lic=m.get('license');lic=(lic.get('id') or lic.get('slug')) if isinstance(lic,dict) else lic
    if str(lic).lower() not in OPEN_LICENSES:raise RuntimeError('license_gate')
    eligible=sorted(str(a['id']) for a in m['resources'] if str(a.get('format','')).lower().strip('.') in ('csv','xlsx','json') and official_url(a.get('url') or '') and isinstance(a.get('filesize'),int) and 0<a['filesize']<=100_000_000)
    missing=sorted(set(eligible)-seen); selected=set(missing[part*24:(part+1)*24])
    rows,info=udata(slug,'service-daily',work,only_ids=selected) if selected else ([],{})
    got={a.get('resource_id') for a in rows}
    info.update({'state':'ACQUIRED_VALIDATED' if selected<=got else 'ACQUIRED_PARTIAL' if got else 'HOLD','dataset':slug,'license':lic,'inventory_eligible':len(eligible),'already_preserved':len(seen&set(eligible)),'missing_before':len(missing),'selected_ids':sorted(selected),'preserved_ids':sorted(got-{None}),'failed_ids':sorted(selected-got),'unbounded_or_other_format':len(m['resources'])-len(eligible)})
    return rows+[receipt(work,'attendance-'+str(part),info,url)],info
def json_qa(b):
    j=json.loads(b)
    if isinstance(j,dict) and 'dimension' in j and 'value' in j:
        ids=j['id'];size=j['size'];dim=j['dimension'];n=math.prod(size)
        codes={}
        for d,s in zip(ids,size):
            ix=dim[d]['category']['index'];v=sorted(ix,key=ix.get) if isinstance(ix,dict) else ix
            if len(v)!=s or len(set(v))!=s or (isinstance(ix,dict) and sorted(ix.values())!=list(range(s))):raise RuntimeError('dimension_index_invalid')
            codes[d]=v
        def valid(x):
            return len(x)==n if isinstance(x,list) else all(str(k).isdigit() and 0<=int(k)<n for k in x) if isinstance(x,dict) else False
        vals=j['value'];statuses=j.get('status',{})
        if not valid(vals) or (statuses and not valid(statuses)):raise RuntimeError('jsonstat_invalid')
        return {'type':'JSON-stat','cube_size':n,'present':sum(v is not None for v in (vals.values() if isinstance(vals,dict) else vals)),'dimensions':{d:len(v) for d,v in codes.items()},'geo':codes.get('geo',[]),'time':codes.get('time',[]),'units':codes.get('unit',[]),'flag_count':len(statuses),'code_index_valid':True,'label':j.get('label')}
    a=j[0] if isinstance(j,list) and j and isinstance(j[0],dict) else j
    if isinstance(a,dict):
        d=next((v for k,v in a.items() if k.lower()=='dados' and isinstance(v,dict)),None)
        if d is not None:
            counts={};dupes=0;geos=set();fields=set();nulls=0
            for period,rows in d.items():
                if not isinstance(rows,list):continue
                keys=set();counts[period]=len(rows)
                for row in rows:
                    if not isinstance(row,dict):raise RuntimeError('ine_invalid_record')
                    fields.update(row)
                    key=tuple(sorted((k,str(v)) for k,v in row.items() if k.lower()=='geocod' or re.fullmatch('dim[0-9]+',k,re.I)))
                    if key and key in keys:dupes+=1
                    keys.add(key);geos.add(str(row.get('geocod',row.get('GeoCod',''))))
                    if row.get('valor') in (None,''):nulls+=1
            return {'type':'INE','period_counts':counts,'geo_count':len(geos), 'fields':sorted(fields),'duplicate_period_geo_dim_keys':dupes,'blank_valor':nulls}
        return {'type':'JSON','keys':list(a)[:60]}
    return {'type':'JSON','top_level':type(j).__name__,'count':len(j) if isinstance(j,list) else None}
def csv_qa(b):
    for enc in ('utf-8-sig','cp1252'):
        try:t=b.decode(enc);break
        except UnicodeDecodeError:pass
    dia=csv.Sniffer().sniff(t[:16384],delimiters=';,|\t,')
    r=csv.reader(io.StringIO(t),dia);head=next(r);n=bad=dupes=0;nulls=[0]*len(head);keys=set()
    dims=[i for i,k in enumerate(head) if re.search(r'(^|[_ ])(geo|country|region|year|period|time|indicator|unit|breakdown|dimension|municipality|municipio|ano|nuts|code)([_ ]|$)',k,re.I) and not re.search('label|name|nome|descr',k,re.I)]
    samples={head[i]:set() for i in dims}
    for row in r:
        if not row:continue
        n+=1
        if len(row)!=len(head):bad+=1;continue
        for i,v in enumerate(row):
            if not v.strip():nulls[i]+=1
        for i in dims:
            if len(samples[head[i]])<600:samples[head[i]].add(row[i])
        if dims:
            key=tuple(row[i] for i in dims)
            if key in keys:dupes+=1
            keys.add(key)
    return {'type':'CSV','columns':head,'rows':n,'irregular_rows':bad,'nulls':dict(zip(head,nulls)),'candidate_dimension_columns':[head[i] for i in dims],'candidate_key_duplicates':dupes,'dimension_values':{k:sorted(v)[:600] for k,v in samples.items()},'candidate_key_not_certified':True}
def xlsx_qa(b):
    import openpyxl
    w=openpyxl.load_workbook(io.BytesIO(b),read_only=True,data_only=True)
    out=[]
    try:
        for s in w:
            count=0;first=[]
            for row in s.iter_rows(values_only=True):
                if not any(x is not None for x in row):continue
                count+=1
                if len(first)<3:first.append([str(x)[:120] if x is not None else None for x in row[:40]])
            out.append({'sheet':s.title,'nonempty_rows':count,'max_column':s.max_column,'top_rows_header_candidates':first})
    finally:w.close()
    return {'type':'XLSX','sheets':out,'header_and_semantic_key_not_certified':True}
def qa(work,batch):
    prefixes={'qa-euro':['eurostat-','eu-workbooks-','resistance-desi-','resistance-effis-'],'qa-ine':['ine-'],'qa-service':['udata-services-','udata-service-retry-','udata-territory-','crosswalk-']}[batch]
    reports=[]
    for m,assets in manifests(prefixes):
        for a in m['assets']:
            if a.get('role')=='technical_receipt':continue
            f=str(a.get('format','')).lower()
            if f not in ('json','json-stat/json','csv','xlsx'):continue
            q={'release_tag':m['tag'],'asset_id':a['asset_id'],'asset_name':a['asset_name'],'sha256':a['sha256'],'candidate':a.get('candidate')}
            try:
                entry=assets[a['asset_id']]
                if entry['size']!=a['bytes'] or entry.get('digest')!='sha256:'+a['sha256']:raise RuntimeError('manifest_asset_mismatch')
                b=get(entry)
                q['profile']=json_qa(b) if f in ('json','json-stat/json') else csv_qa(b) if f=='csv' else xlsx_qa(b)
                q['state']='HASH_AND_STRUCTURE_PASS'
            except Exception as e:q['state']='HOLD';q['error']=failure(e)
            reports.append(q)
    info={'state':'QA_STRUCTURAL_COMPLETE' if reports and all(x['state']=='HASH_AND_STRUCTURE_PASS' for x in reports) else 'QA_PARTIAL','assets_tested':len(reports),'counts':dict(collections.Counter(x['state'] for x in reports)),'scope':'Full native-byte readback with structural and observed dimensional profiles; no cross-product semantic equivalence, unit inference or geographic interpolation.'}
    return [write_asset(work,batch+'__asset-qa.json',(json.dumps(reports,ensure_ascii=False,indent=2)+'\n').encode(),'private source release assets','JSON','derived_qa_summary',info)],info
def geopackage(work):
    url='https://geo2.dgterritorio.gov.pt/caop/CAOP_Continente_2025-gpkg.zip'
    info={'producer':'DGT','edition':'CAOP 2025','scope':'administrative reference, distinct from previous editions','source':url,'license':'official DGT published data; internal only'}
    rows=[]
    try:
        b,u,c=public_get(url,max_bytes=400_000_000)
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            gp=[x for x in z.infolist() if x.filename.lower().endswith('.gpkg') and x.file_size<=1_500_000_000]
            if not gp:raise RuntimeError('no_bounded_gpkg')
            layers=[]
            for n,x in enumerate(gp):
                p=work/f'caop-{n}.gpkg'
                with z.open(x) as src,p.open('wb') as dst:
                    import shutil
                    shutil.copyfileobj(src,dst)
                db=sqlite3.connect(f'file:{p}?mode=ro',uri=True)
                try:
                    for tbl,typ,srs in db.execute('select table_name,data_type,srs_id from gpkg_contents'):
                        if not re.fullmatch(r'[\w -]+',tbl):raise RuntimeError('unexpected_table_name')
                        count=db.execute('select count(*) from "'+tbl+'"').fetchone()[0]
                        layers.append({'table':tbl,'type':typ,'srs_id':srs,'records':count})
                finally:db.close();p.unlink()
        if not layers:raise RuntimeError('no_layers')
        info.update({'state':'ACQUIRED_VALIDATED','layers':layers,'bytes':len(b)})
        rows.append(write_asset(work,'caop-continent-2025__native.zip',b,u,'ZIP','source_native',{'layers':layers}))
    except Exception as e:info.update({'state':'HOLD','error':failure(e)})
    return rows+[receipt(work,'caop-2025',info,url)],info
def main(k):
    if k=='readback':return copy_private_manifests()
    if k.startswith('attendance-'):return preserve('terminal-'+k,lambda w:attendance(w,int(k[-1])))
    if k.startswith('qa-'):return preserve('terminal-'+k,lambda w:qa(w,k))
    if k=='caop-2025':return preserve('terminal-'+k,geopackage)
    raise RuntimeError('invalid_batch')
if __name__=='__main__':
    try:main(sys.argv[1])
    except Exception as e:print('TERMINAL_FAILED '+type(e).__name__,flush=True);raise SystemExit(1)

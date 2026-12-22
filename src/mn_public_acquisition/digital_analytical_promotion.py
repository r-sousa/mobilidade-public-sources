"""Build qualified internal consumer tables from preserved Mobilidade Norte assets.
No producer re-download, no public data output, and no authority/rights mutation.
Each table retains its producer's grain, source value and immutable lineage.
"""
import base64,collections,contextlib,csv,datetime,functools,gzip,hashlib,io,json,math,os,re,sys,unicodedata
from decimal import Decimal
from pathlib import Path
from mn_public_acquisition.digital_preintake_batch import API,REPO,req,headers
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import write_asset,receipt
from mn_public_acquisition.digital_stat_territorial import mun_code,nuts_code,norm,compact,aggregate_label

PIN='c519dc076315d359783020b419feaf2ae252c652'
BRANCH='mn-preintake-digital-20261221'
TOKEN=os.environ.get('MN_PRIVATE_SINK_TOKEN','')
ROOT='statistics/assessments/digital-preintake-20261221/receipts/'
def digest(x):return hashlib.sha256(x).hexdigest()
@functools.lru_cache(maxsize=256)
def gitbytes(path,ref=PIN):
    j=req('GET',f'{API}/repos/{REPO}/contents/{path}',TOKEN,params={'ref':ref}).json()
    return base64.b64decode(j['content'])
@functools.lru_cache(maxsize=80)
def manifest(n):return json.loads(gitbytes(f'statistics/source-sets/F{n}/manifest.json'))
def source(n):return manifest(n)['source_set_id']
def refs(n,role=None,contains=None):
    return [a for a in manifest(n)['preservation'].get('release_asset_records',[]) if (role is None or a['role']==role) and (contains is None or contains in a['asset_name'])]
def one(n,contains):
    a=refs(n,contains=contains);assert len(a)==1,(n,contains,len(a));return a[0]
@functools.lru_cache(maxsize=32)
def release_raw(asset_id,expected,byte_count):
    raw=req('GET',f'{API}/repos/{REPO}/releases/assets/{asset_id}',TOKEN,headers={'Accept':'application/octet-stream'}).content
    assert len(raw)==byte_count and digest(raw)==expected,'source_asset_hash_or_size'
    return raw
def raw(a):return release_raw(a['asset_id'],a['sha256'],a['bytes'])
def rows(a):return list(csv.DictReader(io.StringIO(raw(a).decode('utf-8-sig'))))
def glines(a):
    for line in gzip.decompress(raw(a)).splitlines():
        if line.strip():yield json.loads(line)
def jlines(raw):
    return [json.loads(x) for x in raw.splitlines() if x.strip()]
def provenance(a):return {k:a[k] for k in ('tag','asset_id','asset_name','sha256','bytes') if k in a}
def num(x,unit=None):
    s=str(x or '').replace('\u00a0',' ').replace('\u202f',' ').strip()
    if s.endswith('%'):s=s[:-1].strip()
    s=s.replace(' ','')
    if not re.fullmatch(r'[-+]?\d+(?:[.,]\d+)?',s):return None
    d=Decimal(s.replace(',','.'))
    if unit=='count' and d!=d.to_integral_value():return None
    return int(d) if d==d.to_integral_value() else float(d)
@functools.lru_cache(maxsize=1)
def territory():
    d=json.loads(raw(one(261,'crosswalk-DGT_2025.json')))['municipalities']
    assert len(d)==308
    norte={k:v for k,v in d.items() if v['nuts3'].startswith('PT11')}
    assert len(norte)==86 and len({v['nuts3'] for v in norte.values()})==8
    return d,norte
def name_lookup(mapping):
    a=collections.defaultdict(list)
    for k,v in mapping.items():a[compact(v['name'])].append(k)
    return {k:v[0] for k,v in a.items() if len(v)==1}
def emit(work,name,data,profile,role='qualified_internal_consumer_table'):
    assert data, 'empty_output'
    p=work/(name+'.jsonl.gz')
    with p.open('wb') as f,gzip.GzipFile(fileobj=f,mode='wb',mtime=0,compresslevel=5) as z:
        for x in data:z.write((json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(',',':'),default=str)+'\n').encode())
    b=p.read_bytes()
    assert len(jlines(gzip.decompress(b)))==len(data)
    return write_asset(work,p.name,b,'verified private canonical source manifests at '+PIN,'JSONL.gz',role,{**profile,'rows':len(data),'source_pin':PIN})
def municipal(work):
    out=[];results=[];d,norte=territory();lookup=name_lookup(d)
    for n in range(273,280):
      try:
        a=manifest(n)['project_reuse']['source_native_consumer_asset'];data=[];excluded=collections.Counter();names=set();per=collections.defaultdict(set);keys=set();unit='percent' if n==273 else 'count'
        for r in glines(a):
            di=r['native_dimensions'];co=mun_code(di.get('codigoConcelho'))
            if co not in norte:continue
            ref=norte[co]
            l=di.get('Ds_Regional_Concelhos','')
            if compact(l)!=compact(ref['name']):excluded['municipal_label_code_conflict']+=1;continue
            rawv=r['value_raw'];v=num(rawv,unit)
            if v is None or v<0 or (unit=='percent' and v>100):excluded['non_numeric_or_outside_unit_domain']+=1;continue
            p=di['Id_Periodo'];nc=nuts_code(di.get('codigoNUTIII'),3)
            key=(co,p,tuple(sorted((k,x) for k,x in di.items() if not k.lower().endswith('_ordem') and k not in ('Id_Periodo','codigoConcelho','Ds_Regional_Concelhos','codigoNUTI','codigoNUTII','codigoNUTIII','NUTS_I','NUTS_II','NUTS_III'))))
            assert key not in keys,'duplicate_semantic_key'
            keys.add(key);names.add(co);per[p].add(co)
            data.append({'source_set_id':source(n),'period_source':p,'geo_level':'municipality','municipality_code':co,'municipality':ref['name'],'nuts3_current_2024':ref['nuts3'],'nuts3_source':nc or None,'nuts3_source_vs_current':'MISSING_IN_SOURCE' if not nc else 'MATCH' if nc==ref['nuts3'] else 'DIFFERENT_NATIVE_VINTAGE_OR_LABEL','unit':unit,'value_raw':rawv,'value':v,'native_dimensions':di,'input_asset_id':a['asset_id']})
        profile={'source_set_id':source(n),'input':provenance(a),'municipalities':len(names),'periods':sorted(per),'per_period_municipalities':{p:len(x) for p,x in sorted(per.items())},'excluded':dict(excluded),'semantics':'Producer indicator and all source dimensions retained; current NUTS3 is a separate reference annotation, not a recast historical aggregate; no summing levels.'}
        out.append(emit(work,f'F{n}__municipal-norte',data,profile));results.append({'F':n,'state':'PASS','rows':len(data),'municipalities':len(names),'excluded':dict(excluded)})
      except Exception as e:results.append({'F':n,'state':'HOLD','error':type(e).__name__+': '+str(e)[:150]})
    for n in (299,302,303,304,273):
      try:
        aa=refs(n,'public_municipal_visual_table_transcription');assert aa
        candidates=collections.defaultdict(list);missing=collections.Counter();per=collections.defaultdict(set)
        for a in aa:
          for r in rows(a):
            label=r['municipality_producer_label'];co=lookup.get(compact(label))
            if not co:missing['unmatched_label']+=1;continue
            if co not in norte:continue
            p=r['period_label'];dim=r['dimension_selection'];v=num(r['raw_display_value'],'percent' if n==273 else 'per_100_inhabitants')
            if v is None or v<0 or (n==273 and v>100):missing['unparsed_or_invalid']+=1;continue
            candidates[(co,p,dim)].append((v,r,a))
        data=[];conflicts=0
        for (co,p,di),v in sorted(candidates.items()):
            if len({x[0] for x in v})!=1:conflicts+=1;continue
            per[p].add(co)
            data.append({'source_set_id':source(n),'period_source':p,'municipality_code':co,'municipality':norte[co]['name'],'nuts3_current_2024':norte[co]['nuts3'],'dimension_selection':di,'unit':'percent' if n==273 else 'accesses_per_100_inhabitants','value':v[0][0],'value_raw':v[0][1]['raw_display_value'],'producer_municipality_label':v[0][1]['municipality_producer_label'],'input_asset_ids':sorted({x[2]['asset_id'] for x in v})})
        profile={'source_set_id':source(n),'inputs':[provenance(a) for a in aa],'municipalities':len({r['municipality_code'] for r in data}),'per_period_municipalities':{p:len(x) for p,x in per.items()},'conflicting_keys_excluded':conflicts,'missing':dict(missing),'qualification':'Public table as displayed; F273 visual coverage is crosscheck, non-additive with native series.'}
        out.append(emit(work,f'F{n}__municipal-display-norte',data,profile,'producer_displayed_table_consumer'));results.append({'F':n,'state':'PASS','representation':'visual','rows':len(data),'conflicts':conflicts})
      except Exception as e:results.append({'F':n,'state':'HOLD','representation':'visual','error':type(e).__name__+': '+str(e)[:150]})
    return finish(work,'municipal',out,results)
def regional(work):
    out=[];results=[];data=[];d,norte=territory();ref={compact(v['nuts3_label']):v['nuts3'] for v in norte.values() if v.get('nuts3_label')}
    # Authoritative current regional names from the existing 86-municipality dimension (not inferred from survey).
    dim=list(csv.DictReader(io.StringIO(gitbytes('statistics/derived/public-transport-service-inventory/20261216/municipality-inventory.csv').decode('utf-8-sig'))))
    ref.update({compact(x['nuts3']):x['nuts3_code'] for x in dim});ref['norte']='PT11';assert len({x['nuts3_code'] for x in dim})==8
    for n in (273,274,276):
      try:
        sources=[];group=collections.defaultdict(list)
        for a in refs(n,'public_visual_filtered_regional_table'):sources.append((rows(a),provenance(a)))
        for a in manifest(n)['preservation'].get('private_git_assets',[]):
            if a.get('path','').endswith('.csv') and ('regional' in a['path'] or 'nuts3' in a['path']):
                b=gitbytes(a['path']);sources.append((list(csv.DictReader(io.StringIO(b.decode('utf-8-sig')))),{'path':a['path'],'sha256':digest(b)}))
        for rr,prov in sources:
          for r in rr:
            if 'region_producer_label' not in r:continue
            co=ref.get(compact(r['region_producer_label']));level=r['nuts_2024_level']
            if not co or (level=='NUTS2')!=(co=='PT11'):continue
            key=(r['period_label'],level,r['technology_filter'],r['metric_label'],co,r['unit'])
            val=num(r['raw_display_value'],r['unit'])
            if val is not None:group[key].append((val,r,prov))
        res=[];conflicts=0
        for k,v in sorted(group.items()):
            if len({x[0] for x in v})!=1:conflicts+=1;continue
            p,g,t,m,co,u=k;res.append({'source_set_id':source(n),'period_source':p,'geo_level':g,'technology_filter':t,'metric_label':m,'geo_code':co,'unit':u,'value':v[0][0],'raw_display_value':v[0][1]['raw_display_value'],'lineage':[x[2] for x in v]})
        assert res
        out.append(emit(work,f'F{n}__regional-display-norte',res,{'source_set_id':source(n),'conflicting_keys_excluded':conflicts,'geographies':sorted({x['geo_code'] for x in res}),'qualification':'Deduplicated observed public display keys; not addable to native representation.'},'producer_displayed_table_consumer'));results.append({'F':n,'state':'PASS','rows':len(res),'conflicts':conflicts})
      except Exception as e:results.append({'F':n,'state':'HOLD','error':type(e).__name__+': '+str(e)[:150]})
    for n in (265,268,269,270):
      try:
        a=manifest(n)['project_reuse']['source_native_consumer_asset'];data=[{'source_set_id':source(n),**r,'geo_code':'PT11','input_asset_id':a['asset_id']} for r in glines(a) if r['dimensions'].get('geo')=='PT11']
        assert len({json.dumps(x['dimensions'],sort_keys=True) for x in data})==len(data)
        out.append(emit(work,f'F{n}__regional-eurostat-norte',data,{'source_set_id':source(n),'input':provenance(a),'non_null_values':sum(x['value'] is not None for x in data),'qualification':'Native Eurostat dimension codes and flags; no interpolation or equivalence across surveys.'}));results.append({'F':n,'state':'PASS','rows':len(data)})
      except Exception as e:results.append({'F':n,'state':'HOLD','error':type(e).__name__+': '+str(e)[:150]})
    return finish(work,'regional',out,results)
def territorial(work):
    import openpyxl
    out=[];results=[];d,norte=territory();lookup=name_lookup(d)
    try:
        a=one(261,'ipic-global-2025__municipal-ranks.csv');r=rows(a);data=[];missing=[]
        for x in r:
            co=lookup.get(compact(x['municipality_report_name']))
            if not co:missing.append(x['municipality_report_name']);continue
            if co in norte:data.append({'source_set_id':'F261','municipality_code':co,'nuts3_current_2024':norte[co]['nuts3'],'municipality':norte[co]['name'],'source_record':x,'input_asset_id':a['asset_id']})
        assert len({x['municipality_code'] for x in data})==len(data)
        out.append(emit(work,'F261__ipic-2025-norte',data,{'input':provenance(a),'municipalities':len(data),'unmatched_national_labels':len(missing),'qualification':'Unique exact normalised municipality name, no imputed score; unresolved input retained separately.'}));results.append({'F':261,'state':'PASS','rows':len(data),'unmatched_national_labels':len(missing)})
    except Exception as e:results.append({'F':261,'state':'HOLD','error':type(e).__name__+': '+str(e)[:150]})
    # ENTI, inspection of both publisher tables. Preserve cell values, headers and row references,
    # only attach geographic code where a unique official Geocode join succeeds.
    try:
        aa={n:next(a for a in refs(n,'source_native_resource') if a['asset_name'].endswith('.xlsx')) for n in (258,259)}
        def sheet(n,name):
            w=openpyxl.load_workbook(io.BytesIO(raw(aa[n])),read_only=True,data_only=True)
            candidates=[]
            for sh in w:
                sample=list(sh.iter_rows(min_row=1,max_row=15,values_only=True))
                hi=next((i for i,row in enumerate(sample) if 'geocode' in [compact(x) for x in row]),None)
                if hi is not None:candidates.append((int(sh.max_row or 0),sh.title,hi))
            assert candidates,'No worksheet with explicit Geocode header'
            candidates.sort(reverse=True);_,title,headeridx=candidates[0]
            sh=w[title];rr=list(sh.values)
            head=[str(x) if x is not None else f'unnamed_{i}' for i,x in enumerate(rr[headeridx])]
            assert len(set(head))==len(head)
            geo=next(k for k in head if compact(k)=='geocode')
            return [(i+1,dict(zip(head,row))) for i,row in enumerate(rr[headeridx+1:],headeridx+1) if any(x is not None for x in row)],geo
        geom,g1=sheet(258,'Mapeamento');metrics,g2=sheet(259,'Dados')
        def gcode(x):return str(x).strip() if x is not None else ''
        index=collections.defaultdict(list)
        for row,x in geom:index[gcode(x[g1])].append((row,x))
        data=[];excluded=collections.Counter()
        for row,x in metrics:
            k=gcode(x[g2]);v=index.get(k,[])
            if len(v)!=1:excluded['unmatched_or_ambiguous']+=1;continue
            # Explicit source geography retained; exclude national-only indicators from resolved municipal claims.
            rid,y=v[0]
            data.append({'source_set_id':'F259','source_row':row,'source_geocode':k,'source_record':x,'mapping_source_set_id':'F258','mapping_source_row':rid,'mapping_record':y,'input_asset_id':aa[259]['asset_id'],'mapping_asset_id':aa[258]['asset_id']})
        out.append(emit(work,'F259__enti-indicators-geocode-joined',data,{'inputs':[provenance(a) for a in aa.values()],'mapping_rows':len(geom),'indicator_rows':len(metrics),'excluded':dict(excluded),'qualification':'Exact unique producer Geocode join, native geographic vintages/levels/units retained; no inferred Norte membership or latest value.'}));results.append({'F':259,'state':'PASS','rows':len(data),'excluded':dict(excluded)})
    except Exception as e:results.append({'F':259,'state':'HOLD','error':type(e).__name__+': '+str(e)[:150]})
    return finish(work,'territorial',out,results)
def performance(work):
    import pyarrow.parquet as pq
    from shapely.geometry import shape, mapping
    from shapely.ops import unary_union,transform
    from pyproj import Transformer
    from shapely import make_valid
    out=[];results=[]
    try:
        d,norte=territory();m=manifest(207)['preservation']['git_assets'][0]
        b=gitbytes(m['path']);assert digest(b)==m['sha256']
        fc=json.loads(gzip.decompress(b))
        geo=[]
        for f in fc['features']:
            props=f['properties']
            # F207 uses LAU codes; confirm membership by exact native key.
            gid=str(props.get('GISCO_ID',''));cid=gid[3:7] if props.get('CNTR_CODE')=='PT' and len(gid)>=7 else ''
            if not cid:
                label=props.get('LAU_NAME') or props.get('NAME_LATN') or props.get('NAME')
                cid=name_lookup(d).get(compact(label))
            if cid in norte:geo.append((cid,make_valid(shape(f['geometry']))))
        assert len({c for c,g in geo})==86, 'F207 strict 86 municipality match failed'
        # F207 verified EPSG3035. Transform tile polygons from native lon/lat into the same CRS;
        # use intersection to preserve border tile lineage, not split tests/averages.
        union=unary_union([g for c,g in geo]);assert union.area>1e10
        tx=Transformer.from_crs(4326,3035,always_xy=True).transform
        from shapely import wkt, wkb
        for a in refs(291,'source_native_geographic_subset'):
            table=pq.read_table(io.BytesIO(raw(a)));res=[]
            for x in table.to_pylist():
                geom=x.get('tile') or x.get('geometry')
                if isinstance(geom,str):g=wkt.loads(geom)
                elif isinstance(geom,(bytes,bytearray)):g=wkb.loads(geom)
                elif isinstance(geom,dict):g=shape(geom)
                else:raise ValueError('unknown native tile geometry')
                pg=transform(tx,g)
                if pg.intersects(union):
                    overlap=pg.intersection(union).area
                    if overlap<=0:continue
                    res.append({'source_set_id':'F291','source_asset_id':a['asset_id'],'source_asset_name':a['asset_name'],'source_tile':{k:v for k,v in x.items() if k not in ('tile','geometry')},'tile_wkt_epsg4326':g.wkt,'norte_overlap_fraction_area':min(1.0,overlap/pg.area),'strictly_inside_norte':union.covers(pg)})
            assert res
            out.append(emit(work,a['asset_name'].split('__')[0]+'__norte-intersecting-tiles',res,{'source_set_id':'F291','input':provenance(a),'source_rows':table.num_rows,'boundary_tile_rows':sum(not x['strictly_inside_norte'] for x in res),'qualification':'Spatial intersection of native tile with 86-municipality GISCO F207 footprint; tile statistics unchanged, boundary tiles flagged and not allocated to Norte population/test count.'},'qualified_spatial_tile_consumer'));results.append({'F':291,'state':'PASS','asset':a['asset_name'],'rows':len(res)})
    except Exception as e:results.append({'F':291,'state':'HOLD','error':type(e).__name__+': '+str(e)[:150]})
    return finish(work,'performance',out,results)
def service(work):
    import openpyxl
    out=[];results=[];d,norte=territory();lookup=name_lookup(d)
    for n in (253,260,272):
      data=[];coverage=[];unmatched=collections.Counter()
      aa=refs(n,'source_native_resource')
      aa=[a for a in aa if a['asset_name'].endswith('.xlsx')]
      # First tranche: twelve most recent monthly workbook editions, all bounded annual workbook editions.
      if n==253:
          def period(a):
              return max(re.findall(r'20[0-9]{2}(?:0[1-9]|1[0-2])',a.get('source_url','')) or ['000000'])
          aa=sorted(aa,key=period,reverse=True)[:12]
      for a in aa:
        try:
            w=openpyxl.load_workbook(io.BytesIO(raw(a)),read_only=True,data_only=True)
            count=0
            for sh in w:
                it=iter(sh.values);first=[]
                for i in range(15):
                    try:first.append(next(it))
                    except StopIteration:break
                def field(row):
                    hh=[compact(x) for x in row]
                    return next((i for i,h in enumerate(hh) if h in ('concelho','municipio','nomeconcelho','nomemunicipio','designacaoconcelho')),None)
                hi=next((i for i,r in enumerate(first) if field(r) is not None),None)
                if hi is None:continue
                h=first[hi];ii=field(h);fields=[str(x) if x is not None else f'unnamed_{i}' for i,x in enumerate(h)]
                if len(set(fields))!=len(fields):continue
                from itertools import chain
                for index,r in enumerate(chain(first[hi+1:],it),hi+2):
                    if ii>=len(r) or r[ii] is None:continue
                    co=lookup.get(compact(r[ii]))
                    if not co:unmatched['unresolved_municipality_label']+=1;continue
                    if co not in norte:continue
                    data.append({'source_set_id':source(n),'resource_id':a.get('producer_resource_id'),'source_asset_id':a['asset_id'],'source_url':a.get('source_url'),'worksheet':sh.title,'source_excel_row':index,'municipality_code':co,'nuts3_current_2024':norte[co]['nuts3'],'municipality':norte[co]['name'],'source_record':dict(zip(fields,r))});count+=1
            coverage.append({'asset_id':a['asset_id'],'norte_rows':count,'state':'EXPLICIT_MUNICIPAL_ROWS' if count else 'NO_VERIFIED_MUNICIPAL_ROWS'})
        except Exception as e:coverage.append({'asset_id':a['asset_id'],'state':'HOLD','error':type(e).__name__})
      keys={(x['source_asset_id'],x['worksheet'],x['source_excel_row']) for x in data};assert len(keys)==len(data)
      if data:out.append(emit(work,f'F{n}__municipal-service-edition-rows',data,{'source_set_id':source(n),'workbooks_tested':len(aa),'coverage':coverage,'unmatched':dict(unmatched),'qualification':'Edition-specific aggregate rows with explicit municipality match; not consolidated time series; do not sum overlapping worksheets, resources or annual/monthly editions.'},'qualified_edition_specific_service_consumer'))
      results.append({'F':n,'state':'PASS_QUALIFIED_EDITION_ROWS' if data else 'HOLD_NO_EXPLICIT_MUNICIPAL_ROWS','rows':len(data),'workbooks_tested':len(aa),'coverage':coverage})
    return finish(work,'service',out,results)

def finish(work,batch,assets,results):
    info={'state':'QUALIFIED_CONSUMER_PRODUCTS' if assets else 'NO_CONSUMER_OUTPUT','batch':batch,'source_pin':PIN,'products':results,'consumer_assets':len(assets),'canonical_observations_delta':0,'rights_delta':0,'publication_delta':0,'qualification':'Consumer output only. No claims of canonical observation store admission, no public redistribution.'}
    return assets+[receipt(work,'promotion-'+batch,info,'verified private source manifests')],info
def copy_tag(tag):
    rel=req('GET',f'{API}/repos/{REPO}/releases/tags/{tag}',TOKEN).json()
    aa=req('GET',f'{API}/repos/{REPO}/releases/{rel["id"]}/assets?per_page=100',TOKEN).json();a=next(x for x in aa if x['name']=='batch-manifest.json')
    b=req('GET',f'{API}/repos/{REPO}/releases/assets/{a["id"]}',TOKEN,headers={'Accept':'application/octet-stream'}).content
    j=json.loads(b);assert j['tag']==tag and j['state']=='PRIVATE_ASSETS_READBACK_PASS' and all(x['readback_sha256_verified'] for x in j['assets'])
    assert a.get('digest')=='sha256:'+digest(b)
    import requests,time
    url=f'{API}/repos/{REPO}/contents/{ROOT}{tag}.json'
    for i in range(5):
        try:
            p=requests.get(url,params={'ref':BRANCH},headers=headers(TOKEN),timeout=60)
            if p.status_code==404:req('PUT',url,TOKEN,json={'message':'Preserve verified internal promotion manifest','branch':BRANCH,'content':base64.b64encode(b).decode()})
            elif p.status_code==200:assert base64.b64decode(p.json()['content'])==b
            else:raise RuntimeError('stage_read_failed')
            assert base64.b64decode(req('GET',url,TOKEN,params={'ref':BRANCH}).json()['content'])==b
            print('PROMOTION_MANIFEST_READBACK_PASS '+tag,flush=True);return
        except Exception:
            if i==4:raise
            time.sleep(2**i)
if __name__=='__main__':
    batch=sys.argv[1]
    if not TOKEN or req('GET',f'{API}/repos/{REPO}',TOKEN).json().get('private') is not True:raise RuntimeError('private sink unavailable')
    buf=io.StringIO()
    with contextlib.redirect_stdout(buf):
        preserve('promotion-'+batch,{'municipal':municipal,'regional':regional,'territorial':territorial,'performance':performance,'service':service}[batch])
    m=re.findall(r'tag=(mn-preintake-digital-resistance-promotion-[a-z]+-[0-9a-f]{20})',buf.getvalue())
    if not m:raise RuntimeError('promotion tag missing')
    copy_tag(m[-1])

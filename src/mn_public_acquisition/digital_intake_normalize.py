"""Private-only source-native normalisation of already preserved statistics.
No producer re-download; no canonical observation store or public output mutation.
"""
import base64,collections,csv,gzip,hashlib,io,itertools,json,math,os,sys
from pathlib import Path
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_terminal import manifests,get
from mn_public_acquisition.digital_preintake_batch import copy_private_manifests,sha256,req,API,REPO
from functools import lru_cache
from mn_public_acquisition.digital_resistance_recovery import receipt,failure

@lru_cache(maxsize=1)
def admitted_ids():
 token=os.environ.get('MN_PRIVATE_SINK_TOKEN','')
 def read(path):
  j=req('GET',f'{API}/repos/{REPO}/contents/{path}',token,params={'ref':'mobilidade-norte-recovery-20260919'}).json()
  return json.loads(base64.b64decode(j['content']))
 r=read('statistics/assessments/digital-intake-20261221/canonical-intake-receipt.json')
 ids=set()
 for p in r['sources']:
  if p['product_key'].startswith(('eurostat::','ine.pt::','stat.anacom.pt::')):
   m=read(f"statistics/source-sets/{p['Fxx']}/manifest.json")
   ids.update(a['asset_id'] for a in m['preservation']['release_asset_records'])
 return ids

def emit(work,name,records,source,profile):
 p=work/name;count=0
 with p.open('wb') as f,gzip.GzipFile(fileobj=f,mode='wb',mtime=0,compresslevel=5) as z:
  for r in records:z.write((json.dumps(r,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n').encode());count+=1
 profile.update({'normalized_rows':count,'format':'JSON Lines gzip','sha256':sha256(p)})
 return {'asset_name':name,'name':name,'path':name,'_path':str(p),'bytes':p.stat().st_size,'sha256':sha256(p),'source_url':source,'format':'JSONL.gz','role':'source_native_normalized_private','profile':profile}

def euro(work):
 assets=[];results=[]
 for m,inventory in manifests(['eurostat-']):
  for a in m['assets']:
   if a['asset_id'] not in admitted_ids() or not a['asset_name'].endswith('.json') or a.get('role')=='technical_receipt':continue
   code=a.get('candidate') or a['asset_name'].split('__')[0]; info={'product_key':'eurostat::'+code,'input_tag':m['tag'],'input_asset_id':a['asset_id'],'input_sha256':a['sha256']}
   try:
    j=json.loads(get(inventory[a['asset_id']]));ids=j['id'];size=j['size'];dim=j['dimension'];N=math.prod(size);codes=[]
    for d,n in zip(ids,size):
     x=dim[d]['category']['index'];v=sorted(x,key=x.get) if isinstance(x,dict) else x
     if len(v)!=n or len(set(v))!=n or isinstance(x,dict) and sorted(x.values())!=list(range(n)):raise ValueError('dimension index')
     codes.append(v)
    def positions(v):
     if isinstance(v,list):
      if len(v)!=N:raise ValueError('dense length')
      return {i:x for i,x in enumerate(v)}
     if isinstance(v,dict):
      q={int(k):x for k,x in v.items()};assert all(0<=i<N for i in q);return q
     return {}
    values=positions(j['value']);statuses=positions(j.get('status',{}));union=sorted(set(values)|set(statuses));keys=set();nval=0;nf=0
    def generate():
     nonlocal nval,nf
     for p in union:
      ix=p;coords=[]
      for n in reversed(size):coords.append(ix%n);ix//=n
      raw=tuple(codes[i][v] for i,v in enumerate(reversed(coords)))
      if raw in keys:raise ValueError('duplicate tuple')
      keys.add(raw);value=values.get(p);flag=statuses.get(p);nval+=value is not None;nf+=flag is not None and flag!=''
      yield {'product_key':info['product_key'],'position':p,'dimensions':dict(zip(ids,raw)),'value':value,'status':flag,'value_position_explicit':p in values,'status_position_explicit':p in statuses}
    profile={'input':info.copy(),'dimension_order':ids,'cube_size':N,'native_value_positions':len(values),'native_status_positions':len(statuses),'observed_geography_codes':codes[ids.index('geo')] if 'geo' in ids else [],'note':'Sparse implicit cells not represented; explicit nulls and status-only cells retained. Raw geography/units/categories unchanged.'}
    x=emit(work,code+'__source-native-long.jsonl.gz',generate(),a['source_url'],profile);assert x['profile']['normalized_rows']==len(union)==len(keys);assert nval==sum(v is not None for v in values.values());assert nf==sum(f is not None and f!='' for f in statuses.values());x['profile'].update({'non_null_values':nval,'non_empty_flags':nf,'unique_dimension_tuples':len(keys),'source_label':j.get('label'),'source_updated':j.get('updated')});assets.append(x);info.update({'state':'NORMALIZED_SOURCE_NATIVE_QA_PASS','profile':x['profile']})
   except Exception as e:info.update({'state':'HOLD','error':failure(e)})
   results.append(info)
 return finish(work,'eurostat',assets,results)

def anacom(work):
 assets=[];results=[];seen=set()
 for m,inventory in manifests(['resistance-stat-open-','resistance-stat-coverage-']):
  for a in m['assets']:
   if a['asset_id'] not in admitted_ids() or not a['asset_name'].endswith('__producer-export.csv'):continue
   mo=__import__('re').search(r'IndI_P\d+',a['asset_name']);code=mo.group() if mo else None
   if not code or code in seen:continue
   seen.add(code);info={'product_key':'stat.anacom.pt::'+code,'input_tag':m['tag'],'input_asset_id':a['asset_id'],'input_sha256':a['sha256']}
   try:
    raw=get(inventory[a['asset_id']]);profile0=a.get('profile') or {};encoding=profile0.get('encoding','utf-8-sig');delim=profile0.get('delimiter','\t');reader=csv.DictReader(io.StringIO(raw.decode(encoding)),delimiter=delim);fields=reader.fieldnames
    if not fields or 'Valor' not in fields:raise ValueError('no value field')
    dims=[x for x in fields if x!='Valor'];keys=set();blank=0;rowcount=0;geo=collections.Counter();
    def generate():
     nonlocal blank,rowcount
     for row in reader:
      if None in row or any(v is None for v in row.values()):raise ValueError('irregular native row')
      rowcount+=1;key=tuple(row[x] for x in dims)
      if key in keys:raise ValueError('duplicate exact dimensions')
      keys.add(key);blank+=not row['Valor'].strip()
      # Native code levels only, never infer missing NUTS or sum hierarchy.
      level=next((k for k in ('codigoConcelho','codigoNUTIII','codigoNUTII','codigoNUTI') if row.get(k,'').strip()),'native_unresolved')
      geo[level]+=1
      yield {'product_key':info['product_key'],'native_dimensions':{k:row[k] for k in dims},'value_raw':row['Valor'],'deepest_nonblank_native_code_field':level}
    x=emit(work,code+'__source-native-long.jsonl.gz',generate(),a['source_url'],{'input':info.copy(),'native_fields':fields,'note':'Value remains literal producer string; no unit conversion or geographic imputation, distinct native dimensions only.'});assert rowcount==x['profile']['normalized_rows']==len(keys);assert not profile0.get('rows') or rowcount==profile0['rows'];x['profile'].update({'strict_native_dimension_keys':len(keys),'blank_source_values':blank,'deepest_nonblank_code_field_counts':dict(geo)});assets.append(x);info.update({'state':'NORMALIZED_SOURCE_NATIVE_QA_PASS','profile':x['profile']})
   except Exception as e:info.update({'state':'HOLD','error':failure(e)})
   results.append(info)
 return finish(work,'anacom',assets,results)

def ine(work):
 # Existing adapter compositions already deliver source-native JSONL.gz, so do not regenerate.
 results=[]
 for m,inventory in manifests(['ine-','ine-extra-']):
  for a in m['assets']:
   if a['asset_id'] not in admitted_ids() or not a['asset_name'].endswith('__observations.jsonl.gz'):continue
   code=a['asset_name'].split('__')[0];info={'product_key':'ine.pt::'+code,'input_tag':m['tag'],'input_asset_id':a['asset_id'],'input_sha256':a['sha256'],'asset_name':a['asset_name']}
   try:
    raw=get(inventory[a['asset_id']]);n=0;fields=set();keys=set()
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as z:
     for line in z:
      if not line.strip():continue
      j=json.loads(line);assert isinstance(j,dict);n+=1;fields.update(j)
      digest=hashlib.sha256(json.dumps(j,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
      if digest in keys:raise ValueError('duplicate exact native observation row')
      keys.add(digest)
    if n==0:raise ValueError('empty observations')
    info.update({'state':'SOURCE_NATIVE_ADAPTER_COMPOSITION_READBACK_PASS','rows':n,'fields':sorted(fields),'unique_exact_rows':len(keys),'note':'Reuse exact existing output; no new observation store admission or semantic key assertion.'})
   except Exception as e:info.update({'state':'HOLD','error':failure(e)})
   results.append(info)
 return finish(work,'ine',[],results)

def finish(work,key,assets,results):
 passed=sum('PASS' in x['state'] for x in results);info={'state':'NORMALIZED_SOURCE_NATIVE_QA_PASS' if results and passed==len(results) else 'QA_PARTIAL' if passed else 'HOLD','products':len(results),'passed':passed,'results':results,'scope':'Private source-native representation; no public delivery or canonical observation count change.'}
 return assets+[receipt(work,'normalize-'+key,info,'verified private original source releases')],info
if __name__=='__main__':
 k=sys.argv[1]
 if k=='readback':copy_private_manifests()
 else:preserve('intake-normalize-'+k,{'eurostat':euro,'anacom':anacom,'ine':ine}[k])

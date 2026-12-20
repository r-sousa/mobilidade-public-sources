#!/usr/bin/env python3
"""Acquire INE 2021 official Norte statistical-section archive, retain native observed counts."""
import os,pathlib,zipfile,sqlite3,json,base64,hashlib,time,urllib.request,urllib.error,struct
import numpy as np,pandas as pd
from mn_f68_cos2025_refresh import call,gh,sha,js,contents,DATE,REPO,BRANCH,RUN,CODE
import mn_sig_bgri_scenarios as b
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-f67-sections';P.mkdir(exist_ok=True)
URL='https://mapas.ine.pt/download/filesGPG/2021Seccoes/nuts2/C2021_SECCOES_NORTE.zip'
ROOT='statistics/source-sets/F67/representations/2021-sections-norte'
NAME='C2021_SECCOES_NORTE.zip';TAG='mn-src-f67-sections-norte-'+RUN
OLD=b.OLD;OLD_COMMIT=b.OLD_COMMIT
AGES=[f'N_INDIVIDUOS_{i}A{i+4}' for i in range(0,75,5)]+['N_INDIVIDUOS_75_OU_MAIS']
def download():
 p=P/NAME
 for i in range(2):
  try:
   req=urllib.request.Request(URL,headers={'User-Agent':'Mozilla/5.0 (compatible; Mobilidade Norte INE census research)'})
   with urllib.request.urlopen(req,timeout=45) as r:
    print('Official response',r.status,r.headers.get('Content-Type'),flush=True)
    with p.open('wb') as f:
     while chunk:=r.read(1024*1024):f.write(chunk)
   assert p.stat().st_size>10000 and zipfile.is_zipfile(p)
   return p
  except Exception as e:
   print('INE direct attempt',i+1,type(e).__name__,str(e),flush=True)
   if i==0:time.sleep(6)
 raise RuntimeError('Official INE endpoint inaccessible from this runner; exact native archive required')
def native(p):
 with zipfile.ZipFile(p) as z:
  assert z.testzip() is None
  members=[x for x in z.namelist() if x.lower().endswith('.gpkg')];assert len(members)==1,members
  gp=P/'native.gpkg';gp.write_bytes(z.read(members[0]))
 with sqlite3.connect(f'file:{gp}?mode=ro',uri=True) as db:
  assert db.execute('pragma quick_check').fetchone()[0]=='ok'
  layers=db.execute('select table_name,column_name,srs_id,geometry_type_name from gpkg_geometry_columns').fetchall();assert len(layers)==1,layers
  tbl,geom,crs,typ=layers[0];assert crs==3763,(crs,typ)
  fields=[x[1] for x in db.execute(f'pragma table_info("{tbl}")')];fm={s.upper():s for s in fields}
  req=['DTMN21','DTMNFR21','SECNUM21','N_INDIVIDUOS','N_INDIVIDUOS_0A14','N_INDIVIDUOS_15A24','N_INDIVIDUOS_25A64','N_INDIVIDUOS_65_OU_MAIS']+AGES
  assert set(req)<=fm.keys(),sorted(set(req)-fm.keys())
  q='select '+','.join(f'"{fm[x]}" as "{x}"' for x in req)+f' from "{tbl}"'
  d=pd.read_sql_query(q,db)
  bad=0
  for (g,) in db.execute(f'select "{geom}" from "{tbl}"'):
   if not g or g[:2]!=b'GP' or g[3]&16 or struct.unpack('<i' if g[3]&1 else '>i',g[4:8])[0]!=3763:bad+=1
  assert bad==0,bad
 d['section_id']=d.DTMNFR21.astype(str).str.zfill(6)+d.SECNUM21.astype(str).str.zfill(3)
 assert len(d)==3493 and d.section_id.is_unique and d.DTMN21.nunique()==86
 for c in req[3:]:
  assert d[c].notna().all() and (d[c]>=0).all() and (d[c]%1==0).all(),c
  d[c]=d[c].astype('int64')
 assert (d[AGES].sum(axis=1)==d.N_INDIVIDUOS).all()
 assert (d[AGES[:3]].sum(axis=1)==d.N_INDIVIDUOS_0A14).all()
 assert (d[AGES[3:5]].sum(axis=1)==d.N_INDIVIDUOS_15A24).all()
 assert (d[AGES[5:13]].sum(axis=1)==d.N_INDIVIDUOS_25A64).all()
 assert (d[AGES[13:]].sum(axis=1)==d.N_INDIVIDUOS_65_OU_MAIS).all()
 m=json.loads(b.raw(OLD+'/manifest.json',OLD_COMMIT))
 orig=pd.concat([b.readcsv(b.verified(OLD+'/'+a['path'],OLD_COMMIT,a),dtype={x:str for x in b.IDCOLS}) for a in m['assets'] if a['path'].startswith('cells/')],ignore_index=True)
 assert orig.bgri2021.str.len().eq(11).all() and len(orig)==69338
 orig['section_id']=orig.bgri2021.str[:9]
 counts=orig.groupby('section_id')[['population_2021','population_0_14','population_65plus']].sum()
 check=d.set_index('section_id').join(counts,validate='one_to_one')
 assert set(counts.index)==set(d.section_id)
 for a,v in [('N_INDIVIDUOS','population_2021'),('N_INDIVIDUOS_0A14','population_0_14'),('N_INDIVIDUOS_65_OU_MAIS','population_65plus')]:assert (check[a]==check[v]).all(),a
 assert d.N_INDIVIDUOS.sum()==3586586
 qa={'sections':len(d),'municipalities':86,'population':int(d.N_INDIVIDUOS.sum()),'subsections_matched':len(orig),'section_key':'DTMNFR21 + SECNUM21 = first nine BGRI2021 digits','native_age_groups':AGES,'native_age_totals':{a:int(d[a].sum()) for a in AGES},'exact_reconciliation_total_under15_65plus':'PASS_ALL_SECTIONS','gpkg_member':members[0],'layer':tbl,'crs':crs,'geometry_type':typ,'invalid_geometry_headers':bad,'native_fields':fields,'zip_integrity':'PASS','sqlite_quick_check':'PASS','no_age_interpolation':True}
 print('NATIVE_QA '+json.dumps(qa),flush=True)
 return d,qa
def register(receipt):
 for i in range(5):
  head=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
  m,_=contents('statistics/source-sets/F67/manifest.json',head)
  assert m['source_set_id']=='F67'
  entry={'source_set_id':'F67','representation_id':'F67-BGRI2021-SECTIONS-NORTE','reference_year':2021,'level':'statistical_section','source_url':URL,'receipt':ROOT+'/acquisition-receipt.json','release_tag':TAG,'release_url':receipt['release_url'],'status':'NATIVE_PRIVATE_PRESERVED_QA_PASS','sections':receipt['qa']['sections'],'population':receipt['qa']['population'],'no_age_interpolation':True,'public_delivery_authorized':False,'canonical_source_set_delta':0,'canonical_observation_delta':0}
  m.setdefault('complementary_representations',{})['BGRI2021_SECTIONS_NORTE']=entry
  mf={'statistics/source-sets/F67/manifest.json':js(m),ROOT+'/acquisition-receipt.json':js(receipt)}
  for path in ['statistics/source-sets/index.json','statistics/catalogue-current.json']:
   obj,_=contents(path,head);obj['f67_bgri2021_sections_norte']=entry;mf[path]=js(obj)
  elems=[]
  for path,bb in mf.items():
   oid=call('POST','/git/blobs',{'content':base64.b64encode(bb).decode(),'encoding':'base64'})['sha'];assert oid==hashlib.sha1(b'blob '+str(len(bb)).encode()+b'\0'+bb).hexdigest();elems.append(dict(path=path,mode='100644',type='blob',sha=oid))
  tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+head)['tree']['sha'],'tree':elems})['sha']
  cm=call('POST','/git/commits',{'message':'MN F67: preserve native INE Census 2021 Norte section geography and age groups','tree':tree,'parents':[head]})['sha']
  try:call('PATCH','/git/refs/heads/'+BRANCH,{'sha':cm,'force':False})
  except urllib.error.HTTPError as ex:
   if ex.code not in (409,422):raise
   continue
  for e in elems:assert call('GET','/contents/'+e['path']+'?ref='+cm)['sha']==e['sha']
  print('SOURCE_REGISTERED '+cm,flush=True);return
 raise RuntimeError('Registry contention; private release retained')
def main():
 assert call('GET','')['private'] is True
 p=download();print('ACQUIRED SHA256 '+sha(p)+' bytes '+str(p.stat().st_size),flush=True)
 d,qa=native(p);csv=P/'F67-INE-Norte-sections-age-native.csv.gz';d.to_csv(csv,index=False,compression={'method':'gzip','mtime':0})
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','F67 — INE Census 2021 Norte statistical sections original archive','--notes','Private source-native INE data; no demographic interpolation, no public redistribution.')
 rel=call('GET','/releases/tags/'+TAG);vr=P/'readback';vr.mkdir(exist_ok=True)
 assets=[]
 for f in [p,csv]:
  gh('release','upload',TAG,str(f),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',f.name,'--dir',str(vr));assert sha(vr/f.name)==sha(f)
  assets.append(dict(name=f.name,bytes=f.stat().st_size,sha256=sha(f),readback='PASS'))
 receipt={'source_set_id':'F67','representation_id':'F67-BGRI2021-SECTIONS-NORTE','source_url':URL,'transport':'direct producer HTTPS','completed_at':DATE(),'code_commit':CODE,'release_tag':TAG,'release_url':rel['html_url'],'release_assets':assets,'qa':qa,'publication_authorized':False}
 register(receipt)
if __name__=='__main__':main()

#!/usr/bin/env python3
"""Refresh full observed INE section age indicators, replacing only citizen routes and benchmark."""
import os,pathlib,zipfile,json,base64,hashlib,urllib.error,time
import numpy as np,pandas as pd
import mn_sig_section_age as a
import mn_sig_section_suitability as s
import mn_sig_bgri_scenarios as b
from mn_f68_cos2025_refresh import call,gh,sha,js,DATE,REPO,BRANCH,RUN,CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-citizen-section-tdr339';P.mkdir(exist_ok=True)
OUT=P/'products';OUT.mkdir(exist_ok=True);a.P=P;a.OUT=OUT;s.P=P;s.OUT=OUT
ROOT='statistics/derived/service-accessibility/20261226/bgri-section-age-tdr339-v1.0.0'
BASESEC='statistics/derived/service-accessibility/20261226/bgri-section-age-v1.1.0'
PID='MN-SIG-BGRI-SECTION-AGE-TDR339'
RID='MN-SIG-CIDADAO-TDR339-REFERENCE'
CROOT='statistics/derived/service-accessibility/20261226/cidadao-tdr339-reference-v1.1.0'
OLDROOT='statistics/derived/service-accessibility/20261220/bgri-section-age-v1.0.0'
TAG='mn-sig-section-age-tdr339-v1-'+RUN
CIT=['CIDADAO_ALL','LOJA_CIDADAO','ESPACO_CIDADAO','CIDADAO_NORTE_ONLY']
orig_load=a.load

def wait_input():
 deadline=time.monotonic()+1800
 while True:
  h=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
  try:
   m=json.loads(b.raw(CROOT+'/manifest.json',h));assert m['version']=='1.1.0' and m['qa']['reconciliation']=='PASS' and m['analysis_reference']['inventory_records']==476;return h,m
  except urllib.error.HTTPError as ex:
   if ex.code!=404 or time.monotonic()>deadline:raise
   print('Awaiting registered TdR339 v1.1.0 citizen routes',flush=True);time.sleep(30)

def load():
 h,m=wait_input();d,oldr,oldb,oldt,oldp,info=orig_load()
 ar=next(x for x in m['release_assets'] if x['name'].endswith('cells.zip'))
 path=b.get_release(m['release_tag'],ar['name'],ar)
 summaries=[];thresholds=[];diagnostics=[];base=None
 with zipfile.ZipFile(path) as z:
  assert z.testzip() is None
  for sc in a.SCENARIOS:
   for svc in CIT:
    x=s.read(z,m,lambda p:p.startswith('cells/'+svc+'_'+sc+'_'))
    if base is None:
     base,sec,mp=s.make_origins(x)
     assert np.array_equal(sec.section_id,d.section_id) and np.array_equal(sec.representative_bgri2021,d.representative_bgri2021)
    assert np.array_equal(x.bgri2021,base.bgri2021)
    for c in b.AGES.values():assert np.array_equal(x[c],base[c])
    s.test(base,sec,mp,sc,svc,x.seconds.to_numpy(float),summaries,thresholds,diagnostics)
 bench=pd.DataFrame(summaries);thr=pd.DataFrame(thresholds);routes=pd.DataFrame(diagnostics)
 assert len(bench)==12*95*4 and len(thr)==12*95*4*6 and len(routes)==12*3493
 p=thr[thr.threshold_minutes==30].copy();p['principal_threshold']=30
 for k,t in [('citizen_spatial_suitability_metrics.csv.gz',bench),('citizen_spatial_suitability_thresholds.csv.gz',thr),('citizen_spatial_suitability_principal.csv.gz',p)]:a.save(t,k)
 # Other equipment routes, threshold comparisons and native weights are byte-source identical to the validated prior section calculation.
 def replace(old,new):
  q=pd.concat([old[~old.service.isin(CIT)],new],ignore_index=True);assert len(q)==len(old);return q
 info.update(citizen_routes_manifest=CROOT+'/manifest.json',citizen_routes_pin=h,citizen_cells_asset=ar,citizen_spatial_suitability='Recomputed all 12 citizen service/scenario combinations against all 69,338 native subsection travel times; unchanged section representatives and observed age counts.',other_equipment_inputs='Original validated 21 non-citizen service/scenario combinations; unchanged')
 return d,replace(oldr,routes),replace(oldb,bench),replace(oldt,thr),replace(oldp,p),info

def publish(qa):
 qa.update(citizen_route_recalculation=True,citizen_network_version='TdR339 reference v1.1.0 (476 records)',other_equipment_networks_unchanged=True,route_recalculation=False,section_representatives_unchanged=True)
 a.write('qa.json',qa)
 (OUT/'README.md').write_text('# MN-SIG-BGRI-SECTION-AGE-TDR339 v1.0.0\n\nFull observed native section age indicators, with the four citizen-service network configurations refreshed against the adopted TdR339 F239 analytical reference v1.1.0 (476 records including 2 presumed operational). The 21 non-citizen service/scenario combinations retain the prior validated routes and inputs. Same 3,493 statistical sections, 22 age groups, 95 territories and spatial suitability tests. No demographic interpolation. The section representative is a modelled approximation and the finer subsection product remains preferred for total and broad age groups.\n')
 h,mroute=wait_input()
 # Deliver the same citizen consumer schema and rows as previous catalogue version.
 for src,name,iscum in [('territorial_summary.csv.gz','cidadao-section-summary.csv.gz',False),('territorial_cumulative.csv.gz','cidadao-section-15-30-60.csv.gz',True)]:
  q=pd.read_csv(OUT/src,dtype={'geography_code':str});q=q[q.service.isin(CIT)].copy();q.insert(0,'population_geometry','section');q['nuts_vintage']=2024
  if iscum:q=q[q.threshold_minutes.isin([15,30,60])]
  assert len(q)==(75240 if iscum else 25080);a.save(q,name)
 files=sorted(OUT.iterdir());archives=[]
 for typ,members in [('sections',[f for f in files if f.name in ['section_observed_population_and_representatives.csv.gz','section_route_diagnostics.csv.gz']]),('territorial',[f for f in files if f.name not in ['section_observed_population_and_representatives.csv.gz','section_route_diagnostics.csv.gz']])]:
  p=P/('MN-SIG-SECTION-AGE-'+typ+'.zip')
  with zipfile.ZipFile(p,'w',zipfile.ZIP_DEFLATED) as z:
   for f in members:z.write(f,f.name)
  with zipfile.ZipFile(p) as z:assert z.testzip() is None
  archives.append(p)
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG BGRI 2021 section age accessibility — TdR339 476-facility reference','--notes','Private internal estimates with observed native INE section age counts; no demographic interpolation.')
 rel=call('GET','/releases/tags/'+TAG);vr=P/'readback';vr.mkdir(exist_ok=True);records=[]
 for p in archives:
  gh('release','upload',TAG,str(p),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',p.name,'--dir',str(vr));assert sha(vr/p.name)==sha(p);records.append(dict(name=p.name,bytes=p.stat().st_size,sha256=sha(p),readback='PASS'))
 old=json.loads(b.raw(BASESEC+'/manifest.json',h));m=old|dict(product_id=PID,title='Acessibilidade por grupos etários quinquenais — referência TdR 3.3.9 (476 registos)',version='1.0.0',previous_version={'product_id':'MN-SIG-BGRI-SECTION-AGE','version':'1.1.0','manifest_path':BASESEC+'/manifest.json','release_url':old['release_url']},analysis_reference=mroute['analysis_reference'],parent_products=['MN-SIG-BGRI-N1 v2.0.0','MN-SIG-BGRI-N1-EDU23 v1.0.0','MN-SIG-CIDADAO-TDR339-REFERENCE v1.1.0','MN-SIG-BGRI-SECTION-SUITABILITY v0.1.0 (non-citizen and fixed representative baseline)'],citizen_suitability_refresh='included in registered release',release_tag=TAG,release_url=rel['html_url'],release_assets=records,file_manifest=[dict(path=f.name,bytes=f.stat().st_size,sha256=sha(f)) for f in files],qa=qa,code_commit=CODE,completed_at=DATE())
 mf=a.write('manifest.json',m);gh('release','upload',TAG,str(mf),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',mf.name,'--dir',str(vr));assert sha(vr/mf.name)==sha(mf)
 qual='Observed native INE five-year and broad age weights at statistical-section level; citizen services calculated from the adopted 476-record TdR339 network (2 operational assumptions). Common-age section suitability jointly checked; other equipment unchanged. No demographic interpolation; municipal use conditional on spatial benchmark. Private analytical use.'
 def asset(n,rows=None):
  p=OUT/n;v=dict(kind='git',label=n,path=ROOT+'/'+n,ref=BRANCH,url='https://github.com/'+REPO+'/blob/'+BRANCH+'/'+ROOT+'/'+n,bytes=p.stat().st_size,sha256=sha(p),role='qualified_internal_analytical_consumer',format='csv',gzip=n.endswith('.gz'),preview=True,qualification=qual)
  if rows is not None:v['rows']=rows
  return v
 for attempt in range(5):
  h=call('GET','/git/ref/heads/'+BRANCH)['object']['sha'];idx=json.loads(b.raw('statistics/derived/index.json',h));cat=json.loads(b.raw('statistics/catalogue-current.json',h));delivery=json.loads(b.raw('statistics/analytical-delivery/index.json',h));internal=json.loads(b.raw('statistics/internal-assessment/index.json',h))
  key=m['product_id'];prior=next(x for x in idx['products'] if x['product_id']=='MN-SIG-BGRI-SECTION-AGE');assert prior['version']=='1.1.0' and not any(x['product_id']==key for x in idx['products'])
  e=prior|dict(product_id=key,title=m['title'],version='1.0.0',manifest_path=ROOT+'/manifest.json',release_tag=TAG,release_url=m['release_url'],qa_state=qa['status'],previous_version=m['previous_version'],analysis_reference=mroute['analysis_reference']);idx['products'].append(e);cat['mn_sig_section_age_tdr339']=e
  names=['norte_summary.csv','norte_principal_threshold.csv','norte_tails_30_60.csv','norte_priority_equipment_age_groups.csv','age_group_dictionary.csv','cidadao-section-summary.csv.gz','cidadao-section-15-30-60.csv.gz','citizen_spatial_suitability_principal.csv.gz']
  assets=[asset(n,len(pd.read_csv(OUT/n))) for n in names]
  for z in records:assets.append(dict(kind='release',label=z['name'],tag=TAG,url=m['release_url'].replace('/tag/','/download/')+'/'+z['name'],bytes=z['bytes'],sha256=z['sha256'],format=None,gzip=False,preview=False,role='private_verified_analytical_archive',asset_id=None))
  assets.append(dict(kind='release_collection',label='Release privada · '+TAG,url=m['release_url'],preview=False))
  delivery['derived'][key]=dict(id=key,title=m['title'],version='1.0.0',manifest_path=ROOT+'/manifest.json',assets=assets,qualification=qual,previous_version=m['previous_version'],source_ids=m['source_set_ids'],state='AVAILABLE_INTERNAL_QUALIFIED',public_delivery_authorized=False,internal_assessment='AVAILABLE_INTERNAL_QUALIFIED',analysis_reference=mroute['analysis_reference'])
  internal['derived_records'][key]=dict(product_id=key,manifest_path=ROOT+'/manifest.json',source_set_ids=m['source_set_ids'],decision='AVAILABLE_INTERNAL_QUALIFIED',asset_links=len(assets),qualification=qual,prior_site_access='private',analysis_reference=mroute['analysis_reference'])
  cid='MN-DIG-CONSUMER-CITIZEN';child=delivery['derived'][cid];childold=child['manifest_path'];assert child['version']=='1.1.2';croot='statistics/derived/digital-territorial-consumers/20261226/citizen-v1.2.0'
  cmanifest=json.loads(b.raw(childold,h));updates={x['label']:x for x in assets if x['label'].startswith('cidadao-section-')};updates.update({x['label']:x for x in delivery['derived'][RID]['assets'] if x.get('label','').startswith('cidadao-') and x.get('kind')=='git'});child['assets']=[updates.get(x['label'],x) for x in child['assets']];assert all(x.get('path','').startswith((ROOT,CROOT)) for x in child['assets'] if x.get('label','').startswith('cidadao-'))
  childqual='Citizen attendance data unchanged; all BGRI subsection and observed statistical-section age accessibility recalculated for the adopted TdR3.3.9 476-record F239 reference, including 2 presumed operational CTT facilities. Model estimates, incomplete live-directory census; local section results qualified by spatial benchmark. Internal use.'
  previous={'version':'1.1.2','manifest_path':childold};child.update(version='1.2.0',manifest_path=croot+'/manifest.json',qualification=childqual,previous_version=previous,analysis_reference=mroute['analysis_reference'])
  parents=['MN-DIG-CITIZEN-SERVICES',RID,PID];cmanifest.update(version='1.2.0',manifest_path=croot+'/manifest.json',previous_version=previous,section_accessibility_version=PID+' v1.0.0',section_accessibility_manifest=ROOT+'/manifest.json',subsection_accessibility_manifest=CROOT+'/manifest.json',qualification=childqual,current_assets=child['assets'],assets=child['assets'],parent_products=parents,analysis_reference=mroute['analysis_reference'])
  for k in idx['products']:
   if k['product_id']==cid:k.update(version='1.2.0',manifest_path=croot+'/manifest.json',previous_version=previous,parent_products=parents,analysis_reference=mroute['analysis_reference'])
  internal['derived_records'][cid].update(manifest_path=croot+'/manifest.json',qualification=childqual,asset_links=len(child['assets']),analysis_reference=mroute['analysis_reference'])
  delivery['sources']['F239']['products']=list(dict.fromkeys(delivery['sources']['F239']['products']+[key,cid]))
  sr=internal['source_records']['F239'];sr['derived_product_routes']=list(dict.fromkeys(sr['derived_product_routes']+[key,cid]))
  # Historical edition-specific attendance product is not recomputed: preserve native source route, register scoped updated spatial reference explicitly.
  dig='MN-DIG-CITIZEN-SERVICES';dm_path=delivery['derived'][dig]['manifest_path'];dm=json.loads(b.raw(dm_path,h));dm['tdr339_spatial_reference']=dict(product_id=RID,manifest_path=CROOT+'/manifest.json',section_product_id=PID,section_manifest_path=ROOT+'/manifest.json',consumer_manifest_path=croot+'/manifest.json',qualification='Historical attendance/edition outcomes unchanged; use the designated current spatial reference rather than the original 25 November source edition counts for this internal assessment.')
  delivery['derived'][dig]['tdr339_spatial_reference']=dm['tdr339_spatial_reference'];internal['derived_records'][dig]['tdr339_spatial_reference']=dm['tdr339_spatial_reference']
  for k in idx['products']:
   if k['product_id']==dig:k['tdr339_spatial_reference']=dm['tdr339_spatial_reference']
  f={'statistics/derived/index.json':js(idx),'statistics/catalogue-current.json':js(cat),'statistics/analytical-delivery/index.json':js(delivery),'statistics/internal-assessment/index.json':js(internal),croot+'/manifest.json':js(cmanifest),dm_path:js(dm)}
  for name in ['manifest.json','qa.json','README.md']+names:f[ROOT+'/'+name]=(OUT/name).read_bytes()
  elems=[]
  for path,bb in f.items():
   oid=call('POST','/git/blobs',{'content':base64.b64encode(bb).decode(),'encoding':'base64'})['sha'];assert oid==hashlib.sha1(b'blob '+str(len(bb)).encode()+b'\0'+bb).hexdigest();elems.append(dict(path=path,mode='100644',type='blob',sha=oid))
  tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+h)['tree']['sha'],'tree':elems})['sha'];cm=call('POST','/git/commits',{'message':'MN: register observed section-age TdR339 reference and refresh citizen consumer v1.2.0','tree':tree,'parents':[h]})['sha']
  try:call('PATCH','/git/refs/heads/'+BRANCH,{'sha':cm,'force':False})
  except urllib.error.HTTPError as ex:
   if ex.code not in (409,422):raise
   continue
  for e in elems:assert call('GET','/contents/'+e['path']+'?ref='+cm)['sha']==e['sha']
  print('SECTION_REFRESH_REGISTERED '+cm,flush=True);return
 raise RuntimeError('Catalogue contention; validated private release retained')
a.load=load;a.publish=publish
if __name__=='__main__':a.main()

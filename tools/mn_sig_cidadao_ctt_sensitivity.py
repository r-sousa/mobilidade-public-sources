#!/usr/bin/env python3
"""Conditional sensitivity only: two geographically verified, operationally unconfirmed EC premises."""
import os,pathlib,zipfile,io,json,hashlib,base64,urllib.error,gc
import numpy as np,pandas as pd
from scipy.sparse import csr_matrix
from scipy.spatial import cKDTree
from pyproj import Transformer
import mn_sig_cidadao_reconciled as c
import mn_sig_bgri_scenarios as b
from mn_sig_edu23 import route_one
from mn_f68_cos2025_refresh import call,gh,sha,js,REPO,BRANCH,RUN,CODE,DATE
PIN='649259740cfb4664ed7a8e5592e20aa5bc0441cf';PREV='statistics/derived/service-accessibility/20261226/cidadao-v1.1.1';CAND='statistics/source-sets/F239/20261226/candidate-sites/ctt_locator_evidence.json';ROOT='statistics/derived/service-accessibility/20261226/cidadao-ctt-sensitivity-v1.0.0';TAG='mn-sig-cidadao-ctt-sensitivity-'+RUN
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'ctt-sensitivity';P.mkdir(exist_ok=True);OUT=P/'products';OUT.mkdir(exist_ok=True);c.OUT=OUT
SERVICES=['CIDADAO_ALL','ESPACO_CIDADAO','CIDADAO_NORTE_ONLY'];SCENARIOS=b.SCENARIOS
QUAL='Conditional counterfactual only: assume two historically listed CTT Espaços Cidadão are operational; current CTT menus do not list this service. Not a validated actual network or facility count. Preserve F239 v1.1.1 as the evidenced fixed network, itself not exhaustive.'

def save(d,name):return c.save(d,name)
def write(name,obj):return c.write(name,obj)
def main():
 assert call('GET','')['private'] is True
 d,_,path,control=c.load();m=json.loads(b.raw(PREV+'/manifest.json',PIN));assert m['version']=='1.1.1'
 raw=b.raw(m['reconciled_source_reference'],PIN);assert hashlib.sha256(raw).hexdigest()==m['reconciled_source_sha256'];f=b.readcsv(raw,dtype={'facility_key':str,'declared_norte_code':str,'validated_municipality_code':str,'actual_caop_codes':str})
 base,qa0=c.screen(f,d);assert int(base.is_norte.sum())==471 and len(base)==1030,(len(base),int(base.is_norte.sum()))
 evidence=json.loads(b.raw(CAND,PIN));assert len(evidence['records'])==2 and all(r['sensitivity_only'] and not r['eligible_current_fixed_network'] for r in evidence['records'])
 rr=[]
 for r in evidence['records']:
  rr.append(dict(facility_key=r['candidate_id'],facility_type='ESPACO',name=r['name'],declared_municipality=r['municipality'],declared_norte_code=r['municipality_code'],nuts3=r['nuts3'],address=r['address'],latitude=r['latitude'],longitude=r['longitude'],declared_open=True,published_status='HYPOTHETICAL_OPEN_FOR_SENSITIVITY_ONLY',geographic_qa='VERIFIED_PREMISES_LOCATION; EC_OPERATION_UNCONFIRMED',source_date=r['observed_date']))
 f=pd.concat([f,pd.DataFrame(rr)],ignore_index=True);alt,qa1=c.screen(f,d);assert int(alt.is_norte.sum())==473 and len(alt)==len(base)+2
 (OUT/'facility_geographic_QA.csv.gz').rename(OUT/'hypothetical_facility_geographic_QA.csv.gz')
 assert set(alt.id)-set(base.id)=={r['candidate_id'] for r in evidence['records']}
 with np.load(path) as z:
  indptr=z['indptr'];indices=z['indices'];weights=[z['seconds_'+s] for s in SCENARIOS];tf=Transformer.from_crs(4326,3763,always_xy=True);xx,yy=tf.transform(z['longitude'],z['latitude']);xy=np.column_stack([xx,yy]);del xx,yy
 n=len(xy);assert n==5171924
 tree=cKDTree(xy);orig=d[['easting_3763_m','northing_3763_m']].to_numpy();osnap,oi=tree.query(orig,workers=2);oi=oi.astype(np.int32);assert np.array_equal(oi,d.nearest_road_vertex.to_numpy()) and np.allclose(osnap,d.nearest_road_snap_m,atol=2e-6,rtol=0)
 sels={};snaprows=[]
 for svc in SERVICES:
  sels[svc],t=c.targets(alt,tree,tf,svc);snaprows.append(t[t.id.isin([r['candidate_id'] for r in evidence['records']])]);assert (snaprows[-1].snap_status=='INCLUDED').all() and len(snaprows[-1])==2
 save(pd.concat(snaprows,ignore_index=True),'candidate_snap_QA.csv');del tree
 ar=next(x for x in m['release_assets'] if x['name'].endswith('cells.zip'));zp=b.get_release(m['release_tag'],ar['name'],ar)
 diffs=[];cells=[];controlqa=None;routeqa=[]
 with zipfile.ZipFile(zp) as z:
  assert z.testzip() is None
  for sc,wgt in zip(SCENARIOS,weights):
   rev=csr_matrix((wgt,indices,indptr),shape=(n,n)).transpose().tocsr()
   if sc=='A':
    v,_=route_one(rev,xy,orig,oi,osnap,control);err=float(np.max(np.abs(d.emergency_candidate_seconds.to_numpy(float)-v['candidate_seconds'])));assert err<=2e-6 and np.array_equal(v['time_class'],d.emergency_time_class.to_numpy());controlqa=dict(status='PASS',max_abs_seconds_difference=err);del v
   for svc in SERVICES:
    parts=[]
    prefix='cells/'+svc+'_'+sc+'_'
    for a0 in m['file_manifest']:
     if a0['path'].startswith(prefix):
      bb=z.read(a0['path']);assert len(bb)==a0['bytes'] and hashlib.sha256(bb).hexdigest()==a0['sha256'];parts.append(pd.read_csv(io.BytesIO(bb),compression='gzip',dtype={'bgri2021':str}))
    assert len(parts)==8
    old=pd.concat(parts,ignore_index=True).sort_values('bgri2021').reset_index(drop=True);assert np.array_equal(old.bgri2021,d.bgri2021) and np.array_equal(old.population_2021,d.population_2021)
    v,q=route_one(rev,xy,orig,oi,osnap,sels[svc]);routeqa.append(dict(scenario=sc,service=svc,**q))
    # Compare both routing scopes, with original denominator and explicit NO_DATA.
    for scope in b.SCOPES:
     k='seconds' if scope==b.SCOPES[0] else 'candidate_seconds';x=old[k].to_numpy(float);y=v[k];vx=np.isfinite(x);vy=np.isfinite(y)
     common=vx&vy;shared=common&(old.origin_vertex.to_numpy()==v['origin_vertex']);max_increase=float(np.max(y[shared]-x[shared]));print('Monotonicity check '+sc+' / '+svc+' / '+scope+' max seconds increase '+str(max_increase),flush=True);assert max_increase<=0.002,(sc,svc,scope,max_increase) # independent baseline persisted at 8 decimal degree precision
     for level,code,name,ix in b.group_indices(d):
      xx0=x[ix];yy0=y[ix];before=np.isfinite(xx0);after=np.isfinite(yy0)
      for age,col in b.AGES.items():
       w=d[col].to_numpy(np.int64)[ix];pop=int(w.sum());p0=int(w[before].sum());p1=int(w[after].sum());q0=b.stats(xx0[before],w[before]);q1=b.stats(yy0[after],w[after]);h=dict(scenario=sc,service=svc,scope=scope,level=level,geography_code=code,geography_name=name,age_group=age,population=pop,routed_before=p0,routed_if_both=p1,no_data_before=pop-p0,no_data_if_both=pop-p1,p50_before=q0['p50_minutes'],p50_if_both=q1['p50_minutes'],p90_before=q0['p90_minutes'],p90_if_both=q1['p90_minutes'])
       for th in [5,10,15,30,45,60]:
        x0=int(w[before&(xx0<=th*60)].sum());x1=int(w[after&(yy0<=th*60)].sum());diffs.append(h|dict(threshold_minutes=th,pop_le_before=x0,pop_le_if_both=x1,pop_le_delta=x1-x0,pct_le_before=100*x0/pop if pop else None,pct_le_if_both=100*x1/pop if pop else None,pct_delta_pp=100*(x1-x0)/pop if pop else None))
    p=d[b.BASECOLS].copy();p['baseline_seconds']=old.seconds;p['conditional_seconds']=v['seconds'];p['baseline_candidate_seconds']=old.candidate_seconds;p['conditional_candidate_seconds']=v['candidate_seconds'];p['candidate_id']=v['nearest_destination_id'] if 'nearest_destination_id' in v else ''
    for code,ix in d.groupby('nuts3_2024').indices.items():save(p.iloc[ix],f'cells/{svc}_{sc}_{code}.csv.gz')
    print('Sensitivity route '+sc+' / '+svc,flush=True)
   del rev;gc.collect()
 a=pd.DataFrame(diffs);assert len(a)==3*3*2*95*4*6
 for k,g in a.groupby(['scenario','service','scope','age_group','threshold_minutes']):
  for col in ['population','pop_le_before','pop_le_if_both','no_data_before','no_data_if_both']:assert g.loc[g.level=='NUTS2',col].sum()==g.loc[g.level=='NUTS3',col].sum()==g.loc[g.level=='MUNICIPIO',col].sum()
 save(a,'territorial_sensitivity.csv.gz');p=a[(a.scope==b.SCOPES[0])&(a.threshold_minutes==30)&(a.age_group=='TOTAL')];save(p[p.level.isin(['NUTS2','NUTS3'])],'nuts2_nuts3_30min.csv');save(p[p.level=='MUNICIPIO'],'municipal_30min.csv')
 qa=dict(status='PASS_CONDITIONAL_MODEL_NOT_ACTUAL_OPERATION',inventory_completeness='NOT_VALIDATED_AS_EXHAUSTIVE',baseline_manifest=PREV+'/manifest.json',baseline_release=m['release_url'],baseline_pin=PIN,candidate_evidence=CAND,candidates=2,baseline_norte_records=471,hypothetical_norte_records=473,CAOP_check='PASS',routing_control=controlqa,route_scenarios=routeqa,origin_cells=len(d),population=int(d.population_2021.sum()),summary_rows=len(a),scope=QUAL)
 write('qa.json',qa);(OUT/'README.md').write_text('# Bragança and Macedo CTT premises — operational sensitivity\n\n'+QUAL+'\n');print('TTM '+p[p.geography_code.eq('PT11E')].to_json(orient='records'),flush=True);publish(qa)

def publish(qa):
 files=sorted(f for f in OUT.rglob('*') if f.is_file());zpath=P/'MN-SIG-CIDADAO-CTT-sensitivity.zip'
 with zipfile.ZipFile(zpath,'w',zipfile.ZIP_DEFLATED) as z:
  for f in files:z.write(f,f.relative_to(OUT))
 with zipfile.ZipFile(zpath) as z:assert z.testzip() is None
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN F239 Bragança and Macedo conditional accessibility sensitivity','--notes',QUAL)
 rel=call('GET','/releases/tags/'+TAG);vr=P/'readback';vr.mkdir(exist_ok=True);gh('release','upload',TAG,str(zpath),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',zpath.name,'--dir',str(vr));assert sha(vr/zpath.name)==sha(zpath)
 pid='MN-SIG-CIDADAO-CTT-SENSITIVITY';m=dict(product_id=pid,version='1.0.0',title='Sensibilidade da acessibilidade — antigos Espaços Cidadão CTT de Bragança e Macedo de Cavaleiros',source_set_ids=['F239','F18','F67','F66'],parent_product='MN-SIG-BGRI-N1-CIDADAO v1.1.1',release_tag=TAG,release_url=rel['html_url'],release_assets=[dict(name=zpath.name,bytes=zpath.stat().st_size,sha256=sha(zpath),readback='PASS')],file_manifest=[dict(path=str(f.relative_to(OUT)),bytes=f.stat().st_size,sha256=sha(f)) for f in files],qa=qa,authority='PRIVATE_ANALYTICAL_LAYER',evidence_class='hypothetical_sensitivity',site_access='private',public_delivery_authorized=False,code_commit=CODE,completed_at=DATE(),canonical_observation_delta=0,canonical_source_set_delta=0)
 mf=write('manifest.json',m);gh('release','upload',TAG,str(mf),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',mf.name,'--dir',str(vr));assert sha(vr/mf.name)==sha(mf)
 for attempt in range(5):
  h=call('GET','/git/ref/heads/'+BRANCH)['object']['sha'];idx=json.loads(b.raw('statistics/derived/index.json',h));cat=json.loads(b.raw('statistics/catalogue-current.json',h));delivery=json.loads(b.raw('statistics/analytical-delivery/index.json',h));internal=json.loads(b.raw('statistics/internal-assessment/index.json',h))
  e=dict(product_id=pid,version='1.0.0',title=m['title'],manifest_path=ROOT+'/manifest.json',release_tag=TAG,release_url=m['release_url'],site_access='private',public_delivery_authorized=False,evidence_class='hypothetical_sensitivity',qa_state=qa['status'],inventory_completeness='NOT_VALIDATED_AS_EXHAUSTIVE');assert not any(x['product_id']==pid for x in idx['products']);idx['products'].append(e);cat['mn_sig_cidadao_ctt_sensitivity']=e
  names=['nuts2_nuts3_30min.csv','municipal_30min.csv','candidate_snap_QA.csv'];assets=[]
  for name in names:
   p=OUT/name;assets.append(dict(kind='git',label=name,path=ROOT+'/'+name,ref=BRANCH,url='https://github.com/'+REPO+'/blob/'+BRANCH+'/'+ROOT+'/'+name,bytes=p.stat().st_size,sha256=sha(p),rows=len(pd.read_csv(p)),role='qualified_internal_sensitivity',format='csv',gzip=False,preview=True,qualification=QUAL))
  assets.append(dict(kind='release',label=zpath.name,tag=TAG,url=m['release_url'].replace('/tag/','/download/')+'/'+zpath.name,bytes=zpath.stat().st_size,sha256=sha(zpath),role='private_verified_analytical_archive',preview=False,format=None,gzip=False,asset_id=None))
  delivery['derived'][pid]=dict(id=pid,title=m['title'],version='1.0.0',state='AVAILABLE_INTERNAL_QUALIFIED',manifest_path=ROOT+'/manifest.json',source_ids=m['source_set_ids'],qualification=QUAL,assets=assets,public_delivery_authorized=False,internal_assessment='AVAILABLE_INTERNAL_QUALIFIED');internal['derived_records'][pid]=dict(product_id=pid,manifest_path=ROOT+'/manifest.json',source_set_ids=m['source_set_ids'],decision='AVAILABLE_INTERNAL_QUALIFIED',prior_site_access='private',asset_links=len(assets),qualification=QUAL)
  f={'statistics/derived/index.json':js(idx),'statistics/catalogue-current.json':js(cat),'statistics/analytical-delivery/index.json':js(delivery),'statistics/internal-assessment/index.json':js(internal)}
  for name in ['manifest.json','qa.json','README.md']+names:f[ROOT+'/'+name]=(OUT/name).read_bytes()
  elems=[]
  for p,bb in f.items():
   oid=call('POST','/git/blobs',{'content':base64.b64encode(bb).decode(),'encoding':'base64'})['sha'];assert oid==hashlib.sha1(b'blob '+str(len(bb)).encode()+b'\0'+bb).hexdigest();elems.append(dict(path=p,mode='100644',type='blob',sha=oid))
  tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+h)['tree']['sha'],'tree':elems})['sha'];cm=call('POST','/git/commits',{'message':'MN: register Bragança and Macedo conditional accessibility sensitivity separately from fixed network','tree':tree,'parents':[h]})['sha']
  try:call('PATCH','/git/refs/heads/'+BRANCH,{'sha':cm,'force':False})
  except urllib.error.HTTPError as ex:
   if ex.code not in (409,422):raise
   continue
  for e in elems:assert call('GET','/contents/'+e['path']+'?ref='+cm)['sha']==e['sha']
  print('SENSITIVITY_REGISTERED '+cm,flush=True);return
 raise RuntimeError('Catalogue contention; validated private release retained')
if __name__=='__main__':main()

#!/usr/bin/env python3
"""Additive educational accessibility extension using previously acquired official F209 and F18; writes private repo only."""
import os, json, hashlib, pathlib, zipfile, urllib.error, gc
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from pyproj import Transformer
import mn_sig_bgri_scenarios as b
from mn_f68_cos2025_refresh import call, gh, sha, js, contents, DATE, REPO, BRANCH, TOKEN, RUN, CODE
ROOT='statistics/derived/service-accessibility/20261219/edu23-v1.0.0'
PIN='74167347983c48c300cc3dacdc6913e9e0ef3099'
SOURCE='statistics/derived/service-accessibility/20261218/products/points_education_2026_v2026_11_PT.csv.gz'
F209_SHA='d85254a0d24735ba5162959cbca32377270320bfdba890f953d524ccbb58ca9a'
TAG='mn-sig-edu23-v1-'+RUN
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-edu23';P.mkdir(exist_ok=True)
OUT=P/'products';OUT.mkdir(exist_ok=True)
SERVICES=['ISCED2_ALL','ISCED2_PUBLIC','ISCED3_ALL','ISCED3_PUBLIC']
SCENARIOS=b.SCENARIOS;AGES=b.AGES; BANDS=b.BANDS;BREAKS=b.BREAKS
def log(s):print(s,flush=True)
def save(d,name):
 p=OUT/name;p.parent.mkdir(exist_ok=True,parents=True)
 d.to_csv(p,index=False,compression={'method':'gzip','mtime':0} if str(p).endswith('.gz') else None,na_rep='',float_format='%.8f')
 return p
def write(name,obj):
 p=OUT/name;p.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n');return p
def load():
 old=json.loads(b.raw(b.OLD+'/manifest.json',b.OLD_COMMIT));assert old['version']=='1.0.0'
 m=json.loads(b.raw(b.ROOT+'/manifest.json',PIN));assert m['version']=='2.0.0' and m['qa']['native_population_qa']['native_ids_territory_and_three_census_weights_exact']=='PASS'
 parts=[b.readcsv(b.verified(b.OLD+'/'+a['path'],b.OLD_COMMIT,a),dtype={x:str for x in b.IDCOLS}) for a in old['assets'] if a['path'].startswith('cells/')]
 d=pd.concat(parts,ignore_index=True).sort_values('bgri2021').reset_index(drop=True)
 assert len(d)==69338 and d.bgri2021.is_unique and d.population_2021.sum()==3586586 and d.municipality_code.nunique()==86 and d.nuts3_2024.nunique()==8
 for c in ('population_2021','population_0_14','population_65plus'):
  assert d[c].notna().all() and (d[c]>=0).all() and (d[c]%1==0).all();d[c]=d[c].astype(np.int64)
 d['population_15_64']=d.population_2021-d.population_0_14-d.population_65plus
 for k,c in AGES.items():assert int(d[c].sum())==m['qa']['native_population_qa']['census_population_totals'][k]
 f=b.raw(SOURCE,PIN);assert hashlib.sha256(f).hexdigest()==F209_SHA
 schools=b.readcsv(f,dtype={'id':str});assert len(schools)==8677 and schools.id.is_unique
 w=json.loads(b.raw(b.WEIGHT_RECEIPT,PIN));assert w['baseline_graph_sha256']==b.GRAPH_SHA and w['baseline_exact_array_identity']
 wa=next(x for x in w['assets'] if x['name']=='F18-graph-speed-weights.npz');assert wa['sha256']==b.WEIGHT_SHA
 path=b.get_release(b.WEIGHT_TAG,wa['name'],wa)
 log('Verified registered source and graph hashes; inherited exact INE census weights and origin locations.')
 return d,schools,path
def route_one(rev,xy,orig,oi,osnap,selected):
 n=len(xy);ti,ts,fids=selected
 aug=csr_matrix((np.concatenate([rev.data.astype(np.float64),ts]),np.concatenate([rev.indices,ti]),np.append(rev.indptr,rev.nnz+len(ti)).astype(np.int32)),shape=(n+1,n+1))
 ds,pred=dijkstra(aug,directed=True,indices=n,return_predecessors=True)
 finite=np.isfinite(ds[:n]);use_i=oi.copy();use_snap=osnap.copy();fallback=~finite[oi]
 if fallback.any():
  ids=np.flatnonzero(finite);rt=cKDTree(xy[ids]);dst,j=rt.query(orig[fallback],workers=2);use_i[fallback]=ids[j];use_snap[fallback]=dst;del rt,ids
 assert np.isfinite(ds[use_i]).all()
 t=ds[use_i]+use_snap*.18;good=use_snap<=1000.
 node=use_i.copy();active=np.ones(len(node),bool);loops=0
 while active.any():
  ix=np.flatnonzero(active);pa=pred[node[ix]];assert (pa>=0).all()
  done=pa==n;active[ix[done]]=False;node[ix[~done]]=pa[~done];loops+=1;assert loops<100000
 k=np.searchsorted(ti,node);assert np.array_equal(ti[k],node)
 rng=np.random.default_rng(20261219);ii=rng.integers(0,n,size=60000);jj=rev.indptr[ii];v=jj<rev.indptr[ii+1];ii=ii[v];jj=jj[v]
 a=ds[ii];r=ds[rev.indices[jj]];v=np.isfinite(a)&np.isfinite(r)
 assert (r[v]<=a[v]+rev.data[jj][v]+1e-6).all() and (ds[ti]<=ts+1e-6).all()
 return dict(candidate_seconds=t,seconds=np.where(good,t,np.nan),origin_vertex=use_i,origin_snap_m=use_snap,reachable_vertex_fallback=fallback,nearest_facility_id=fids[k],time_class=np.array(BANDS)[b.band(np.where(good,t,np.nan))]),dict(reachable_graph_nodes=int(finite.sum()),max_predecessor_iterations=loops)
def targets(f,tree,tf,svc,level,public):
 q=f[f['ISCED_'+str(level)].astype(str).str.lower().eq('true') & f.coordinate_status.eq('VALID_RANGE_SOURCE_QUALITY_SEPARATE')].copy()
 if public:q=q[q.public_private=='PUBLIC'].copy()
 assert q.id.is_unique and len(q)>0
 domain=q.lon.between(-9.8,-6.0)&q.lat.between(38.9,42.3)
 q['snap_distance_m']=np.nan;q['snap_graph_vertex']=-1
 xx,yy=tf.transform(q.loc[domain,'lon'].to_numpy(),q.loc[domain,'lat'].to_numpy())
 dist,idx=tree.query(np.column_stack([xx,yy]),workers=2);q.loc[domain,'snap_distance_m']=dist;q.loc[domain,'snap_graph_vertex']=idx
 q['snap_status']=np.select([~domain,q.snap_distance_m.gt(500.)],['OUTSIDE_GRAPH_BBOX','SNAP_GT_500M'],'INCLUDED')
 q['destination_connector_seconds']=q.snap_distance_m*.18;q['service']=svc
 incl=q[q.snap_status=='INCLUDED'].sort_values(['destination_connector_seconds','id']).drop_duplicates('snap_graph_vertex').sort_values('snap_graph_vertex')
 ti=incl.snap_graph_vertex.to_numpy(np.int32);ts=np.maximum(incl.destination_connector_seconds.to_numpy(float),1e-6);assert len(ti)>0
 return (ti,ts,incl.id.to_numpy()), q[['service','id','lat','lon','public_private','nuts3_current','municipality_code','snap_distance_m','snap_graph_vertex','destination_connector_seconds','snap_status']]
def main():
 assert TOKEN and call('GET','')['private'] is True
 d,f,path=load();n=5171924
 with np.load(path) as z:
  indptr=z['indptr'];indices=z['indices'];weights=[z['seconds_'+s] for s in SCENARIOS]
  tf=Transformer.from_crs(4326,3763,always_xy=True);xx,yy=tf.transform(z['longitude'],z['latitude']);xy=np.column_stack([xx,yy]);del xx,yy
 assert len(xy)==n and len(indices)==10042542 and len(indptr)==n+1
 assert np.all(np.isfinite(weights[0])&np.isfinite(weights[1])&np.isfinite(weights[2])&(weights[0]>0)&(weights[0]<=weights[1])&(weights[1]<=weights[2]))
 tree=cKDTree(xy);orig=d[['easting_3763_m','northing_3763_m']].to_numpy();osnap,oi=tree.query(orig,workers=2);oi=oi.astype(np.int32)
 assert np.array_equal(oi,d.nearest_road_vertex.to_numpy()) and np.allclose(osnap,d.nearest_road_snap_m,atol=2e-6,rtol=0)
 sel={};targs=[];metrics=[];res={}
 for svc,l,pub in [('ISCED1_CONTROL',1,False),('ISCED2_ALL',2,False),('ISCED2_PUBLIC',2,True),('ISCED3_ALL',3,False),('ISCED3_PUBLIC',3,True)]:
  sel[svc],t=targets(f,tree,tf,svc,l,pub);targs.append(t)
 del tree
 control=None
 for sc,w in zip(SCENARIOS,weights):
  rev=csr_matrix((w,indices,indptr),shape=(n,n)).transpose().tocsr()
  if sc=='A':
   got,_=route_one(rev,xy,orig,oi,osnap,sel['ISCED1_CONTROL'])
   prev=d.schools_candidate_seconds.to_numpy(float);err=float(np.max(np.abs(prev-got['candidate_seconds'])))
   assert err<=2e-6 and np.array_equal(got['time_class'],d.schools_time_class.to_numpy()),err
   control={'status':'PASS','max_abs_seconds_difference':err,'class_identity':True}
   del got
  for s in SERVICES:
   v,q=route_one(rev,xy,orig,oi,osnap,sel[s])
   if sc!='A':
    prior=res['A' if sc=='B' else 'B',s]
    assert np.array_equal(v['origin_vertex'],prior['origin_vertex']) and np.array_equal(np.isfinite(v['seconds']),np.isfinite(prior['seconds']))
    assert np.all(v['candidate_seconds']>=prior['candidate_seconds']-1e-6)
   res[sc,s]=v
   t=targs[SERVICES.index(s)+1] # target QA for this service
   ok=np.isfinite(v['seconds'])
   metrics.append(dict(scenario=sc,service=s,input_destinations=len(t),included_destinations=int(t.snap_status.eq('INCLUDED').sum()),distinct_target_nodes=len(sel[s][0]),population_routed=int(d.population_2021[ok].sum()),population_no_data=int(d.population_2021[~ok].sum()),fallback_origin_cells=int(v['reachable_vertex_fallback'].sum()),**q))
   log('Route verified: '+sc+' / '+s)
  for level in (2,3):
   a=res[sc,f'ISCED{level}_ALL'];p=res[sc,f'ISCED{level}_PUBLIC'];shared=a['origin_vertex']==p['origin_vertex']
   assert np.all(a['candidate_seconds'][shared]<=p['candidate_seconds'][shared]+1e-6)
  del rev;gc.collect()
 save(pd.concat(targs,ignore_index=True),'facility_snap_QA.csv.gz')
 # Source-derived 95 territorial units, same age weights, seven classes and separate no-data.
 summary=[];bands=[];cum=[];tails=[];trans=[]
 for sc in SCENARIOS:
  for s in SERVICES:
   v=res[sc,s];a=res['A',s]['seconds'];t=v['seconds'];bc=b.band(t)
   for level,code,name,ix in b.group_indices(d):
    tt=t[ix];aa=a[ix];valid=np.isfinite(tt);base=np.isfinite(aa)
    assert np.array_equal(valid,base)
    for age,col in AGES.items():
     ww=d[col].to_numpy(np.int64)[ix];pop=int(ww.sum());r=int(ww[valid].sum());no=pop-r
     h=dict(scenario=sc,service=s,scope='PRIMARY_SNAP_LE1000M',level=level,geography_code=code,geography_name=name,age_group=age,population=pop,population_routed=r,population_no_data=no,subsections=len(ix),subsections_routed=int(valid.sum()),coverage_pct=100*r/pop if pop else None)
     row=h|b.stats(tt[valid],ww[valid])
     for i,lbl in enumerate(BANDS):
      ct=int(ww[bc[ix]==i].sum());pct=100*ct/pop if pop else None;row['pop_'+lbl]=ct;row['pct_'+lbl]=pct;bands.append(h|dict(time_class=lbl,class_order=i+1,class_population=ct,share_pct=pct))
     assert sum(row['pop_'+lbl] for lbl in BANDS)==pop
     summary.append(row)
     for th in BREAKS:
      le=int(ww[valid&(tt<=th)].sum());gt=int(ww[valid&(tt>th)].sum());assert le+gt+no==pop
      cum.append(h|dict(threshold_minutes=int(th/60),population_le=le,population_gt=gt,pct_le=100*le/pop if pop else None,pct_gt=100*gt/pop if pop else None))
      if th in (1800,3600):
       tail=valid&(tt>th);prev=int(ww[base&(aa>th)].sum());new=int(ww[valid&(aa<=th)&tail].sum());assert prev+new==gt
       tails.append(h|dict(threshold_minutes=int(th/60),population_gt=gt,pct_gt_all_group=100*gt/pop if pop else None,pct_gt_routed_group=100*gt/r if r else None,population_gt_baseline_A=prev,population_newly_gt_vs_A=new,population_weighted_excess_person_minutes=float(np.dot(ww[tail],(tt[tail]-th)/60)))|{'tail_'+k:v for k,v in b.stats(tt[tail],ww[tail]).items()})
 a=pd.DataFrame(summary);l=pd.DataFrame(bands);c=pd.DataFrame(cum);tail=pd.DataFrame(tails)
 assert len(a)==4560 and len(l)==36480 and len(c)==27360 and len(tail)==9120
 countcols=['population','population_routed','population_no_data']+['pop_'+x for x in BANDS]
 for k,g in a.groupby(['scenario','service','age_group']):
  for col in countcols:assert g.loc[g.level=='NUTS2',col].sum()==g.loc[g.level=='NUTS3',col].sum()==g.loc[g.level=='MUNICIPIO',col].sum()
 aa=a.set_index(['scenario','service','level','geography_code','age_group'])
 for col in countcols:
  z=aa[col].unstack('age_group');assert (z.TOTAL==z.AGE_0_14+z.AGE_15_64+z.AGE_65PLUS).all()
 for sc in SCENARIOS:
  for s in SERVICES:
   v=res[sc,s];part=d[b.BASECOLS].copy()
   for k,x in v.items():part[k]=x
   for code,ix in d.groupby('nuts3_2024').indices.items():
    save(part.iloc[ix],f'cells/{s}_{sc}_{code}.csv.gz')
 # Additional same-territory tail transition counts and explicit missingness; A/B/C ordered.
 for s in SERVICES:
  for first,last in [('A','B'),('A','C'),('B','C')]:
   lo=res[first,s]['seconds'];hi=res[last,s]['seconds']
   for level,code,name,ix in b.group_indices(d):
    x=lo[ix];y=hi[ix];valid=np.isfinite(x)&np.isfinite(y)
    for age,col in AGES.items():
     w=d[col].to_numpy(np.int64)[ix]
     for th in (1800,3600):
      entered=valid&(x<=th)&(y>th);persist=valid&(x>th)&(y>th);ex=valid&(x>th)&(y<=th);assert not ex.any()
      trans.append(dict(service=s,scenario_from=first,scenario_to=last,level=level,geography_code=code,geography_name=name,age_group=age,threshold_minutes=int(th/60),population=int(w.sum()),population_newly_gt=int(w[entered].sum()),population_persist_gt=int(w[persist].sum()),population_exiting_gt=int(w[ex].sum()),population_no_data=int(w[~valid].sum())))
 for x,name in [(a,'territorial_summary_primary.csv.gz'),(l,'territorial_classes.csv.gz'),(c,'territorial_cumulative.csv.gz'),(tail,'territorial_tail_30_60_primary.csv.gz'),(pd.DataFrame(trans),'territorial_tail_transitions.csv.gz')]:save(x,name)
 for level,name in [('NUTS2','norte'),('NUTS3','nuts3')]:
  save(a[a.level==level],name+'_summary_primary.csv');save(tail[tail.level==level],name+'_tail_30_60_primary.csv')
 # Serialized independent row counts and class checks, all 12 origin/network/scenarios.
 for sc in SCENARIOS:
  for s in SERVICES:
   q=pd.concat([pd.read_csv(x,dtype={'bgri2021':str}) for x in sorted((OUT/'cells').glob(s+'_'+sc+'_*.csv.gz'))]).sort_values('bgri2021').reset_index(drop=True)
   assert len(q)==len(d) and np.array_equal(q.bgri2021,d.bgri2021) and np.array_equal(q.population_2021,d.population_2021)
   v=res[sc,s];assert np.array_equal(q.time_class,v['time_class']) and np.allclose(q.seconds,v['seconds'],atol=1e-7,rtol=0,equal_nan=True)
 qa={'status':'PASS_WITH_EXPLICIT_SOURCE_AND_MODEL_RESERVATIONS','control_ISCED1_A_reproduction':control,'routes':metrics,'source_F209_sha256':F209_SHA,'source_F18_weights_sha256':b.WEIGHT_SHA,'inherited_BRGI_native_QA_pin':PIN,'origin_cells':69338,'summary_rows':len(a),'class_rows':len(l),'tail_rows':len(tail),'transition_rows':len(trans),'reconciliation':'PASS','serialized_row_check':'PASS','no_data_separate':True,'public_delivery_authorized':False}
 write('qa.json',qa)
 (OUT/'README.md').write_text('# MN-SIG-BGRI-N1-EDU23 v1.0.0\n\nPrivate additive product, F209 22/09/2026 ISCED2 and ISCED3, all institutions and public-only. Same F67 census origins, F18 A/B/C, 500m destination and 1000m origin connector at 20km/h, network surrounding Norte; no OSM facility POIs or 2023 data. A modelled free flow, B/C uncalibrated modelled speeds. Seven classes plus NO_DATA, P50/P90, mean worst decile, 30/60 tails and transitions. 0–14 and 15–64 are census population, not school enrolment or precise target ages. Source coordinate precision unspecified; cannot imply vacancies, opening, attendance or entitlement. No publication.\n')
 publish(qa)
def publish(qa):
 files=[f for f in OUT.rglob('*') if f.is_file()]
 zfiles=[]
 for name,members in [('cells',[f for f in files if f.parent.name=='cells']),('territorial',[f for f in files if f.parent==OUT])]:
  z=P/f'MN-SIG-EDU23-{name}.zip'
  with zipfile.ZipFile(z,'w',zipfile.ZIP_DEFLATED) as a:
   for f in sorted(members):a.write(f,f.relative_to(OUT))
  with zipfile.ZipFile(z) as a:assert a.testzip() is None
  zfiles.append(z)
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG-EDU23 v1.0.0 — educational accessibility','--notes','Private analytical extension, official F209 current inventory, existing F18 weights; no public delivery.')
 rel=call('GET','/releases/tags/'+TAG);vr=P/'readback';vr.mkdir(exist_ok=True);records=[]
 for f in zfiles:
  gh('release','upload',TAG,str(f),'--repo',REPO)
  gh('release','download',TAG,'--repo',REPO,'--pattern',f.name,'--dir',str(vr));assert sha(vr/f.name)==sha(f)
  records.append(dict(name=f.name,bytes=f.stat().st_size,sha256=sha(f),readback='PASS'))
 m={'product_id':'MN-SIG-BGRI-N1-EDU23','version':'1.0.0','title':'Mobilidade Norte — acessibilidade rodoviária ao ensino ISCED 2 e 3, total e rede pública','parent_product':'MN-SIG-BGRI-N1 v2.0.0','parent_pin':PIN,'source_set_ids':['F67','F18','F68','F207','F209'],'source_reference':SOURCE,'source_sha256':F209_SHA,'release_tag':TAG,'release_url':rel['html_url'],'release_assets':records,'file_manifest':[dict(path=str(f.relative_to(OUT)),bytes=f.stat().st_size,sha256=sha(f)) for f in sorted(files)],'qa':qa,'authority':'PRIVATE_ANALYTICAL_LAYER','evidence_class':'estimated','site_access':'private','public_delivery_authorized':False,'code_commit':CODE,'completed_at':DATE(),'canonical_observation_delta':0,'canonical_source_set_delta':0}
 mf=write('manifest.json',m);gh('release','upload',TAG,str(mf),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',mf.name,'--dir',str(vr));assert sha(vr/mf.name)==sha(mf)
 for attempt in range(5):
  h=call('GET','/git/ref/heads/'+BRANCH)['object']['sha'];idx,_=contents('statistics/derived/index.json',h);cat,_=contents('statistics/catalogue-current.json',h)
  entry={'product_id':m['product_id'],'version':m['version'],'title':m['title'],'manifest_path':ROOT+'/manifest.json','site_access':'private','public_delivery_authorized':False,'evidence_class':'estimated','release_tag':TAG,'release_url':m['release_url'],'qa_state':qa['status'],'parent_product':m['parent_product']}
  assert not any(x['product_id']==entry['product_id'] for x in idx['products']),'prior extension exists; preserve verified release, reconcile separately'
  idx['products'].append(entry);cat['mn_sig_edu23']=entry|{'canonical_observation_delta':0,'canonical_source_set_delta':0,'summary_rows':qa['summary_rows']}
  f={'statistics/derived/index.json':js(idx),'statistics/catalogue-current.json':js(cat)}
  for name in ['manifest.json','qa.json','README.md','norte_summary_primary.csv','norte_tail_30_60_primary.csv','nuts3_summary_primary.csv','nuts3_tail_30_60_primary.csv']:f[ROOT+'/'+name]=(OUT/name).read_bytes()
  elems=[]
  import base64
  for p,bb in f.items():
   oid=call('POST','/git/blobs',{'content':base64.b64encode(bb).decode(),'encoding':'base64'})['sha'];assert oid==hashlib.sha1(b'blob '+str(len(bb)).encode()+b'\0'+bb).hexdigest();elems.append(dict(path=p,mode='100644',type='blob',sha=oid))
  tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+h)['tree']['sha'],'tree':elems})['sha']
  cm=call('POST','/git/commits',{'message':'MN SIG: register ISCED2/3 public and all-institution accessibility extension','tree':tree,'parents':[h]})['sha']
  try:call('PATCH','/git/refs/heads/'+BRANCH,{'sha':cm,'force':False})
  except urllib.error.HTTPError as ex:
   if ex.code not in (409,422):raise
   continue
  for e in elems:assert call('GET','/contents/'+e['path']+'?ref='+cm)['sha']==e['sha']
  log('PRIVATE_CATALOGUE_REGISTERED '+cm);return
 raise RuntimeError('Private catalogue contention, verified release preserved')
if __name__=='__main__':main()

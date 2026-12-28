#!/usr/bin/env python3
"""Issue #57: exact frozen 476-record TdR339 reference, stabilized R8 origins only.
Private versioned candidate; no automatic adoption or change to frozen reference.
"""
import os, io, json, zipfile, pathlib, hashlib, base64, datetime, collections, gc
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from pyproj import Transformer
import mn_sig_point6_r7 as r7
import mn_sig_point6_r8_readback as independent
from mn_sig_point6_r7 import r5,r4,R4SHA,R6SHA,WEIGHT_SHA,SCENS,BANDS,band,TH,NATIVE,AGES,SECAGES,prior,save,write,log
from mn_f68_cos2025_refresh import call,gh,sha,js,REPO,BRANCH,RUN,CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-issue57';P.mkdir(exist_ok=True)
OUT=P/'products';OUT.mkdir(exist_ok=True);r7.OUT=OUT
SERVICES={'CIT':['CIDADAO_ALL','LOJA_CIDADAO','ESPACO_CIDADAO','CIDADAO_NORTE_ONLY']}
PRIMARY=SERVICES['CIT'];r7.PRIMARY=PRIMARY
MIR=r7.MIR
R8PIN='064f3fc2d11a584159b9f2f93c197bd6ccde894c'
REFPIN='9103b3ef4c3d7f6eaa0761a55ddb1605ccf5d3c1'
REFPATH='statistics/derived/service-accessibility/20261226/cidadao-tdr339-reference-v1.1.0/manifest.json'
R8PATH='statistics/derived/service-accessibility/20261228/origin-stabilized-r7-v0.1.0/manifest.json'
ROOT='statistics/derived/service-accessibility/20261228/cidadao-tdr339-origin-stabilized-v1.2.0-candidate/'
TARGET='mn-sig-tdr339-origin-r9-20261228'
TAG='mn-sig-tdr339-origin-stabilized-r9-'+RUN
DT={'bgri2021':str,'municipality_code':str,'nuts3_2024':str,'section_id':str,'representative_bgri2021':str}
def get(path,pin):
 return independent.get(path,pin)
def register(files):
 # A separate branch, based on the R8 registered commit; no canonical pointer changes.
 assert call('GET','')['private'] is True
 try:
  parent=call('GET','/git/ref/heads/'+TARGET)['object']['sha']
 except Exception as e:
  if getattr(e,'code',None)!=404:raise
  call('POST','/git/refs',{'ref':'refs/heads/'+TARGET,'sha':R8PIN});parent=R8PIN
 elems=[]
 for name,b in files.items():
  g=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
  obj=call('POST','/git/blobs',{'content':base64.b64encode(b).decode(),'encoding':'base64'});assert obj['sha']==g
  elems.append(dict(path=ROOT+name,mode='100644',type='blob',sha=g))
 tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+parent)['tree']['sha'],'tree':elems})['sha']
 commit=call('POST','/git/commits',{'message':'Issue #57: frozen TdR339 reference stabilized-origin candidate; independent QA','tree':tree,'parents':[parent]})['sha']
 assert call('GET','/git/ref/heads/'+TARGET)['object']['sha']==parent
 call('PATCH','/git/refs/heads/'+TARGET,{'sha':commit,'force':False})
 assert call('GET','/git/ref/heads/'+TARGET)['object']['sha']==commit
 for item in elems:
  obj=call('GET','/contents/'+item['path']+'?ref='+commit);assert obj['sha']==item['sha']
 assert get(REFPATH,commit)[1]==get(REFPATH,REFPIN)[1]
 log('R9 candidate commit '+commit)
 return commit
def route9(d,old,new,mask,j,full,gate6,manifests,zf,snap):
 p=r5.asset('mn-f18-speed-profiles-v1-50439934757','F18-graph-speed-weights.npz',WEIGHT_SHA)
 allts={};oldts={};metrics=[];mir=[]
 with np.load(p) as z:
  ids=z['osm_node_ids'];indptr=z['indptr'];indices=z['indices'];n=len(ids)
  assert n==5171924 and len(indices)==10042542
  x,y=Transformer.from_crs(4326,3763,always_xy=True).transform(z['longitude'],z['latitude']);xy=np.column_stack([x,y]);del x,y
  assert xy.shape==(n,2)
  weights={s:z['seconds_'+s] for s in SCENS}
 assert (weights['A']>0).all() and (weights['A']<=weights['B']).all() and (weights['B']<=weights['C']).all()
 tree=cKDTree(xy);order=np.argsort(ids);ss=ids[order]
 md,mi=tree.query(new,workers=2);d['nearest_road_vertex']=mi;d['nearest_road_snap_m']=md
 loc=next(x['proposed'] for x in full['selected_cases'] if x['bgri2021']==MIR)
 assert loc['path']==gate6['miranda']['exact_path'] and ids[loc['anchor_baseline_index']]==gate6['miranda']['anchor_osm_node']
 mpath=float(loc['added_local_network_m']);pop=d.population_2021.to_numpy()
 for sc in SCENS:
  G=csr_matrix((weights[sc],indices,indptr),shape=(n,n));assert G.has_sorted_indices;rev=G.T.tocsr()
  for k,svcs in SERVICES.items():
   for svc in svcs:
    selected=snap[k][(snap[k].service==svc)&(snap[k].snap_status=='INCLUDED')].sort_values(['destination_connector_seconds','id']).drop_duplicates('snap_graph_vertex').sort_values('snap_graph_vertex')
    ti=selected.snap_graph_vertex.to_numpy(np.int32);tc=np.maximum(selected.destination_connector_seconds.to_numpy(float),1e-6);fids=selected.id.astype(str).to_numpy()
    expected=next(x for x in (manifests[k]['qa']['routing_metrics'] if k=='CORE' else manifests[k]['qa']['routes']) if x['scenario']==sc and x['service']==svc)
    assert len(ti)==expected['distinct_target_nodes']
    aug=csr_matrix((np.concatenate([rev.data.astype(float),tc]),np.concatenate([rev.indices,ti]),np.append(rev.indptr,rev.nnz+len(ti)).astype(np.int32)),shape=(n+1,n+1))
    dist,pred=dijkstra(aug,directed=True,indices=n,return_predecessors=True)
    dist=dist[:n];assert np.isfinite(dist).sum()==expected['reachable_graph_nodes']
    om,oi,ot=r5.snaps(old,tree,xy,dist);prior_t=prior(zf,manifests,k,svc,sc,d)
    og=om<=1000;assert np.array_equal(og,np.isfinite(prior_t)),(svc,sc,'old mask')
    err=float(np.max(abs(prior_t[og]-ot[og])));assert err<1e-3,(svc,sc,err)
    dm,vi,tt=r5.snaps(new,tree,xy,dist)
    # Exact R6 origin-only local link: no new global through route.
    a=r5.route_local(loc,G,ids,order,ss,dist,20);b=r5.route_local(loc,G,ids,order,ss,dist,10)
    assert a is not None and b is not None and b>=a
    dm[j]=loc['off_network_m'];vi[j]=loc['anchor_baseline_index'];tt[j]=a*60
    good=(dm<=1000)&~mask;good[j]=True
    assert not (og&~good&(pop>0)).any(),(svc,sc,'inhabited regression')
    t=np.where(good,tt,np.nan)
    assert int(pop[~good].sum())==72 and int((~good&(pop>0)).sum())==27,(svc,sc,int(pop[~good].sum()))
    assert np.isfinite(t[good]).all()
    if sc!='A':
     before=allts['A' if sc=='B' else 'B',svc];assert np.array_equal(np.isfinite(before),good) and (t[good]>=before[good]-1e-6).all()
    # Follow the same predecessor chain and recover nearest registered facility for each admitted route.
    root=vi.copy();active=np.ones(len(root),bool);loops=0
    while active.any():
     ii=np.flatnonzero(active);parent=pred[root[ii]];assert (parent>=0).all()
     done=parent==n;active[ii[done]]=False;root[ii[~done]]=parent[~done];loops+=1;assert loops<100000
    fi=np.searchsorted(ti,root);assert np.array_equal(ti[fi],root)
    o=d.copy();o['scenario']=sc;o['service']=svc;o['seconds']=t;o['time_class']=BANDS[band(t)]
    o['nearest_facility_id']=np.where(good,fids[fi],'')
    o['origin_vertex']=vi;o['origin_snap_m']=dm;o['local_extension_m']=np.where(np.arange(len(d))==j,mpath,0.)
    o['road_plus_destination_s']=np.where(good,dist[vi],np.nan)
    o['reachable_vertex_fallback']=np.where(np.arange(len(d))==j,False,mi!=vi)
    o['status']=np.where(good,np.where(np.arange(len(d))==j,'ROUTED_VALIDATED_LOCAL_EXTENSION',np.where(mi==vi,'ROUTED_NEAREST_VERTEX','ROUTED_ALTERNATE_REACHABLE_VERTEX')),'NO_DATA_UNQUALIFIED_ORIGIN_NETWORK')
    o['prior_seconds']=prior_t;o['delta_seconds']=t-prior_t
    # Retain diagnostic times only in an explicitly named field, never in primary aggregation.
    o['unqualified_geometric_diagnostic_seconds']=np.where(good,np.nan,tt)
    o['candidate_seconds']=t
    for nuc,ix in d.groupby('nuts3_2024').indices.items():
     save(o.iloc[ix],f'cells/{svc}_{sc}_{nuc}.csv.gz')
    allts[sc,svc]=t;oldts[sc,svc]=prior_t
    mir.append(dict(service=svc,scenario=sc,minutes_20_kmh=a,minutes_10_kmh=b,facility_id=str(fids[fi[j]])))
    both=og&good;changed=both&(abs(t-prior_t)>1e-6)
    metrics.append(dict(service=svc,scenario=sc,baseline_cells_reproduced=len(d),old_reproduction_max_seconds=err,reachable_nodes=int(np.isfinite(dist).sum()),distinct_target_nodes=len(ti),prior_routed_cells=int(og.sum()),routed_cells=int(good.sum()),prior_no_data_population=int(pop[~og].sum()),no_data_population=int(pop[~good].sum()),no_data_inhabited_subsections=int((~good&(pop>0)).sum()),newly_routed_population=int(pop[~og&good].sum()),lost_inhabited_population=int(pop[og&~good].sum()),lost_uninhabited_units=int((og&~good).sum()),weighted_common_delta_minutes=float(np.average((t[both]-prior_t[both])/60,weights=pop[both])),changed_common_population=int(pop[changed].sum())))
    del aug,dist,pred,o;gc.collect()
    log('Full routing and prior reproduction PASS '+sc+' / '+svc)
  del G,rev;gc.collect()
  # Origin remains identical across scenarios; only times change.
 assert len(allts)==12;return allts,oldts,metrics,mir
def section_benchmark9(d,sec,mp,ts):
 st={};diagnostics=[];detail={};pop=d.population_2021.to_numpy(np.int64);secix=list(d.groupby('section_id',sort=True).indices.values());nt=len(sec);reps=sec.representative_index.to_numpy()
 for (sc,svc),t in ts.items():
  if svc not in PRIMARY:continue
  rt=t[reps];st[sc,svc]=rt;bp=np.zeros(nt,np.int64);hits=np.zeros((nt,6),np.int64)
  for j,ix in enumerate(secix):
   w=pop[ix];tt=t[ix];v=np.isfinite(tt)&(w>0);vv=tt[v];rv=int(w[v].sum());bp[j]=rv
   lo=float(vv.min()) if len(vv) else None;hi=float(vv.max()) if len(vv) else None
   row=dict(section_id=sec.section_id.iloc[j],scenario=sc,service=svc,population=int(w.sum()),representative_seconds=float(rt[j]) if np.isfinite(rt[j]) else None,benchmark_routed_population=rv,subsection_min_seconds=lo,subsection_max_seconds=hi,benchmark_mean_seconds=float(np.average(tt[v],weights=w[v])) if rv else None)
   for i,th in enumerate(TH):
    hit=int(w[v&(tt<=th*60)].sum());hits[j,i]=hit;row['benchmark_le'+str(th)]=hit;row['straddles_'+str(th)]=bool(0<hit<rv)
   if np.isfinite(rt[j]) and w.sum()>0:assert lo is not None and lo-1e-7<=rt[j]<=hi+1e-7
   diagnostics.append(row)
  mix=(hits>0)&(hits<bp[:,None]);inc=bp<sec.TOTAL.to_numpy();detail[sc,svc]=(mix,inc)
 save(pd.DataFrame(diagnostics),'section_route_diagnostics.csv.gz')
 assert len(diagnostics)==3493*12;return st,detail

def main():
 assert call('GET','')['private'] is True
 ref,refblob=get(REFPATH,REFPIN);r8,r8blob=get(R8PATH,R8PIN)
 assert refblob=='181e5546c5ce8f736d034d3f82b0b74ae9c42033'
 assert ref['release_tag']=='mn-sig-cidadao-tdr339-v11-51891491012'
 assert ref['qa']['reference_count']==476 and ref['analysis_reference']['lojas']==29 and ref['analysis_reference']['espacos']==447
 assert ref['qa']['source_F18_weights_sha256']==WEIGHT_SHA
 assert r8['release_status']=='REGISTERED_PRIVATE_ANALYTICAL_PRODUCT' and r8['qa']['F18_weights_sha256']==WEIGHT_SHA and r8['readback']['state']=='PASS'
 assert get(REFPATH,R8PIN)[1]==refblob
 z8=r5.zipped(r8,'MN-SIG-R7-territorial-section-products.zip')
 d=pd.read_csv(io.BytesIO(r5.member(z8,r8,'stabilized_origins_all_bgri.csv.gz')),compression='gzip',dtype=DT).sort_values('bgri2021').reset_index(drop=True)
 z8.close()
 assert len(d)==69338 and d.bgri2021.is_unique and d.population_2021.sum()==3586586
 assert (d.population_0_14+d.population_15_64+d.population_65plus==d.population_2021).all()
 old=d[['prior_easting_3763_m','prior_northing_3763_m']].to_numpy(float)
 new=d[['easting_3763_m','northing_3763_m']].to_numpy(float)
 mask=d.origin_point_method.eq('RESIDUAL_UNQUALIFIED_ORIGIN_NETWORK').to_numpy()
 assert mask.sum()==27 and d.population_2021[mask].sum()==72
 j=int(np.flatnonzero(d.bgri2021.eq(MIR))[0]);assert d.origin_point_method.iloc[j]=='COS_RESIDENTIAL_LOCAL_EXTENSION'
 full=json.loads(r5.asset(r5.R4TAG,'R4_full_case_QA.json',R4SHA).read_bytes())
 gate6=json.loads(r5.asset('mn-sig-stabilization-r6-52308084945','R6_targeted_gate.json',R6SHA).read_bytes())
 assert gate6['R4_full_sha256']==R4SHA and gate6['miranda']['qualified_all_33']
 assert set(d.bgri2021[mask])=={x['bgri2021'] for x in gate6['residuals']}
 # Exact archived destination snap table, not a reconstruction or new geocoding.
 z=r5.zipped(ref,'MN-SIG-CIDADAO-TDR339-territorial.zip')
 snapbytes=r5.member(z,ref,'facility_snap_QA.csv.gz')
 snap=pd.read_csv(io.BytesIO(snapbytes),compression='gzip',dtype={'id':str})
 for svc in PRIMARY:
  q=next(x for x in ref['qa']['routes'] if x['service']==svc and x['scenario']=='A')
  rows=snap[snap.service==svc]
  assert len(rows)==q['input_destinations'],(svc,len(rows),q['input_destinations'])
  assert rows.snap_status.eq('INCLUDED').sum()==q['included_destinations']
 # Exact inventory and manifest retained as lineage, with operational assumptions intact.
 inventory=r5.member(z,ref,'norte_facilities_analysis.csv')
 inv=pd.read_csv(io.BytesIO(inventory));assert len(inv)==476
 oldcell=r5.zipped(ref,'MN-SIG-CIDADAO-TDR339-cells.zip')
 log('Frozen inventory, snaps, road weights and exact registered R8 origins pinned')
 (OUT/'facility_snap_QA.csv.gz').write_bytes(snapbytes)
 (OUT/'norte_facilities_analysis.csv').write_bytes(inventory)
 (OUT/'municipal_reference_counts.csv').write_bytes(r5.member(z,ref,'municipal_reference_counts.csv'))
 z.close()
 ts,ots,metrics,mir=route9(d,old,new,mask,j,full,gate6,{'CIT':ref},{'CIT':oldcell},{'CIT':snap})
 oldcell.close()
 save(d,'stabilized_origins_all_bgri.csv.gz');save(pd.DataFrame(metrics),'routing_metrics.csv');save(pd.DataFrame(mir),'miranda_local_speed_sensitivity.csv')
 broad=r7.aggregate(d,ts,AGES,'SUBSECTION',ots)
 sec,mp,src=r7.section_data(d);st,detail=section_benchmark9(d,sec,mp,ts)
 section=r7.aggregate(sec,st,{k:k for k in SECAGES},'SECTION',detail=detail)
 # Native section results complement BGRI; benchmark common age thresholds, including absolute disagreement.
 common=[]
 for (sc,svc),t in ts.items():
  p=st[sc,svc][mp];v=np.isfinite(t);u=np.isfinite(p)
  for lev,code,name,ix in r7.groups(d):
   for age,col in AGES.items():
    w=d[col].to_numpy(np.int64)[ix];n=int(w.sum())
    for th in TH:
     a=v[ix]&(t[ix]<=th*60);b=u[ix]&(p[ix]<=th*60);n1=int(w[a].sum());n2=int(w[b].sum())
     common.append(dict(service=svc,scenario=sc,level=lev,geography_code=code,geography_name=name,age_group=age,threshold_minutes=int(th),population=n,subsection_population_le=n1,section_population_le=n2,delta_pp=100*(n2-n1)/n if n else None,absolute_disagreement_pop=int(w[a!=b].sum())))
 save(pd.DataFrame(common),'section/common_age_spatial_suitability_thresholds.csv.gz')
 # Useful compact comparison for catalogue and TdR intake. All six thresholds retained in full output.
 cmp=pd.read_csv(OUT/'subsection/prior_vs_stabilized_thresholds.csv.gz',dtype={'geography_code':str})
 c=cmp[(cmp.age_group=='TOTAL')&cmp.threshold_minutes.isin([15,30])].copy()
 c['prior_pct_le']=100*c.prior_population_le/c.population;c['updated_pct_le']=100*c.updated_population_le/c.population
 save(c,'territorial_delta_15_30_total.csv')
 region=c[c.level=='NUTS2'];n3=c[c.level=='NUTS3'];top=c[c.level=='MUNICIPIO'].assign(abs_pp=lambda x:x.delta_pct_points.abs()).sort_values('abs_pp',ascending=False).head(30)
 q=dict(state='ISSUE57_FROZEN_REFERENCE_R8_ORIGIN_CANDIDATE_QA_PASS',issue=57,run_id=RUN,code_commit=CODE,frozen_reference_pin=REFPIN,frozen_reference_manifest_blob=refblob,stabilized_origin_pin=R8PIN,stabilized_origin_manifest_blob=r8blob,reference_inventory_records=476,lojas=29,espacos=447,operational_assumptions_preserved=2,destination_snap_sha256=hashlib.sha256(snapbytes).hexdigest(),inventory_sha256=hashlib.sha256(inventory).hexdigest(),F18_weights_sha256=WEIGHT_SHA,subsections=len(d),population=int(d.population_2021.sum()),sections=len(sec),native_age_groups=len(SECAGES),section_population=int(sec.TOTAL.sum()),scenarios=list(SCENS),services=PRIMARY,routing_metrics=metrics,miranda=mir,no_data_population=72,no_data_inhabited_subsections=27,no_inhabited_regression=True,all_prior_routes_reproduced=True,demographic_interpolation=False,subsection_products=broad,section_products=section,regional_15_30_delta=independent.records(region),nuts3_15_30_delta=independent.records(n3),largest_municipal_15_30_changes=independent.records(top),canonical_observation_delta=0,editorial_reference_changed=False,CTT_sensitivity_changed=False,limitations=['Same adopted 476-record analysis inventory, including two qualified operational assumptions; no claim of current exhaustive facility operation.','COS residential-area-weighted origin proxy, not georeferenced dwellings.','The single qualified local extension is origin-only, with separate 10 km/h sensitivity.','No-data remains outside threshold counts but within total population denominator.','Detailed native section ages are complementary, not subsectored or imputed.','New candidate delivery for NV08 and NV12; NV02-H unaffected; no automatic editorial adoption.'])
 write('qa.json',q)
 (OUT/'README.md').write_text('# Issue #57 — frozen 476-record analytical reference with stabilized origins\n\nPrivate candidate v1.2.0. Same facility inventory, destination snaps, road weights, scenarios and denominators as v1.1.0; only admitted R8 origins and the single origin-only local extension change. Prior v1.1.0 and CTT facility sensitivity preserved. NV08/NV12 intake; NV02-H unaffected.\n',encoding='utf-8')
 files=[p for p in OUT.rglob('*') if p.is_file()]
 fm=[dict(path=str(p.relative_to(OUT)),bytes=p.stat().st_size,sha256=sha(p)) for p in sorted(files)]
 def bundle(name,paths):
  p=P/name
  with zipfile.ZipFile(p,'w',zipfile.ZIP_DEFLATED,compresslevel=2) as zz:
   for f in sorted(paths):zz.write(f,f.relative_to(OUT))
  with zipfile.ZipFile(p) as zz:assert zz.testzip() is None
  return p
 b1=bundle('MN-SIG-CIDADAO-TDR339-R9-cells.zip',[x for x in files if 'cells' in x.relative_to(OUT).parts])
 b2=bundle('MN-SIG-CIDADAO-TDR339-R9-territorial-section.zip',[x for x in files if 'cells' not in x.relative_to(OUT).parts])
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','Issue #57 — TdR339 476-facility stabilized-origin candidate','--notes','Private comparison candidate only; frozen adopted reference and CTT sensitivity unchanged.')
 gh('release','upload',TAG,str(b1),str(b2),'--repo',REPO)
 vdir=P/'verify';vdir.mkdir()
 # Independent validation from re-downloaded release bytes, using R8 independent threshold implementation.
 assets=[];found={};zs=[]
 manifest={a['path']:a for a in fm}
 for bundle_path in (b1,b2):
  gh('release','download',TAG,'--repo',REPO,'--pattern',bundle_path.name,'--dir',str(vdir))
  f=vdir/bundle_path.name;assert sha(f)==sha(bundle_path) and f.stat().st_size==bundle_path.stat().st_size
  assets.append(dict(name=f.name,bytes=f.stat().st_size,sha256=sha(f),readback='PASS'))
  zz=zipfile.ZipFile(f);zs.append(zz)
  for name in zz.namelist():
   assert name in manifest and name not in found
   data=zz.read(name);a=manifest[name];assert len(data)==a['bytes'] and hashlib.sha256(data).hexdigest()==a['sha256']
   found[name]=zz
 assert set(found)==set(manifest)
 tz=found['qa.json'];assert json.loads(tz.read('qa.json'))==q
 d2=independent.read(tz,'stabilized_origins_all_bgri.csv.gz',dtype=DT).sort_values('bgri2021').reset_index(drop=True)
 sec2=independent.read(tz,'section_observed_population_and_representatives.csv.gz',dtype=DT).sort_values('section_id').reset_index(drop=True)
 assert np.array_equal(d2.bgri2021,d.bgri2021) and np.array_equal(d2.population_2021,d.population_2021)
 ri=d2.set_index('bgri2021').index.get_indexer(sec2.representative_bgri2021);assert (ri>=0).all() and np.array_equal(d2.bgri2021.iloc[ri].str[:9],sec2.section_id)
 geo=independent.geos(d2);sgeo=independent.geos(sec2)
 cp=independent.read(tz,'subsection/prior_vs_stabilized_thresholds.csv.gz',dtype={'geography_code':str}).set_index(['service','scenario']+independent.KEY).sort_index()
 checks=[]
 for svc in PRIMARY:
  cc=independent.read(tz,f'subsection/{svc}/territorial_cumulative.csv.gz',dtype={'geography_code':str})
  ss=independent.read(tz,f'section/{svc}/territorial_cumulative.csv.gz',dtype={'geography_code':str})
  for sc in SCENS:
   names=[f for f in found if f.startswith(f'cells/{svc}_{sc}_')];assert len(names)==8
   rr=pd.concat([independent.read(found[f],f,dtype=DT) for f in names],ignore_index=True).sort_values('bgri2021').reset_index(drop=True)
   t=rr.seconds.to_numpy(float);ot=rr.prior_seconds.to_numpy(float)
   assert np.array_equal(rr.bgri2021,d2.bgri2021) and np.allclose(t,ts[sc,svc],rtol=0,atol=1e-7,equal_nan=True) and np.allclose(ot,ots[sc,svc],rtol=0,atol=1e-7,equal_nan=True)
   assert np.array_equal(rr.time_class,BANDS[band(t)])
   a=independent.agree(cc[cc.scenario==sc],independent.calc(d2,t,AGES,geo))
   b=independent.agree(ss[ss.scenario==sc],independent.calc(sec2,t[ri],{k:k for k in SECAGES},sgeo))
   prior=independent.calc(d2,ot,AGES,geo).set_index(independent.KEY).sort_index()
   pc=cp.loc[(svc,sc)].sort_index();assert pc.index.equals(a.index)
   x=np.column_stack([a.population,a.population_routed,a.population_le,prior.population_routed,prior.population_le,a.population_le-prior.population_le])
   assert np.array_equal(pc[['population','updated_routed','updated_population_le','prior_routed','prior_population_le','delta_population_le']].to_numpy(),x)
   checks.append(dict(service=svc,scenario=sc,subsection_threshold_rows=len(a),section_threshold_rows=len(b),prior_reconciliation='PASS'))
  log('Independent release readback PASS '+svc)
 for zz in zs:zz.close()
 readback=dict(state='INDEPENDENT_READBACK_PASS',run_id=RUN,verified_members=len(found),checks=checks,subsection_rows=sum(x['subsection_threshold_rows'] for x in checks),section_rows=sum(x['section_threshold_rows'] for x in checks),all_frozen_reference_paths_unchanged=True,canonical_promotion=False)
 m=dict(schema_version='1.0.0',product_id='MN-SIG-CIDADAO-TDR339-REFERENCE',version='1.2.0-candidate',release_status='PRIVATE_COMPARISON_CANDIDATE_INDEPENDENT_QA_PASS',authority=ref['authority'],evidence_class=ref['evidence_class'],site_access='private',public_delivery_authorized=False,title='TdR 3.9 476-record analytical reference — stabilized R8 origins',source_set_ids=ref['source_set_ids'],previous_version=dict(version=ref['version'],manifest_path=REFPATH,commit=REFPIN,release_tag=ref['release_tag']),analysis_reference=ref['analysis_reference'],reference_inventory_manifest=ref['reference_inventory_manifest'],stabilized_origin_product=dict(product_id=r8['product_id'],version=r8['version'],manifest_path=R8PATH,commit=R8PIN),release_tag=TAG,release_url='https://github.com/'+REPO+'/releases/tag/'+TAG,release_assets=assets,file_manifest=fm,qa=q,readback=readback,canonical_observation_delta=0,canonical_source_set_delta=0,editorial_admission_unchanged=True,consumer_contract={'cells':'cells/{service}_{scenario}_{nuts3_2024}.csv.gz; bgri2021 string, seconds, prior_seconds, status, origin_point_method, population_2021','territorial':'subsection/{service}/territorial_cumulative.csv.gz and territorial_summary_primary.csv.gz; weighted percentiles; 5/10/15/30/45/60 and NO_DATA','section':'Native detailed ages complementary, identical census counts.','comparison':'territorial_delta_15_30_total.csv and subsection/prior_vs_stabilized_thresholds.csv.gz.','visuals':'NV08 and NV12; NV02-H unaffected.'})
 commit=register({'manifest.json':js(m),'qa.json':js(q),'R9_independent_readback.json':js(readback),'README.md':(OUT/'README.md').read_bytes()})
 log('Issue #57 R9 completed, candidate only: '+m['release_url'])
 log('Candidate manifest https://github.com/'+REPO+'/blob/'+commit+'/'+ROOT+'manifest.json')
if __name__=='__main__':main()

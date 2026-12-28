#!/usr/bin/env python3
"""Point 6 / R7: full Norte recalculation of stabilized subsection origins, and native section ages.
Private candidate products only; preservation of previous releases and frozen editorial references.
"""
import os, io, json, zipfile, pathlib, hashlib, collections, gc, re, math
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from pyproj import Transformer
import mn_sig_stabilization_r5 as r5
import mn_sig_stabilization_r4 as r4
import mn_sig_local_links_r3 as r3
import mn_sig_origin_road_audit as r2
from mn_f68_cos2025_refresh import call,gh,sha,js,REPO,BRANCH,RUN,CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-point6-r7';P.mkdir(exist_ok=True)
OUT=P/'products';OUT.mkdir(exist_ok=True)
TARGET='mn-sig-origin-road-production-r7-20261228'
ROOT='statistics/derived/service-accessibility/20261228/origin-stabilized-r7-v0.1.0/'
TAG='mn-sig-origin-stabilized-r7-'+RUN
PIN='ebb12533deba7b89f06d6399373f60a4d1207c2f'
R4SHA='3724aa8d00d1ddfddf4815f2b71f1edd40423d3026214323fe78dd903c0d2183'
R5SHA='733077fe80b85c0ed2eb889e63f364c28fe84acb5dc0bd6b25920fb42448f69e'
R6SHA='1173db18466c6f8d231b44eb35329859be742a8361aebe697ff61566e98215fe'
WEIGHT_SHA='1f3ee19b19f6350eacff2d6901fab21f197ea49b0a3fc647d6e9a4898cf9e079'
MIR='04060900134';SCENS='ABC'
SERVICES={'CORE':['CSP','SCHOOLS','EMERGENCY','EMERGENCY_ALL_FLAGGED_SENSITIVITY'],'EDU':r5.SVC['EDU'],'CIT':r5.SVC['CIT']}
PRIMARY=[s for k,v in SERVICES.items() for s in v if not s.endswith('SENSITIVITY')]
SENS='EMERGENCY_ALL_FLAGGED_SENSITIVITY'
BANDS=np.array(['LE5','GT5_LE10','GT10_LE15','GT15_LE30','GT30_LE45','GT45_LE60','GT60','NO_DATA'])
TH=np.array([5,10,15,30,45,60])
AGES={'TOTAL':'population_2021','AGE_0_14':'population_0_14','AGE_15_64':'population_15_64','AGE_65PLUS':'population_65plus'}
NATIVE={f'AGE_{i}_{i+4}':f'N_INDIVIDUOS_{i}A{i+4}' for i in range(0,75,5)}|{'AGE_75PLUS':'N_INDIVIDUOS_75_OU_MAIS'}
SECAGES={'TOTAL':'N_INDIVIDUOS','AGE_0_14':'N_INDIVIDUOS_0A14','AGE_15_24':'N_INDIVIDUOS_15A24','AGE_25_64':'N_INDIVIDUOS_25A64','AGE_65PLUS':'N_INDIVIDUOS_65_OU_MAIS','AGE_15_64':'DERIVED_SUM_15_64'}|NATIVE
IDCOLS=['bgri2021','municipality_code','native_nuts3_2021','nuts3_2024']
BASECOLS=IDCOLS+['municipality_name','nuts3_name']+list(AGES.values())
def log(s):print(s,flush=True)
def save(d,p):
 f=OUT/p;f.parent.mkdir(exist_ok=True,parents=True)
 d.to_csv(f,index=False,compression={'method':'gzip','mtime':0} if str(f).endswith('.gz') else None,na_rep='',float_format='%.8f')
 return f
def write(p,x):
 f=OUT/p;f.parent.mkdir(exist_ok=True,parents=True);f.write_bytes(js(x));return f
def band(t):
 a=np.full(len(t),7,np.int8);v=np.isfinite(t);a[v]=np.searchsorted(TH*60,t[v],side='left');return a
def stats(v,w):
 n=int(w.sum())
 if not n:return dict(mean_minutes=None,p10_minutes=None,p50_minutes=None,p90_minutes=None,mean_worst_10pct_minutes=None,max_minutes=None)
 q=w>0;v=v[q];w=w[q];o=np.argsort(v,kind='stable');v=v[o];w=w[o];cw=np.cumsum(w);top=np.minimum(w,np.maximum(0,cw-.9*n))
 assert abs(top.sum()-.1*n)<1e-6
 return dict(mean_minutes=float(np.average(v,weights=w)/60),p10_minutes=float(v[np.searchsorted(cw,.1*n)]/60),p50_minutes=float(v[np.searchsorted(cw,.5*n)]/60),p90_minutes=float(v[np.searchsorted(cw,.9*n)]/60),mean_worst_10pct_minutes=float(np.dot(v,top)/top.sum()/60),max_minutes=float(v[-1]/60))
def groups(d):
 ret=[('NUTS2','PT11','Norte',np.arange(len(d)))]
 for lev,key,nm in [('NUTS3','nuts3_2024','nuts3_name'),('MUNICIPIO','municipality_code','municipality_name')]:
  for code,ix in d.groupby(key,sort=True).indices.items():ret.append((lev,code,d[nm].iloc[ix[0]],ix))
 assert len(ret)==95;return ret
def frames(z,m,pat,cols=None):
 paths=[x['path'] for x in m['file_manifest'] if re.fullmatch(pat,x['path'])]
 assert len(paths)==8,(pat,len(paths))
 return pd.concat([pd.read_csv(io.BytesIO(r5.member(z,m,p)),compression='gzip',dtype={x:str for x in IDCOLS},usecols=cols) for p in paths],ignore_index=True).sort_values('bgri2021').reset_index(drop=True)
def load_assets():
 assert call('GET','')['private'] is True
 fp=r5.asset(r5.R4TAG,'R4_full_case_QA.json',R4SHA)
 g5=r5.asset('mn-sig-stabilization-r5-52299390704','R5_stabilization_gate.json',R5SHA)
 g6=r5.asset('mn-sig-stabilization-r6-52308084945','R6_targeted_gate.json',R6SHA)
 full,gate,gate6=[json.loads(p.read_bytes()) for p in [fp,g5,g6]]
 assert gate6['R4_full_sha256']==R4SHA and gate6['R5_gate_sha256']==R5SHA and gate6['R5_control_gate_passed'] and gate6['miranda']['qualified_all_33']
 assert gate6['residual_units']==27 and gate6['residual_residents']==72 and gate6['admitted_candidate_units']==8
 assert gate['manifest_pin']==PIN and gate['no_control_regression'] and len(gate['control_QA'])==33
 log('R4/R5/R6 verified; loading frozen input products')
 q,digest=r3.release_asset(r3.R2TAG,'MN-SIG-ORIGIN-ROAD-AUDIT.zip');assert digest==full['R2_asset_digest']
 with zipfile.ZipFile(q) as z:
  orig=pd.read_csv(io.BytesIO(z.read('COS_origins_all_bgri.csv.gz')),compression='gzip',dtype={'bgri2021':str,'municipality_code':str}).sort_values('bgri2021').reset_index(drop=True)
 assert len(orig)==69338 and orig.bgri2021.is_unique
 # Frozen exact three production versions and facility seeds; no network or facility inventory changes.
 current=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
 pins={'CORE':(r5.CORE,'mn-sig-bgri-n1-v2-50472227064'),'EDU':(r5.EDU,'mn-sig-edu23-v1-50542381955'),'CIT':(r5.CIT,'mn-sig-cidadao-v111-51888132234')}
 manifests={k:r5.manifest(path,tag,PIN) for k,(path,tag) in pins.items()}
 for k,(path,tag) in pins.items():assert r5.manifest(path,tag,current)['release_assets']==manifests[k]['release_assets']
 names={'CORE':'MN-SIG-BGRI-N1-v2-cells.zip','EDU':'MN-SIG-EDU23-cells.zip','CIT':'MN-SIG-CIDADAO-cells.zip'}
 zf={k:r5.zipped(manifests[k],v) for k,v in names.items()}
 zf['SENS']=r5.zipped(manifests['CORE'],'MN-SIG-BGRI-N1-v2-sensitivity.zip')
 old=r2.raw(r2.BASE_PATH+'facility_snap_QA.csv.gz',r2.BASE);assert hashlib.sha256(old).hexdigest()=='17da1176ad95373dbc40e33523a27b96ce9043c5bcd673fe92daa0e90c2c9f5b'
 snap={'CORE':pd.read_csv(io.BytesIO(old),compression='gzip',dtype={'id':str})}
 for k,n in [('EDU','MN-SIG-EDU23-territorial.zip'),('CIT','MN-SIG-CIDADAO-territorial.zip')]:
  with r5.zipped(manifests[k],n) as zz:
   snap[k]=pd.read_csv(io.BytesIO(r5.member(zz,manifests[k],'facility_snap_QA.csv.gz')),compression='gzip',dtype={'id':str})
 # Full census, join exact original populations and coordinates from the prior native-verified core.
 d=frames(zf['CORE'],manifests['CORE'],r'cells/BGRI2021_PT[0-9A-Z]+_scenario_A\.csv\.gz',BASECOLS+['easting_3763_m','northing_3763_m'])
 assert np.array_equal(d.bgri2021,orig.bgri2021) and np.array_equal(d.municipality_code,orig.municipality_code)
 assert np.array_equal(d.population_2021,orig.population_2021) and d.population_2021.sum()==3586586
 assert (d.population_0_14+d.population_15_64+d.population_65plus==d.population_2021).all()
 assert np.allclose(d[['easting_3763_m','northing_3763_m']],orig[['origin_x','origin_y']],rtol=0,atol=1e-6)
 for k,col in AGES.items():assert int(d[col].sum())==manifests['CORE']['qa']['native_population_qa']['census_population_totals'][k]
 log('Frozen facility, census and origin inputs verified')
 return orig,d,full,gate,gate6,manifests,zf,snap,current
def select(orig,d,full,gate6):
 old=orig[['origin_x','origin_y']].to_numpy(float);new=orig[['COS_x','COS_y']].to_numpy(float).copy()
 methods=np.where(orig.COS_residential_area_m2.to_numpy()>0,'COS_RESIDENTIAL_AREA_WEIGHTED','ORIGINAL_NO_COS_RESIDENTIAL_LAND').astype(object)
 # Preserve original coordinates whenever weighted origin would regress from the qualified 1km vertex rule.
 fallback=(orig.COS_vertex_m.to_numpy()>1000)&(orig.baseline_vertex_m.to_numpy()<=1000)
 new[fallback]=old[fallback];methods[fallback]='ORIGINAL_FALLBACK_NO_REGRESSION'
 ix={v:i for i,v in enumerate(d.bgri2021)}
 for x in full['selected_cases']:
  k=x['bgri2021'];c=x['proposed']
  if not c:continue
  i=ix[k];new[i]=np.array(full['origin_evidence'][k][c['origin']]['xy'])
  methods[i]={'COS_WEIGHTED':'COS_RESIDENTIAL_LOCAL_EXTENSION','OSM_EXPLICIT_RESIDENTIAL':'OSM_EXPLICIT_RESIDENTIAL_FOOTPRINT','ORIGINAL_CENTROID_OR_INTERIOR':'ORIGINAL_FALLBACK_NO_REGRESSION'}[c['origin']]
 residual={x['bgri2021'] for x in gate6['residuals']};mask=d.bgri2021.isin(residual).to_numpy();assert mask.sum()==27 and d.population_2021[mask].sum()==72
 # Residuals stay excluded, not automatically replaced by diagnostic surfaces/roads.
 methods[mask]='RESIDUAL_UNQUALIFIED_ORIGIN_NETWORK'
 j=ix[MIR];assert methods[j]=='COS_RESIDENTIAL_LOCAL_EXTENSION'
 d['easting_3763_m']=new[:,0];d['northing_3763_m']=new[:,1];d['origin_point_method']=methods
 d['prior_easting_3763_m']=old[:,0];d['prior_northing_3763_m']=old[:,1];d['COS_residential_area_m2']=orig.COS_residential_area_m2
 d['origin_displacement_m']=np.linalg.norm(new-old,axis=1)
 d['residual_unqualified']=mask
 log('Stabilized origin selection and residual population verified')
 return old,new,mask,j
def prior(zf,m,k,svc,sc,d):
 col=svc.lower()+'_seconds' if k=='CORE' else 'seconds'
 if svc==SENS:pat='sensitivity/BGRI2021_PT[0-9A-Z]+_scenario_'+sc+r'_emergency_all_flagged\.csv\.gz';z=zf['SENS']
 elif k=='CORE':pat='cells/BGRI2021_PT[0-9A-Z]+_scenario_'+sc+r'\.csv\.gz';z=zf[k]
 else:pat='cells/'+svc+'_'+sc+r'_PT[0-9A-Z]+\.csv\.gz';z=zf[k]
 f=frames(z,m[k],pat,['bgri2021',col]);assert np.array_equal(f.bgri2021,d.bgri2021)
 return f[col].to_numpy(float)
def route(d,old,new,mask,j,full,gate6,manifests,zf,snap):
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
    if svc in PRIMARY:
     q=gate6['miranda']['routes'][svc+'|'+sc]
     assert abs(a-q['minutes'])<1e-7 and abs(b-q['sensitivity_minutes'])<1e-7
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
 assert len(allts)==36;return allts,oldts,metrics,mir
def section_data(d):
 # Native section ages are independently verified against original disjoint census age bands.
 path='statistics/source-sets/F67/representations/2021-sections-norte/acquisition-receipt.json'
 src=json.loads(r2.raw(path,'18edef713400f64975a33c447848eb470b03e315'))
 a=next(x for x in src['release_assets'] if x['name'].endswith('.csv.gz'))
 p=r5.asset(src['release_tag'],a['name'],a['sha256']);assert p.stat().st_size==a['bytes']
 native=pd.read_csv(p,dtype={'section_id':str,'DTMN21':str}).sort_values('section_id').reset_index(drop=True)
 native['DERIVED_SUM_15_64']=native.N_INDIVIDUOS_15A24+native.N_INDIVIDUOS_25A64
 assert len(native)==3493 and native.section_id.is_unique and native.N_INDIVIDUOS.sum()==3586586
 assert (native[list(NATIVE.values())].sum(axis=1)==native.N_INDIVIDUOS).all()
 d['section_id']=d.bgri2021.str[:9];s=[];mp=np.full(len(d),-1,dtype=int);pool=d[['easting_3763_m','northing_3763_m']].to_numpy(float);pop=d.population_2021.to_numpy()
 for sid,ix in d.groupby('section_id',sort=True).indices.items():
  g=d.iloc[ix];w=pop[ix];inh=ix[w>0];eligible=inh if len(inh) else ix
  centroid=np.average(pool[ix],axis=0,weights=w) if w.sum() else pool[ix].mean(axis=0)
  r=int(eligible[np.argmin(np.sum((pool[eligible]-centroid)**2,axis=1))]);dist=np.linalg.norm(pool[ix]-pool[r],axis=1)
  row=dict(section_id=sid,representative_bgri2021=d.bgri2021.iloc[r],representative_index=r,municipality_code=g.municipality_code.iloc[0],municipality_name=g.municipality_name.iloc[0],nuts3_2024=g.nuts3_2024.iloc[0],nuts3_name=g.nuts3_name.iloc[0],subsections=len(ix),inhabited_subsections=len(inh),representative_easting=float(pool[r,0]),representative_northing=float(pool[r,1]),mean_population_distance_m=float(np.average(dist,weights=w)) if w.sum() else None,max_inhabited_distance_m=float(np.max(dist[w>0])) if w.sum() else None)
  row.update({name:int(g[col].sum()) for name,col in AGES.items()});s.append(row);mp[ix]=len(s)-1
 sec=pd.DataFrame(s);assert np.array_equal(sec.section_id,native.section_id) and np.array_equal(sec.municipality_code,native.DTMN21)
 for age,col in SECAGES.items():
  v=native[col].to_numpy(np.int64)
  if age in AGES:assert np.array_equal(sec[age],v)
  sec[age]=v
 assert (mp>=0).all() and (sec.TOTAL==sec[list(NATIVE)].sum(axis=1)).all()
 sec.drop(columns='representative_index').to_csv(OUT/'section_observed_population_and_representatives.csv.gz',index=False,compression={'method':'gzip','mtime':0},float_format='%.8f')
 return sec,mp,src
def section_benchmark(d,sec,mp,ts):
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
 assert len(diagnostics)==3493*33;return st,detail
def aggregate(d,ts,ages,kind,oldts=None,detail=None):
 # One file per service then a regional overview. No interpolation or sensitivity leakage.
 g=groups(d);ww={a:d[col].to_numpy(np.int64) for a,col in ages.items()};overview=[];comp=[];rollup={}
 for svc in sorted(set(k[1] for k in ts)):
  sr=[];cl=[];cum=[];tail=[];trans=[]
  for sc in SCENS:
   t=ts[sc,svc];a=ts['A',svc];bc=band(t);valid=np.isfinite(t);assert np.array_equal(valid,np.isfinite(a))
   if detail is not None:mix,inc=detail[sc,svc]
   for lev,key,name,ix in g:
    v=valid[ix];tt=t[ix];aa=a[ix];bb=bc[ix]
    for age,wfull in ww.items():
     w=wfull[ix];n=int(w.sum());r=int(w[v].sum());no=n-r
     h=dict(service=svc,scenario=sc,level=lev,geography_code=key,geography_name=name,age_group=age,population=n,population_routed=r,population_no_data=no,coverage_pct=100*r/n if n else None,units=len(ix),units_routed=int(v.sum()),scope='PRIMARY_VALIDATED_ORIGIN' if svc!=SENS else 'FLAGGED_EMERGENCY_FACILITIES_SENSITIVITY',population_reference='INE Censos 2021',resolution=kind)
     if kind=='SECTION':h.update(sections=len(ix),sections_routed=int(v.sum()),spatial_use='REGIONAL_COMPLEMENT' if lev=='NUTS2' else 'CHECK_TERRITORIAL_SUITABILITY' if lev=='NUTS3' else 'CONDITIONAL_LOCAL_USE')
     else:h.update(subsections=len(ix),subsections_routed=int(v.sum()))
     row=h|stats(tt[v],w[v]);cc=np.bincount(bb,weights=w,minlength=8).astype(np.int64);assert cc.sum()==n and cc[-1]==no
     for i,(label,c) in enumerate(zip(BANDS,cc)):
      row['pop_'+label]=int(c);row['pct_'+label]=100*int(c)/n if n else None
      cl.append(h|dict(time_class=label,class_order=i+1,class_population=int(c),share_pct=100*int(c)/n if n else None))
     sr.append(row)
     for i,th in enumerate(TH):
      le=v&(tt<=th*60);gt=v&(tt>th*60);x=int(w[le].sum());y=int(w[gt].sum());assert x+y+no==n
      r0=h|dict(threshold_minutes=int(th),population_le=x,population_gt=y,pct_le=100*x/n if n else None,pct_gt=100*y/n if n else None)
      if detail is not None:
       m=mix[ix,i];ic=inc[ix];r0.update(population_in_straddling_sections=int(w[m].sum()),population_in_incomplete_subsection_routing_sections=int(w[ic].sum()),population_in_spatially_ambiguous_sections=int(w[m|ic].sum()),pct_in_spatially_ambiguous_sections=100*int(w[m|ic].sum())/n if n else None)
      cum.append(r0)
      if th in (30,60):
       base=int(w[v&(aa>th*60)].sum());new=int(w[gt&(aa<=th*60)].sum());assert base+new==y
       tail.append(r0|dict(population_gt_baseline_A=base,population_newly_gt_vs_A=new,pct_gt_routed_group=100*y/r if r else None,population_weighted_excess_person_minutes=float(np.dot(w[gt],(tt[gt]-th*60)/60)))|{'tail_'+k:z for k,z in stats(tt[gt],w[gt]).items()})
      if oldts is not None:
       ot=oldts[sc,svc][ix];ov=np.isfinite(ot);ole=int(w[ov&(ot<=th*60)].sum());orp=int(w[ov].sum());comp.append(dict(service=svc,scenario=sc,level=lev,geography_code=key,geography_name=name,age_group=age,threshold_minutes=int(th),population=n,prior_routed=orp,updated_routed=r,prior_population_le=ole,updated_population_le=x,delta_population_le=x-ole,delta_pct_points=100*(x-ole)/n if n else None))
   log(kind+' aggregates '+sc+' / '+svc)
  for f,l in [('A','B'),('A','C'),('B','C')]:
   lo=ts[f,svc];hi=ts[l,svc];v=np.isfinite(lo);assert np.array_equal(v,np.isfinite(hi))
   for th in (30,60):
    entered=v&(lo<=th*60)&(hi>th*60);persist=v&(lo>th*60)&(hi>th*60);assert not (v&(lo>th*60)&(hi<=th*60)).any()
    for lev,key,name,ix in g:
     for age,wfull in ww.items():
      w=wfull[ix];trans.append(dict(service=svc,scenario_from=f,scenario_to=l,threshold_minutes=th,level=lev,geography_code=key,geography_name=name,age_group=age,population=int(w.sum()),population_newly_gt=int(w[entered[ix]].sum()),population_persistently_gt=int(w[persist[ix]].sum()),population_exiting_gt=0,population_no_data=int(w[~v[ix]].sum())))
  summ=pd.DataFrame(sr);cc=pd.DataFrame(cum);classes=pd.DataFrame(cl);ta=pd.DataFrame(tail);tr=pd.DataFrame(trans);count=['population','population_routed','population_no_data']+['pop_'+x for x in BANDS]
  expected=3*95*len(ww);assert len(summ)==expected and len(cc)==expected*6 and len(classes)==expected*8 and len(ta)==expected*2
  for cols,df,idx in [(count,summ,['scenario','age_group']),(count[:3]+['population_le','population_gt'],cc,['scenario','age_group','threshold_minutes'])]:
   geo=df.groupby(idx+['level'])[cols].sum().unstack('level')
   for col in cols:assert (geo[col].NUTS2==geo[col].NUTS3).all() and (geo[col].NUTS2==geo[col].MUNICIPIO).all(),col
   p=df.pivot(index=[k for k in idx if k!='age_group']+['level','geography_code'],columns='age_group',values=cols)
   for col in cols:
    v=p[col];assert (v.TOTAL==v.AGE_0_14+v.AGE_15_64+v.AGE_65PLUS).all()
    if kind=='SECTION':assert (v.TOTAL==v[list(NATIVE)].sum(axis=1)).all()
  prefix=f'{kind.lower()}/{svc}/'
  for df,fname in [(summ,'territorial_summary_primary.csv.gz'),(classes,'territorial_classes.csv.gz'),(cc,'territorial_cumulative.csv.gz'),(ta,'territorial_tail_30_60_primary.csv.gz'),(tr,'territorial_tail_transitions.csv.gz')]:
   save(df,prefix+fname)
  overview.append(cc[(cc.level=='NUTS2')&cc.threshold_minutes.isin([15,30])].copy())
  rollup[svc]=dict(summary_rows=len(summ),classes_rows=len(classes),threshold_rows=len(cc),tail_rows=len(ta),transition_rows=len(tr))
 save(pd.concat(overview,ignore_index=True),kind.lower()+'/norte_15_30_minutes.csv')
 if comp:save(pd.DataFrame(comp),kind.lower()+'/prior_vs_stabilized_thresholds.csv.gz')
 return rollup
def main():
 orig,d,full,gate,gate6,m,zf,snap,current=load_assets()
 old,new,mask,j=select(orig,d,full,gate6)
 ts,prior_t,metrics,mir=route(d,old,new,mask,j,full,gate6,m,zf,snap)
 for z in zf.values():z.close()
 save(d,'stabilized_origins_all_bgri.csv.gz');save(pd.DataFrame(metrics),'routing_metrics.csv');save(pd.DataFrame(mir),'miranda_local_speed_sensitivity.csv')
 # Serialize/readback every primary cell file before any product registration.
 for (sc,svc),t in ts.items():
  pieces=[pd.read_csv(p,dtype={'bgri2021':str},usecols=['bgri2021','population_2021','seconds','time_class']) for p in sorted((OUT/'cells').glob(svc+'_'+sc+'_*.csv.gz'))]
  r=pd.concat(pieces).sort_values('bgri2021').reset_index(drop=True);assert np.array_equal(r.bgri2021,d.bgri2021) and np.array_equal(r.population_2021,d.population_2021)
  assert np.allclose(r.seconds,t,atol=1e-7,rtol=0,equal_nan=True) and np.array_equal(r.time_class,BANDS[band(t)])
 log('All complete serialized route files verified')
 broad=aggregate(d,ts,AGES,'SUBSECTION',prior_t)
 sec,mp,src=section_data(d);st,detail=section_benchmark(d,sec,mp,ts)
 section=aggregate(sec,st,{k:k for k in SECAGES},'SECTION',detail=detail)
 # Explicitly compare section estimate against full subsection source for all common native groups.
 common=[];agreement=[]
 for (sc,svc),t in ts.items():
  if svc not in PRIMARY:continue
  rt=st[sc,svc];p=rt[mp]
  for lev,code,name,ix in groups(d):
   x=t[ix];y=p[ix];v=np.isfinite(x);u=np.isfinite(y);both=v&u
   for age,col in AGES.items():
    w=d[col].to_numpy(np.int64)[ix];n=int(w.sum())
    h=dict(service=svc,scenario=sc,level=lev,geography_code=code,geography_name=name,age_group=age,population=n,subsection_routed=int(w[v].sum()),section_routed=int(w[u].sum()),coverage_disagreement_pop=int(w[v!=u].sum()))
    a,b=stats(x[v],w[v]),stats(y[u],w[u]);e=stats(abs(x[both]-y[both]),w[both])
    common.append(h|{'subsection_'+k:z for k,z in a.items()}|{'section_'+k:z for k,z in b.items()}|dict(mae_minutes=e['mean_minutes'],p90_abs_error_minutes=e['p90_minutes'],class_agreement_pop=int(w[band(x)==band(y)].sum())))
    for th in TH:
     ac=v&(x<=60*th);pr=u&(y<=60*th);n1=int(w[ac].sum());n2=int(w[pr].sum());agreement.append(h|dict(threshold_minutes=int(th),subsection_population_le=n1,section_population_le=n2,delta_pp=100*(n2-n1)/n if n else None,absolute_disagreement_pop=int(w[ac!=pr].sum())))
 save(pd.DataFrame(common),'section/common_age_spatial_suitability_metrics.csv.gz');save(pd.DataFrame(agreement),'section/common_age_spatial_suitability_thresholds.csv.gz')
 qa=dict(state='POINT6_FULL_RECALCULATION_CANDIDATE_QA_PASS',run_id=RUN,code_commit=CODE,input_private_head=current,R4_sha256=R4SHA,R5_sha256=R5SHA,R6_sha256=R6SHA,F18_weights_sha256=WEIGHT_SHA,prior_products={k:dict(product_id=v['product_id'],version=v['version'],tag=v['release_tag']) for k,v in m.items()},subsections=len(d),population=int(d.population_2021.sum()),primary_networks=PRIMARY,additional_flagged_emergency_sensitivity=SENS,scenarios=list(SCENS),full_combinations=len(ts),all_prior_routes_reproduced=True,inhabited_regression_population=0,remaining_no_data_inhabited_subsections=27,remaining_no_data_population=72,origin_method_counts=d.origin_point_method.value_counts().to_dict(),miranda=mir,routing_metrics=metrics,subsection_products=broad,sections=len(sec),native_age_groups=len(SECAGES),section_population=int(sec.TOTAL.sum()),section_age_totals={k:int(sec[k].sum()) for k in SECAGES},section_products=section,section_representatives='Recomputed using same population-weighted nearest inhabited subsection rule on stabilized origins, native section ages unchanged.',demographic_interpolation=False,section_common_age_benchmark_rows=len(common),section_threshold_comparison_rows=len(agreement),canonical_product_delta=0,site_access='private',public_delivery_authorized=False,editorial_reference='Frozen TdR339 reference and CTT facility sensitivity not overwritten; separate reference-specific update after full primary gate readback.',limitations=['COS 2025 area-weighted residential land use is not geocoded dwelling counts.','R6 local extension fixed at 20 km/h origin-only; 10 km/h sensitivity preserved.','Other unqualified residential origins or roads remain NO_DATA, not >60 minutes.','Section representative accessibility is modelled, not observed age-specific travel; no interpolation.','New candidate file layout is unified by network, distinct from legacy core wide files. Prior versions preserved until readback and consumer compatibility checks.'])
 write('qa.json',qa)
 (OUT/'README.md').write_text('# MN-SIG point 6 — stabilized accessibility candidate\n\nFull 69,338 BGRI origins and 3,493 native sections; 11 primary facility configurations, A/B/C, one separately labelled flagged emergency sensitivity. Private candidate, no canonical overwrite. Facility inventories and F18 weights unchanged. Explicit local extension admitted only for Miranda do Douro. All no-data residents remain in denominators. No demographic interpolation. Full routing, class, threshold, tail, transition and section spatial-suitability checks. See qa.json.\n')
 # Store compact candidate manifest and exact private archives with verified re-download.
 def bundle(name,files):
  p=P/name
  with zipfile.ZipFile(p,'w',zipfile.ZIP_DEFLATED,compresslevel=2) as z:
   for f in sorted(files):z.write(f,f.relative_to(OUT))
  with zipfile.ZipFile(p) as z:assert z.testzip() is None
  return p
 files=[x for x in OUT.rglob('*') if x.is_file()];cells=[x for x in files if 'cells' in x.relative_to(OUT).parts];remaining=[x for x in files if x not in cells]
 # Split the full cell outputs by primary source family to keep downloads manageable.
 bundles=[]
 for k,svc in SERVICES.items():
  ff=[x for x in cells if any(x.name.startswith(s+'_') for s in svc if s!='EMERGENCY') and not (k!='CORE' and x.name.startswith('EMERGENCY'))]
  if k=='CORE':ff=[x for x in cells if x.name.startswith(('CSP_','SCHOOLS_','EMERGENCY_'))]
  bundles.append(bundle('MN-SIG-R7-'+k+'-cells.zip',ff))
 bundles.append(bundle('MN-SIG-R7-territorial-section-products.zip',remaining))
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG R7 point 6 full stabilized recalculation candidate','--notes','Private candidate. Previous registered product versions and editorial references remain intact.')
 gh('release','upload',TAG,*map(str,bundles),'--repo',REPO)
 v=P/'verify';v.mkdir();release_assets=[]
 for p in bundles:
  gh('release','download',TAG,'--repo',REPO,'--pattern',p.name,'--dir',str(v));assert sha(v/p.name)==sha(p)
  release_assets.append(dict(name=p.name,bytes=p.stat().st_size,sha256=sha(p),readback='PASS'))
 manifest=dict(product_id='MN-SIG-ORIGIN-STABILIZED',version='0.1.0',authority='PRIVATE_ANALYTICAL_LAYER',release_status='CANDIDATE_QA_PASS_PENDING_READBACK_AND_COMPATIBILITY',release_tag=TAG,release_url='https://github.com/'+REPO+'/releases/tag/'+TAG,release_assets=release_assets,file_manifest=[dict(path=str(p.relative_to(OUT)),bytes=p.stat().st_size,sha256=sha(p)) for p in sorted(files)],qa=qa,public_delivery_authorized=False,site_access='private')
 # Keep this new candidate separate from older canonical product branches and references.
 r4.TARGET=TARGET;r4.DEST=ROOT;r4.register({'manifest.json':js(manifest),'qa.json':js(qa),'README.md':(OUT/'README.md').read_bytes()})
 log('Point 6 R7 candidate registered and privately verified; no canonical changes')
if __name__=='__main__':main()

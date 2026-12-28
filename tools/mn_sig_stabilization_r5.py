#!/usr/bin/env python3
"""R5 bounded internal stabilization gate; never publish or recalculate canonical products."""
import os, io, json, zipfile, pathlib, hashlib, subprocess, collections, gc
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from pyproj import Transformer
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
import mn_sig_origin_road_audit as r2
import mn_sig_local_links_r3 as r3
import mn_sig_stabilization_r4 as r4
from mn_f68_cos2025_refresh import call,gh,sha,js,REPO,BRANCH,TOKEN,RUN,CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-stabilization-r5';P.mkdir(exist_ok=True)
r4.TARGET='mn-sig-origin-road-audit-r5-20261228'
r4.DEST='statistics/assessments/accessibility-origin-audit/20261228/R5/'
TAG='mn-sig-stabilization-r5-'+RUN
R4TAG='mn-sig-stabilization-r4-52294931837'
CORE='statistics/derived/service-accessibility/20261219/bgri2021-n1-v2.0/manifest.json'
EDU='statistics/derived/service-accessibility/20261219/edu23-v1.0.0/manifest.json'
CIT='statistics/derived/service-accessibility/20261226/cidadao-v1.1.1/manifest.json'
SVC={'CORE':['CSP','SCHOOLS','EMERGENCY'],'EDU':['ISCED2_ALL','ISCED2_PUBLIC','ISCED3_ALL','ISCED3_PUBLIC'],'CIT':['CIDADAO_ALL','CIDADAO_NORTE_ONLY','ESPACO_CIDADAO','LOJA_CIDADAO']}
def log(m):print(m,flush=True)
def asset(tag,name,digest):
 p,d=r3.release_asset(tag,name)
 assert d=='sha256:'+digest
 return p
def manifest(path,tag,ref):
 m=json.loads(r2.raw(path,ref));assert m['release_tag']==tag
 return m
def zipped(m,name):
 a=next(x for x in m['release_assets'] if x['name']==name)
 p=asset(m['release_tag'],name,a['sha256']);assert p.stat().st_size==a['bytes']
 return zipfile.ZipFile(p)
def member(z,m,path):
 a=next(x for x in m['file_manifest'] if x['path']==path)
 b=z.read(path);assert len(b)==a['bytes'] and hashlib.sha256(b).hexdigest()==a['sha256']
 return b
def frames(z,m,pattern,col,controls):
 import re
 paths=[x['path'] for x in m['file_manifest'] if re.fullmatch(pattern,x['path'])]
 assert len(paths)==8, (pattern,len(paths))
 parts=[]
 for p in paths:
  f=pd.read_csv(io.BytesIO(member(z,m,p)),compression='gzip',dtype={'bgri2021':str},usecols=['bgri2021',col])
  parts.append(f[f.bgri2021.isin(controls)])
 d=pd.concat(parts).set_index('bgri2021');assert d.index.is_unique and len(d)==len(controls)
 return d.loc[controls,col].to_numpy(float)
def audit_cases(full,d):
 # Native census counts can corroborate an inhabited subsection, not geolocate its dwellings.
 archive=r2.download(r2.PUBLIC,'mn-f67-bgri21-cont-original-INE-verified-20261031','BGRI21_CONT.zip',246754080,r2.F67_SHA)
 p=r2.unpack_member(archive,'.gpkg')
 ids=d.bgri2021.tolist();where="BGRI2021 IN ("+",".join("'"+i+"'" for i in ids)+")"
 out=P/'target.gpkg'
 subprocess.run(['ogr2ogr','-f','GPKG',str(out),str(p),'BGRI21_CONT','-where',where,'-nlt','CONVERT_TO_LINEAR'],check=True)
 g=gpd.read_file(out).set_index('BGRI2021').loc[ids]
 assert len(g)==35 and g.crs.to_epsg()==3763 and np.array_equal(g.N_INDIVIDUOS.to_numpy(),d.population_2021.to_numpy())
 fields=[k for k in g.columns if any(w in k.upper() for w in ('EDIFIC','ALOJ','DWELL','BUILDING')) and pd.api.types.is_numeric_dtype(g[k])]
 assert shapely.is_valid(g.geometry.to_numpy()).all()
 ledger=[]
 for x in full['selected_cases']:
  k=x['bgri2021'];c=full['origin_evidence'][k];row=g.loc[k];rd=d.loc[d.bgri2021.eq(k)].iloc[0]
  for a in c.values():assert shapely.distance(row.geometry,shapely.Point(*a['xy']))<0.02
  native={f:None if pd.isna(row[f]) else float(row[f]) for f in fields}
  tests=[t for t in x['tests'] if t['status']=='CANDIDATE_CONNECTED_WITHIN_1KM']
  def has(origin,tier):return any(t['origin']==origin and t['tier']==tier for t in tests)
  proposed=x['proposed']
  if proposed:
   state='INCUMBENT_RETAINED' if x['regression'] else ('DOCUMENTED_LOCAL_ACCESS_PENDING_CORROBORATION' if proposed['tier']=='A_DOCUMENTED_LOCAL' else 'EXPLICIT_RESIDENTIAL_ORIGIN_CANDIDATE')
  elif has('OSM_GENERIC_UNCLASSIFIED','BASELINE_ONLY'):state='GENERIC_FOOTPRINT_ORIGIN_UNVERIFIED'
  elif has('COSC_ARTIFICIALISED_ONLY','BASELINE_ONLY'):state='ARTIFICIALISED_SURFACE_NOT_DWELLING'
  elif any(t['tier']=='B_CONDITIONAL_REVIEW' and t['origin'] in ('COS_WEIGHTED','ORIGINAL_CENTROID_OR_INTERIOR','OSM_EXPLICIT_RESIDENTIAL') for t in tests):state='CONDITIONAL_ROAD_ACCESS_UNVERIFIED'
  else:state='NO_QUALIFIED_ORIGIN_NETWORK_CONNECTION'
  ledger.append(dict(bgri2021=k,municipality=x['municipality'],population=x['population'],disposition=state,native_census_building_dwelling_counts=native,COS_residential_area_m2=float(rd.COS_residential_area_m2),footprint_class_counts={a:len(v.get('evidence',[])) for a,v in c.items() if a.startswith('OSM_')},best_tested_off_network_m=min(t['off_network_m'] for t in x['tests'] if t.get('off_network_m') is not None),proposed_origin=proposed['origin'] if proposed else None,proposed_tier=proposed['tier'] if proposed else None))
 assert sum(x['population'] for x in ledger)==118
 groups={s:{'units':sum(x['disposition']==s for x in ledger),'residents':sum(x['population'] for x in ledger if x['disposition']==s)} for s in sorted({x['disposition'] for x in ledger})}
 return ledger,groups,fields
def distances(G,ti,tc):
 rev=G.T.tocsr();n=G.shape[0]
 aug=csr_matrix((np.concatenate([rev.data.astype(float),tc]),np.concatenate([rev.indices,ti]),np.append(rev.indptr,rev.nnz+len(ti)).astype(np.int32)),shape=(n+1,n+1))
 return dijkstra(aug,directed=True,indices=n)[:n]
def snaps(points,tree,coords,dist):
 reach=np.isfinite(dist)
 dd,ix=tree.query(points,workers=2);fb=~reach[ix]
 if fb.any():
  n=np.flatnonzero(reach);r=cKDTree(coords[n]);a,b=r.query(points[fb],workers=2);dd[fb]=a;ix[fb]=n[b]
 return dd,ix,dist[ix]+dd*.18
def route_local(c,G,ids,order,ss,dist,speed):
 t=c['off_network_m']*.18+dist[c['anchor_baseline_index']]
 if not np.isfinite(t):return None
 for e in c['path']:
  if e['grade']=='BASELINE':
   u=int(order[np.searchsorted(ss,e['from_osm_node'])]);v=int(order[np.searchsorted(ss,e['to_osm_node'])])
   assert int(ids[u])==e['from_osm_node'] and int(ids[v])==e['to_osm_node']
   edge=float(G[u,v]);assert edge>0
   t+=edge*e['traversed_m']/e['length_m']
  else:t+=e['traversed_m']*3.6/speed
 return float(t/60)
def main():
 assert TOKEN and call('GET','')['private'] is True
 fp=asset(R4TAG,'R4_full_case_QA.json','3724aa8d00d1ddfddf4815f2b71f1edd40423d3026214323fe78dd903c0d2183')
 full=json.loads(fp.read_bytes());assert full['state']=='R4_METHOD_CANDIDATE_REQUIRES_FINAL_VALIDATION'
 q,digest=r3.release_asset(r3.R2TAG,'MN-SIG-ORIGIN-ROAD-AUDIT.zip');assert digest==full['R2_asset_digest']
 with zipfile.ZipFile(q) as z:
  allorig=pd.read_csv(io.BytesIO(z.read('COS_origins_all_bgri.csv.gz')),compression='gzip',dtype={'bgri2021':str})
  controls=pd.read_csv(io.BytesIO(z.read('origin_road_pilot.csv.gz')),compression='gzip',dtype={'bgri2021':str})
 controls=controls.loc[~controls.baseline_missing].copy();assert len(controls)==2000
 d=allorig[(allorig.population_2021>0)&(allorig.COS_vertex_m>1000)].copy()
 assert len(d)==35 and d.population_2021.sum()==118
 ledger,groups,fields=audit_cases(full,d)
 caseqa=dict(state='R5_NATIVE_CASE_EVIDENCE_CHECKED_CROSS_NETWORK_PENDING',R4_full_sha256=sha(fp),case_groups=groups,census_fields=fields,cases=ledger,point_6='HOLD_UNTIL_STABILIZATION')
 r4.register({'R5_case_review.json':js(caseqa)})
 log('R5 native 35-case audit readback committed')
 head=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
 # Freeze exact current registered production versions, including reconciled citizen v1.1.1.
 m={'CORE':manifest(CORE,'mn-sig-bgri-n1-v2-50472227064',head),'EDU':manifest(EDU,'mn-sig-edu23-v1-50542381955',head),'CIT':manifest(CIT,'mn-sig-cidadao-v111-51888132234',head)}
 zf={'CORE':zipped(m['CORE'],'MN-SIG-BGRI-N1-v2-cells.zip'),'EDU':zipped(m['EDU'],'MN-SIG-EDU23-cells.zip'),'CIT':zipped(m['CIT'],'MN-SIG-CIDADAO-cells.zip')}
 old=r2.raw(r2.BASE_PATH+'facility_snap_QA.csv.gz',r2.BASE);assert hashlib.sha256(old).hexdigest()=='17da1176ad95373dbc40e33523a27b96ce9043c5bcd673fe92daa0e90c2c9f5b'
 snap={'CORE':pd.read_csv(io.BytesIO(old),compression='gzip')}
 for k,n in [('EDU','MN-SIG-EDU23-territorial.zip'),('CIT','MN-SIG-CIDADAO-territorial.zip')]:
  with zipped(m[k],n) as zz:
   snap[k]=pd.read_csv(io.BytesIO(member(zz,m[k],'facility_snap_QA.csv.gz')),compression='gzip')
 p=asset('mn-f18-speed-profiles-v1-50439934757','F18-graph-speed-weights.npz','1f3ee19b19f6350eacff2d6901fab21f197ea49b0a3fc647d6e9a4898cf9e079')
 weights=np.load(p);ids=weights['osm_node_ids'];indptr=weights['indptr'];indices=weights['indices'];assert len(ids)==5171924 and len(indices)==10042542
 order=np.argsort(ids);ss=ids[order]
 tf=Transformer.from_crs(4326,3763,always_xy=True);lon,lat=tf.transform(weights['longitude'],weights['latitude']);coords=np.c_[lon,lat];tree=cKDTree(coords)
 orig=controls[['origin_x','origin_y']].to_numpy(float);cos=controls[['COS_x','COS_y']].to_numpy(float);resident=controls.population_2021.to_numpy();controlids=controls.bgri2021.tolist();selected=[x for x in full['selected_cases'] if x['proposed']]
 pts=np.array([full['origin_evidence'][x['bgri2021']][x['proposed']['origin']]['xy'] for x in selected])
 results=[];selected_qa={x['bgri2021']:{} for x in selected}
 for sc in 'ABC':
  G=csr_matrix((weights['seconds_'+sc],indices,indptr),shape=(len(ids),len(ids)));assert G.has_sorted_indices
  for k,services in SVC.items():
   for svc in services:
    f=snap[k];f=f[(f.service==svc)&(f.snap_status=='INCLUDED')]
    a=f.groupby('snap_graph_vertex',as_index=False).destination_connector_seconds.min()
    ti=a.snap_graph_vertex.to_numpy(np.int32);tc=np.maximum(a.destination_connector_seconds.to_numpy(float),1e-6);assert len(ti)>0
    dist=distances(G,ti,tc)
    expected=next(x for x in (m[k]['qa']['routing_metrics'] if k=='CORE' else m[k]['qa']['routes']) if x['scenario']==sc and x['service']==svc)
    assert len(ti)==expected['distinct_target_nodes'] and np.isfinite(dist).sum()==expected['reachable_graph_nodes']
    old_m,old_i,old_s=snaps(orig,tree,coords,dist);new_m,new_i,new_s=snaps(cos,tree,coords,dist)
    pat=('cells/BGRI2021_PT[0-9A-Z]+_scenario_'+sc+r'\.csv\.gz') if k=='CORE' else ('cells/'+svc+'_'+sc+r'_PT[0-9A-Z]+\.csv\.gz')
    col=svc.lower()+'_seconds' if k=='CORE' else 'seconds'
    previous=frames(zf[k],m[k],pat,col,controlids)
    old_valid=old_m<=1000;new_valid=new_m<=1000
    assert np.array_equal(old_valid,np.isfinite(previous))
    err=np.max(abs(previous[old_valid]-old_s[old_valid]));assert err<1e-3,(svc,sc,float(err))
    ok=old_valid&new_valid;delta=(new_s[ok]-old_s[ok])/60;w=resident[ok]
    impact={}
    for t in (5,10,15,30,45,60):
     up=ok&(old_s<=60*t)&(new_s>60*t);dn=ok&(old_s>60*t)&(new_s<=60*t)
     impact[str(t)]={'new_above_units':int(up.sum()),'new_below_units':int(dn.sum()),'new_above_residents':int(resident[up].sum()),'new_below_residents':int(resident[dn].sum())}
    results.append(dict(scenario=sc,service=svc,source_product=m[k]['product_id'],source_version=m[k]['version'],target_nodes=len(ti),old_sample_reproduction_max_seconds=float(err),paired_controls=int(ok.sum()),old_qualified_new_excluded=int((old_valid&~new_valid).sum()),weighted_avg_delta_minutes=float(np.average(delta,weights=w)),absolute_delta_p90_minutes=float(np.percentile(abs(delta),90)),transitions=impact))
    pm,pi,ps=snaps(pts,tree,coords,dist)
    for i,x in enumerate(selected):
     c=x['proposed'];local=c['tier']=='A_DOCUMENTED_LOCAL';vv={'qualified_via_original_vertex':bool(pm[i]<=1000),'vertex_connector_m':float(pm[i]),'vertex_route_minutes':float(ps[i]/60) if pm[i]<=1000 else None,'local_extension_status':'DOCUMENTED_NOT_INDEPENDENTLY_CORROBORATED' if local else 'NO_NEW_LOCAL_ARCS','local_path_minutes_10_20':{str(v):route_local(c,G,ids,order,ss,dist,v) for v in (10,20)} if local else None}
     selected_qa[x['bgri2021']][svc+'|'+sc]=vv
    del dist;gc.collect()
   log('R5 '+sc+' '+k+' control QA complete')
  del G;gc.collect()
 assert len(results)==33
 qualified=[]
 for x in selected:
  xx=selected_qa[x['bgri2021']]
  if x['proposed']['tier']=='BASELINE_ONLY' and all(v['qualified_via_original_vertex'] for v in xx.values()):qualified.append(x)
 all_pass=all(v['old_qualified_new_excluded']==0 for v in results)
 report={**caseqa,'state':'R5_BOUNDED_STABILIZATION_GATE_COMPLETE_WITH_RESIDUALS','run_id':RUN,'code_commit':CODE,'manifest_pin':head,'scope':'Same 2000 controls and eight R4 candidates; 11 registered network variants and A/B/C, no production or territorial recalculation','control_QA':results,'selected_cross_network_QA':selected_qa,'no_control_regression':all_pass,'baseline_only_all_network_candidate_units':len(qualified),'baseline_only_all_network_candidate_residents':sum(x['population'] for x in qualified),'qualification_limitations':['Generic buildings and COSc surfaces not accepted without independent residential evidence. Native BGRI counts do not geolocate dwellings.','Documented local path in Miranda do Douro retained separately until independent access/surface corroboration and speed choice.','Origin approximations from 2025/2026 applied to 2021 census counts; no redistribution. Sampling is a QA pilot, not regional estimate.','Residuals retained as NO_DATA, not assumed >60 minutes. Point 6 stays held.'],'canonical_product_delta':0}
 out=P/'R5_stabilization_gate.json';out.write_bytes(js(report))
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG R5 bounded stabilization gate','--notes','Private QA only; not canonical recalculation.')
 gh('release','upload',TAG,str(out),'--repo',REPO)
 v=P/'verify';v.mkdir();gh('release','download',TAG,'--repo',REPO,'--pattern',out.name,'--dir',str(v));assert sha(v/out.name)==sha(out)
 r4.register({'R5_stabilization_gate.json':js({**report,'private_release_tag':TAG,'report_sha256':sha(out)})})
 log('R5 control gate registered privately; point 6 held')
if __name__=='__main__':main()

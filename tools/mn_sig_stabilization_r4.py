#!/usr/bin/env python3
"""R4: residual origin evidence and stabilization pilot. No production changes."""
import os, io, json, zipfile, pathlib, hashlib, subprocess, base64, math, collections, gc
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from pyproj import Transformer
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import from_bounds, Window
import osmium
import mn_sig_origin_road_audit as r2
import mn_sig_local_links_r3 as r3
from mn_f68_cos2025_refresh import call,gh,sha,js,REPO,BRANCH,TOKEN,RUN,CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-stabilization-r4';P.mkdir(exist_ok=True)
TARGET='mn-sig-origin-road-audit-r4-20261228'
DEST='statistics/assessments/accessibility-origin-audit/20261228/R4/'
TAG='mn-sig-stabilization-r4-'+RUN
R3TAG='mn-sig-local-links-r3-52292305368'
RESIDENTIAL={'house','apartments','detached','semidetached_house','terrace','bungalow','residential','dormitory','farm','cabin','static_caravan'}
EXCLUDE={'garage','garages','shed','barn','stable','farm_auxiliary','industrial','commercial','retail','warehouse','church','school','hospital','service','roof','construction','ruins'}
def log(x):print(x,flush=True)
def register(files):
 # Use an isolated private QA branch, never the canonical registry.
 parent=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
 try:call('POST','/git/refs',{'ref':'refs/heads/'+TARGET,'sha':parent})
 except Exception:parent=call('GET','/git/ref/heads/'+TARGET)['object']['sha']
 elems=[]
 for path,b in files.items():
  digest=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
  obj=call('POST','/git/blobs',{'content':base64.b64encode(b).decode(),'encoding':'base64'});assert obj['sha']==digest
  elems.append(dict(path=DEST+path,mode='100644',type='blob',sha=obj['sha']))
 tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+parent)['tree']['sha'],'tree':elems})['sha']
 commit=call('POST','/git/commits',{'message':'MN-SIG R4 private stabilization QA; point 6 held','tree':tree,'parents':[parent]})['sha']
 call('PATCH','/git/refs/heads/'+TARGET,{'sha':commit,'force':False})
 assert call('GET','/git/ref/heads/'+TARGET)['object']['sha']==commit
def readback(d):
 p,digest=r3.release_asset(R3TAG,'local_connector_QA.json')
 a=json.loads(p.read_bytes());assert a['state']=='R3_LOCAL_CONNECTOR_CANDIDATES_NOT_STABILIZED' and a['target_units']==35 and a['population_denominator']==118
 # Exact case-level cross-tab, including evidence for conditional road paths.
 ledger=[]
 for r in d.itertuples():
  rows=[x for x in a['results'] if x['bgri2021']==r.bgri2021]
  assert len(rows)==6
  outcomes={}
  for x in rows:
   pth=x.get('path',[]);add=[e for e in pth if e['grade']!='BASELINE']
   outcomes[x['origin']+'|'+x['tier']]={'status':x['status'],'off_network_m':x.get('off_network_m'),'network_to_anchor_m':x.get('local_network_to_anchor_m'),'added_m':x.get('added_local_network_m'),'review_required':x.get('review_required'),'new_way_ids':sorted({e['way_id'] for e in add}),'new_way_tags':[{'way_id':e['way_id'],'grade':e['grade'],'tags':e['tags']} for e in {e['way_id']:e for e in add}.values()]}
  ledger.append({'bgri2021':r.bgri2021,'municipality':r.municipality_name,'population':int(r.population_2021),'regression':not bool(r.baseline_missing),'COS_residential_area_m2':float(r.COS_residential_area_m2),'outcomes':outcomes})
 assert len(ledger)==35 and sum(x['population'] for x in ledger)==118
 register({'R3_case_readback.json':js({'state':'R3_CASE_LEDGER_VERIFIED_R4_PENDING','source_asset_digest':digest,'cases':ledger,'point_6':'HOLD_UNTIL_STABILIZATION'})})
 log('R3 35-case ledger privately verified')
 return ledger,digest
def target_geometries(d):
 f=r2.download(r2.PUBLIC,'mn-f67-bgri21-cont-original-INE-verified-20261031','BGRI21_CONT.zip',246754080,r2.F67_SHA)
 p=r2.unpack_member(f,'.gpkg')
 s=d.bgri2021.tolist();assert all(x.isdigit() for x in s)
 where="BGRI2021 IN ("+",".join("'"+x+"'" for x in s)+")"
 out=P/'target.gpkg'
 subprocess.run(['ogr2ogr','-f','GPKG',str(out),str(p),'BGRI21_CONT','-where',where,'-nlt','CONVERT_TO_LINEAR'],check=True)
 g=gpd.read_file(out,columns=['BGRI2021','N_INDIVIDUOS']).rename(columns={'BGRI2021':'bgri2021'}).set_index('bgri2021').loc[s]
 assert len(g)==35 and g.crs.to_epsg()==3763 and np.array_equal(g.N_INDIVIDUOS.to_numpy(),d.population_2021.to_numpy())
 a=g.geometry.to_numpy();assert shapely.is_valid(a).all()
 return a
def building_class(t):
 b=t.get('building','');u=t.get('building:use','')
 if b in ('','no') or b in EXCLUDE or (u and u not in ('residential','yes')):return None
 if b in RESIDENTIAL or u=='residential':return 'EXPLICIT_RESIDENTIAL'
 if b=='yes' and not any(t.get(k) for k in ('amenity','shop','office','tourism','industrial','leisure','craft','man_made')):
  return 'GENERIC_ADDRESSED' if t.get('addr:housenumber') or t.get('addr:housename') else 'GENERIC_UNCLASSIFIED'
 return None
def weighted_point(gs):
 union=shapely.union_all(gs);assert not union.is_empty
 p=shapely.centroid(union)
 if not shapely.covers(union,p):p=shapely.get_point(shapely.shortest_line(union,p),0)
 assert shapely.distance(union,p)<=1e-6
 return [float(p.x),float(p.y)],float(union.area)
def osm_buildings(pbf,geom):
 # OSM multipolygon assembly includes closed ways and relations. Select native footprint pieces by exact intersection.
 tf=Transformer.from_crs(4326,3763,always_xy=True);back=Transformer.from_crs(3763,4326,always_xy=True)
 ll=shapely.transform(geom,lambda x,y:back.transform(x,y),interleaved=False)
 tree=shapely.STRtree(ll);factory=osmium.geom.WKBFactory()
 store=collections.defaultdict(list);evidence=collections.defaultdict(list);counts=collections.Counter();errors=0
 class H(osmium.SimpleHandler):
  def area(self,a):
   nonlocal errors
   t={k:v for k,v in a.tags};c=building_class(t)
   if c is None:return
   try:g=shapely.from_wkb(factory.create_multipolygon(a))
   except Exception:errors+=1;return
   if g.is_empty:return
   if not shapely.is_valid(g):g=shapely.make_valid(g)
   ix=tree.query(g,predicate='intersects')
   if not len(ix):return
   gg=shapely.transform(g,lambda x,y:tf.transform(x,y),interleaved=False)
   for i in ix:
    inter=shapely.intersection(gg,geom[i])
    if inter.area<=0:continue
    k=(int(i),c);store[k].append(inter)
    evidence[k].append({'osm_id':int(a.orig_id()),'osm_type':'way' if a.from_way() else 'relation','building':t.get('building'),'building_use':t.get('building:use'),'address_tag_present':bool(t.get('addr:housenumber') or t.get('addr:housename')),'area_in_subsection_m2':float(inter.area)})
    counts[c]+=1
 H().apply_file(str(pbf),locations=True,idx='flex_mem')
 ans={}
 for k,gs in store.items():
  xy,m=weighted_point(gs);ans[k]={'xy':xy,'footprint_area_m2':m,'evidence':evidence[k]}
 return ans,{'building_intersections_by_class':dict(counts),'geometry_decode_errors_national':errors,'case_geometries':len(geom),'source':'exact OSM original full 2026-11-01; mapped footprints not dwelling counts'}
def cosc_candidates(d,geom):
 # Broad surface only, explicitly exploratory when COS residential support is absent.
 head=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
 mf=json.loads(r2.raw(r2.F68,head));cosc=mf['native_cosc2025_original_intake']
 assert cosc['archive']['archive_sha256']=='601fa92cc8de9d528ef72daf8df10b37379daca81a9b4932ecb5d966a0886274'
 q=r2.reassemble_release(cosc,True);code,legend=r2.cosc_code(q);tif=r2.unpack_member(q,'.tif');assert code==100
 ans={}
 with rasterio.open(tif) as src:
  assert src.crs.to_epsg()==3763 and tuple(src.res)==(10,10)
  for i,p in enumerate(geom):
   w=from_bounds(*p.bounds,transform=src.transform);c0=max(0,math.floor(w.col_off));r0=max(0,math.floor(w.row_off));c1=min(src.width,math.ceil(w.col_off+w.width));r1=min(src.height,math.ceil(w.row_off+w.height))
   if c1<=c0 or r1<=r0:continue
   win=Window(c0,r0,c1-c0,r1-r0);arr=src.read(1,window=win);mask=geometry_mask([p],out_shape=arr.shape,transform=src.window_transform(win),invert=True)
   rr,cc=np.where(mask&(arr==100))
   if not len(rr):continue
   x,y=rasterio.transform.xy(src.window_transform(win),rr,cc,offset='center');x=np.asarray(x);y=np.asarray(y);j=np.argmin((x-x.mean())**2+(y-y.mean())**2)
   ans[i]={'xy':[float(x[j]),float(y[j])],'artificialised_pixels':len(rr)}
 return ans,{'manifest_pin':head,'class':code,'label':'Artificializado','scope':'Exploratory; not building or dwelling evidence'}
def make_origins(d,buildings,cosc):
 pts=[];metas=[];details={}
 for i,r in enumerate(d.itertuples()):
  cand={'COS_WEIGHTED':{'xy':[r.COS_x,r.COS_y]},'ORIGINAL_CENTROID_OR_INTERIOR':{'xy':[r.origin_x,r.origin_y]}}
  for c in ('EXPLICIT_RESIDENTIAL','GENERIC_ADDRESSED','GENERIC_UNCLASSIFIED'):
   if (i,c) in buildings:cand['OSM_'+c]=buildings[i,c]
  if i in cosc:cand['COSC_ARTIFICIALISED_ONLY']=cosc[i]
  for name,info in cand.items():
   pts.append(info['xy']);metas.append({'bgri2021':r.bgri2021,'municipality':r.municipality_name,'population':int(r.population_2021),'regression':not bool(r.baseline_missing),'origin':name,'reference_COS_vertex_m':float(r.COS_vertex_m),'reference_baseline_vertex_m':float(r.baseline_vertex_m)})
  details[r.bgri2021]=cand
 return np.array(pts),metas,details
def choose(d,results):
 # Methodological priority, not selection by quickest travel time. Retain incumbent origin for a documented regression.
 # All selected links remain candidates; conditional road or generic footprint paths never qualify automatically.
 out=[]
 for r in d.itertuples():
  rr=[x for x in results if x['bgri2021']==r.bgri2021]
  good={(x['origin'],x['tier']):x for x in rr if x['status']=='CANDIDATE_CONNECTED_WITHIN_1KM' and not x.get('driveway_terminal_review',False)}
  order=[('COS_WEIGHTED','BASELINE_ONLY'),('COS_WEIGHTED','A_DOCUMENTED_LOCAL'),('OSM_EXPLICIT_RESIDENTIAL','BASELINE_ONLY'),('OSM_EXPLICIT_RESIDENTIAL','A_DOCUMENTED_LOCAL')]
  if not r.baseline_missing:order.append(('ORIGINAL_CENTROID_OR_INTERIOR','BASELINE_ONLY'))
  chosen=next((good[k] for k in order if k in good),None)
  other=[{'origin':x['origin'],'tier':x['tier'],'off_network_m':x.get('off_network_m'),'status':x['status'],'review_required':x.get('review_required'),'driveway_terminal_review':x.get('driveway_terminal_review')} for x in rr]
  out.append({'bgri2021':r.bgri2021,'municipality':r.municipality_name,'population':int(r.population_2021),'regression':not bool(r.baseline_missing),'proposed':chosen,'tests':other,'state':'CANDIDATE_FOR_VALIDATION' if chosen else 'RESIDUAL_REQUIRES_CASE_REVIEW'})
 return out
def control_times(G,ids,selected):
 # Paired pilot only: 2,000 originally qualified R2 controls, A/free-flow three baseline seed networks.
 p=r3.P/'MN-SIG-ORIGIN-ROAD-AUDIT.zip'
 with zipfile.ZipFile(p) as z:
  controls=pd.read_csv(io.BytesIO(z.read('origin_road_pilot.csv.gz')),compression='gzip',dtype={'bgri2021':str})
 controls=controls.loc[~controls.baseline_missing].copy();assert len(controls)==2000
 # Get original graph coordinates exactly from the verified baseline file reused by r3.baseline.
 z=np.load(r2.P/'base-r3.npz');assert np.array_equal(z['osm_node_ids'],ids)
 tf=Transformer.from_crs(4326,3763,always_xy=True);x,y=tf.transform(z['longitude'],z['latitude']);coords=np.c_[x,y]
 f=pd.read_csv(io.BytesIO(r2.raw(r2.BASE_PATH+'facility_snap_QA.csv.gz',r2.BASE)),compression='gzip')
 orig=controls[['origin_x','origin_y']].to_numpy(float);cos=controls[['COS_x','COS_y']].to_numpy(float)
 rev=G.T.tocsr();n=G.shape[0];order=np.argsort(ids);ss=ids[order]
 out={}
 for service in ('CSP','SCHOOLS','EMERGENCY'):
  ff=f[(f.service==service)&(f.snap_status=='INCLUDED')].copy()
  target=ff.groupby('snap_graph_vertex',as_index=False).destination_connector_seconds.min()
  ti=target.snap_graph_vertex.to_numpy(np.int32);tc=np.maximum(target.destination_connector_seconds.to_numpy(float),1e-6)
  aug=csr_matrix((np.concatenate([rev.data.astype(float),tc]),np.concatenate([rev.indices,ti]),np.append(rev.indptr,rev.nnz+len(ti)).astype(np.int32)),shape=(n+1,n+1))
  dist=dijkstra(aug,directed=True,indices=n)[:n];reach=np.isfinite(dist);ix=np.flatnonzero(reach);tree=cKDTree(coords[ix])
  a,ai=tree.query(orig,workers=2);b,bi=tree.query(cos,workers=2)
  asec=dist[ix[ai]]+a*.18;bsec=dist[ix[bi]]+b*.18
  ok=(a<=1000)&(b<=1000);delta=(bsec[ok]-asec[ok])/60;w=controls.population_2021.to_numpy()[ok]
  out[service]={'paired_qualified_controls':int(ok.sum()),'excluded_control_pairs':int((~ok).sum()),'control_residents':int(w.sum()),'weighted_mean_delta_minutes':float(np.average(delta,weights=w)),'delta_p10_p50_p90_minutes':list(map(float,np.percentile(delta,[10,50,90]))),'absolute_delta_p90_minutes':float(np.percentile(abs(delta),90)),'threshold_transitions':{str(k):{'new_above':int(((asec[ok]<=60*k)&(bsec[ok]>60*k)).sum()),'new_below':int(((asec[ok]>60*k)&(bsec[ok]<=60*k)).sum())} for k in (5,10,15,30,45,60)}}
  # For the residual proposed paths, use exact baseline edge speed times, new local arcs at 10/20 km/h as sensitivity.
  for row in selected:
   choice=row['proposed']
   if not choice:continue
   travel={}
   for speed in (10,20):
    secs=choice['off_network_m']*.18+dist[choice['anchor_baseline_index']]
    for e in choice['path']:
     if e['grade']=='BASELINE':
      u=int(order[np.searchsorted(ss,e['from_osm_node'])]);v=int(order[np.searchsorted(ss,e['to_osm_node'])]);edge=float(G[u,v]);assert edge>0
      secs+=edge*e['traversed_m']/e['length_m']
     else:secs+=e['traversed_m']*3.6/speed
    assert np.isfinite(secs)
    travel[str(speed)]=float(secs/60)
   row.setdefault('pilot_minutes_by_service_and_local_speed_kmh',{})[service]=travel
  del aug,dist,tree
 return out
def main():
 assert TOKEN and call('GET','')['private'] is True
 d,r2_digest=r3.load_targets();ledger,r3_digest=readback(d)
 geom=target_geometries(d)
 G,ids,reachable,baseqa,source=r3.baseline()
 pbf=P/'portugal-261101.osm.pbf'
 subprocess.run(['curl','-fLsS','--connect-timeout','30','--max-time','900','--retry','2','-o',str(pbf),source['source_url']],check=True)
 assert pbf.stat().st_size==source['source_bytes'] and sha(pbf)==source['source_sha256']
 buildings,bqa=osm_buildings(pbf,geom);log('OSM residential footprint evidence extracted')
 cosc,cqa=cosc_candidates(d,geom)
 pts,metas,details=make_origins(d,buildings,cosc)
 ways,blocked,wayqa=r3.collect(pbf,pts);coords,nodeids,baseix,anchors,arcs,arcqa=r3.build_local(ways,blocked,G,ids,reachable)
 del ways;gc.collect()
 results=[]
 for label,grades in [('BASELINE_ONLY',{'BASELINE'}),('A_DOCUMENTED_LOCAL',{'BASELINE','A_EXPLICIT_ACCESS_AND_SURFACE'}),('B_CONDITIONAL_REVIEW',{'BASELINE','A_EXPLICIT_ACCESS_AND_SURFACE','B_REVIEW_REQUIRED'})]:
  results+=r3.test_tier(label,grades,coords,nodeids,baseix,anchors,arcs,pts,metas)
 selected=choose(d,results);control=control_times(G,ids,selected)
 good=[x for x in selected if x['proposed']]
 residual=[x for x in selected if not x['proposed']]
 counts={k:{'units':len([r for r in good if r['proposed']['origin']==k]),'residents':sum(r['population'] for r in good if r['proposed']['origin']==k)} for k in sorted({r['proposed']['origin'] for r in good})}
 qa={'state':'R4_METHOD_CANDIDATE_REQUIRES_FINAL_VALIDATION','run_id':RUN,'code_commit':CODE,'R2_asset_digest':r2_digest,'R3_asset_digest':r3_digest,'exact_OSM_sha256':source['source_sha256'],'target_units':35,'target_residents':118,'origins_by_type':dict(collections.Counter(m['origin'] for m in metas)),'building_QA':bqa,'COSc_QA':cqa,'local_arc_counts':arcqa,'baseline_reachability':baseqa,'candidate_units':len(good),'candidate_residents':sum(x['population'] for x in good),'candidate_origin_counts':counts,'residual_units':len(residual),'residual_residents':sum(x['population'] for x in residual),'residual_cases':[{'bgri2021':x['bgri2021'],'municipality':x['municipality'],'population':x['population'],'regression':x['regression']} for x in residual],'regression_recovered':sum(x['regression'] for x in good),'control_travel_time_pilot':control,'limitations':['Explicit OSM residential footprints are incomplete, not dwelling counts or verified occupancy; no census population redistribution. Generic OSM and COSc-only origins exploratory.','Selected candidate paths retain 1 km off-network limit; actual road path length is included, but OSM access/surface tags and geometric initial connector require individual corroboration.','Only 2,000 paired controls and three services, free-flow profile A. Local additions at 10/20 km/h sensitivity, not calibrated speed. Other equipment networks and profiles must be validated before production.','Three regressions may retain validated original baseline point as an explicit fallback; no shortest-time selection of origin.'],'point_6':'HOLD_UNTIL_STABILIZATION','canonical_product_delta':0}
 full={**qa,'origin_evidence':details,'route_tests':results,'selected_cases':selected}
 f=P/'R4_full_case_QA.json';f.write_bytes(js(full));q=P/'R4_stabilization_QA.json';q.write_bytes(js(qa))
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG R4 stabilization candidates','--notes','Private pilot, no production or canonical update.')
 gh('release','upload',TAG,str(f),str(q),'--repo',REPO)
 v=P/'verify';v.mkdir()
 for p in (f,q):
  gh('release','download',TAG,'--repo',REPO,'--pattern',p.name,'--dir',str(v));assert sha(v/p.name)==sha(p)
 compact={**qa,'private_release_tag':TAG,'full_report_sha256':sha(f)}
 register({'R4_stabilization_summary.json':js(compact),'R4_case_disposition.json':js([{'bgri2021':x['bgri2021'],'municipality':x['municipality'],'population':x['population'],'regression':x['regression'],'state':x['state'],'proposed':{k:v for k,v in x['proposed'].items() if k!='path'} if x['proposed'] else None,'tests':x['tests'],'pilot_minutes':x.get('pilot_minutes_by_service_and_local_speed_kmh')} for x in selected])})
 log('R4 private candidate QA committed; point 6 held')
if __name__=='__main__':main()

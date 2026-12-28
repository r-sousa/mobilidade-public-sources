#!/usr/bin/env python3
"""R3: local OSM connector paths to existing F18; no facility time recalculation or graph promotion."""
import os, io, json, zipfile, gzip, pathlib, hashlib, subprocess, base64, math, collections, gc
import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
import osmium
from mn_f68_cos2025_refresh import call, gh, sha, js, REPO, BRANCH, TOKEN, RUN, CODE
from mn_sig_origin_road_audit import raw, graphfile, BASE, BASE_PATH, GRAPH_RECEIPT
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-local-links';P.mkdir(exist_ok=True)
R2TAG='mn-sig-origin-road-audit-52288257288'
TAG='mn-sig-local-links-r3-'+RUN
TARGET='mn-sig-origin-road-audit-r3-20261228'
DEST='statistics/assessments/accessibility-origin-audit/20261228/R3/'
RADIUS=5000.0;MAX_OFF=1000.0
BASE_CLASSES={'motorway','motorway_link','trunk','trunk_link','primary','primary_link','secondary','secondary_link','tertiary','tertiary_link','unclassified','residential','living_street','service'}
PERMIT={'yes','designated','permissive'}
DENY={'no','private','agricultural','forestry','delivery','customers','destination','permit','emergency'}
SURF_OK={'asphalt','paved','concrete','concrete:plates','concrete:lanes','paving_stones','sett','compacted','fine_gravel'}
SURF_BAD={'mud','sand','snow','ice','rock','grass','ground','dirt'}
SMOOTH_BAD={'very_bad','horrible','very_horrible','impassable'}
KEYS=('highway','service','tracktype','surface','smoothness','access','vehicle','motor_vehicle','motorcar','oneway','oneway:motorcar','oneway:motor_vehicle','junction')
def log(x):print(x,flush=True)
def release_asset(tag,name):
 r=call('GET','/releases/tags/'+tag);a=next(v for v in r['assets'] if v['name']==name)
 p=P/name
 gh('release','download',tag,'--repo',REPO,'--pattern',name,'--dir',str(P))
 assert p.stat().st_size==a['size'] and 'sha256:'+sha(p)==a['digest']
 return p,a['digest']
def status(t):
 # Motorcar tag precedence. Any unresolved access/oneway conditional is excluded from new links.
 vals=[(k,t.get(k,'')) for k in ('motorcar','motor_vehicle','vehicle','access')]
 k,v=next(((k,v) for k,v in vals if v),('',''))
 conditional=any(t.get(x+':conditional') for x in ('motorcar','motor_vehicle','vehicle','access','oneway','oneway:motorcar','oneway:motor_vehicle'))
 if conditional or v in DENY or (v and v not in PERMIT):return 'RESTRICTED_OR_UNRESOLVED'
 h=t.get('highway');serv=t.get('service','')
 # No expansion for arbitrary footways, bridleways, paths or untagged vehicular roads.
 local=(h=='track' or (h=='service' and serv=='driveway'))
 if not local or t.get('area')=='yes':return 'OTHER'
 sf=t.get('surface','');sm=t.get('smoothness','');gr=t.get('tracktype','')
 if sf in SURF_BAD or sm in SMOOTH_BAD or gr in ('grade4','grade5'):return 'POOR_SURFACE'
 explicit=k in ('motorcar','motor_vehicle','vehicle') and v in PERMIT
 physical=(sf in SURF_OK or sm in ('excellent','good','intermediate') or gr in ('grade1','grade2'))
 if explicit and physical:return 'A_EXPLICIT_ACCESS_AND_SURFACE'
 if explicit or physical or (k=='access' and v in PERMIT):return 'B_REVIEW_REQUIRED'
 return 'UNQUALIFIED_TRACK'
def directions(t):
 o=t.get('oneway:motorcar',t.get('oneway:motor_vehicle',t.get('oneway','')))
 if o=='-1':return False,True
 if o in ('yes','1','true') or (o not in ('no','0','false') and (t.get('highway')=='motorway' or t.get('junction') in ('roundabout','circular'))):return True,False
 if o not in ('','no','0','false'):return False,False
 return True,True
def selftest():
 assert status({'highway':'track','motor_vehicle':'yes','surface':'compacted'})=='A_EXPLICIT_ACCESS_AND_SURFACE'
 assert status({'highway':'track','surface':'compacted'})=='B_REVIEW_REQUIRED'
 assert status({'highway':'track','motor_vehicle':'private','surface':'asphalt'})=='RESTRICTED_OR_UNRESOLVED'
 assert status({'highway':'track','motorcar':'yes','surface':'mud'})=='POOR_SURFACE'
 assert status({'highway':'track','motorcar':'yes','motorcar:conditional':'no @ (winter)','surface':'paved'})=='RESTRICTED_OR_UNRESOLVED'
 assert directions({'oneway':'-1'})==(False,True)
def load_targets():
 p,digest=release_asset(R2TAG,'MN-SIG-ORIGIN-ROAD-AUDIT.zip')
 with zipfile.ZipFile(p) as z:
  d=pd.read_csv(io.BytesIO(z.read('COS_origins_all_bgri.csv.gz')),compression='gzip',dtype={'bgri2021':str,'municipality_code':str})
  qa=json.loads(z.read('audit_QA.json'))
 assert qa['state']=='CANDIDATE_AUDIT_NOT_STABILIZED' and len(d)==69338 and d.population_2021.sum()==3586586
 x=d[(d.population_2021>0)&(d.COS_vertex_m>MAX_OFF)].copy().reset_index(drop=True)
 assert len(x)==35 and x.population_2021.sum()==118
 assert (~x.baseline_missing).sum()==3 and x.loc[~x.baseline_missing,'population_2021'].sum()==12
 return x,digest
def baseline():
 rr=json.loads(raw(GRAPH_RECEIPT,BASE))['requests']
 q=graphfile(next(x['graph'] for x in rr if x['stage']=='road_access_model'),'base-r3.npz')
 z=np.load(q);n=len(z['osm_node_ids']);assert n==5171924
 G=csr_matrix((z['seconds'],z['indices'],z['indptr']),shape=(n,n));assert G.nnz==10042542 and G.has_sorted_indices
 ids=z['osm_node_ids'];assert len(np.unique(ids))==n
 f=pd.read_csv(io.BytesIO(raw(BASE_PATH+'facility_snap_QA.csv.gz',BASE)),compression='gzip')
 rev=G.T.tocsr();reach=np.ones(n,bool);qa={}
 for service in ('CSP','SCHOOLS','EMERGENCY'):
  ts=np.unique(f[(f.service==service)&(f.snap_status=='INCLUDED')].snap_graph_vertex.to_numpy(np.int32))
  assert len(ts)>0
  b=np.isfinite(dijkstra(rev,indices=ts,min_only=True,directed=True));reach&=b
  qa[service]={'target_nodes':len(ts),'reachable_nodes':int(b.sum())}
 del rev
 # Source baseline graph node IDs and directions are preserved exactly.
 return G,ids,reach,qa,next(x for x in rr if x['stage']=='source_subset')
def collect(pbf,origins):
 # First collect eligible candidate ways and existing road-class ways near the 35 paired origins.
 # Shared original OSM node IDs, not geometric crossing, define connectivity.
 T=Transformer.from_crs(4326,3763,always_xy=True)
 tree=shapely.STRtree(shapely.points(origins))
 blocked=set();ways=[];counts=collections.Counter()
 # Barrier nodes are excluded from new arcs unless unambiguous motor access or harmless cattle grid.
 class H(osmium.SimpleHandler):
  def node(self,n):
   if not n.tags.get('barrier'):return
   t=n.tags;b=t.get('barrier')
   mot=next((t.get(k) for k in ('motorcar','motor_vehicle','vehicle','access') if t.get(k)),None)
   if mot in DENY or (b not in ('cattle_grid','toll_booth') and mot not in PERMIT) or any(t.get(k+':conditional') for k in ('motorcar','motor_vehicle','vehicle','access')):
    blocked.add(n.id)
  def way(self,w):
   h=w.tags.get('highway')
   if not h:return
   t={k:v for k,v in w.tags};grade=status(t)
   if h not in BASE_CLASSES and h!='track':return
   # Only nearby ways; avoid creating geometry from invalid location gaps.
   nodes=[(int(n.ref),n.location.lon,n.location.lat) if n.location.valid() else None for n in w.nodes]
   valid=[a for a in nodes if a is not None]
   if len(valid)<2:return
   aa=np.array([(a[1],a[2]) for a in valid])
   if aa[:,0].max()<-9.5 or aa[:,0].min()>-5.8 or aa[:,1].max()<40.5 or aa[:,1].min()>42.4:return
   x,y=T.transform(aa[:,0],aa[:,1]);xy=np.c_[x,y]
   if not len(tree.query(shapely.LineString(xy),predicate='dwithin',distance=RADIUS)):return
   byid={a[0]:tuple(map(float,b)) for a,b in zip(valid,xy)}
   clean={k:t[k] for k in KEYS if k in t}
   for k,v in t.items():
    if k.endswith(':conditional') and k.split(':')[0] in ('access','vehicle','motor_vehicle','motorcar','oneway'):clean[k]=v
   if h in BASE_CLASSES or grade.startswith(('A_','B_')):
    ways.append((int(w.id),grade,clean,[a[0] if a else None for a in nodes],byid,directions(t)))
   counts[h+'|'+grade]+=1
 H().apply_file(str(pbf),locations=True,idx='flex_mem')
 log('Exact dated OSM local-way collection complete')
 return ways,blocked,dict(counts)
def build_local(ways,blocked,G,ids,reachable):
 # Select exact baseline arcs or candidate local track/driveway arcs. Baseline arcs cannot be newly fabricated.
 nodeids=np.array(sorted({n for w in ways for n in w[3] if n is not None}),dtype=np.int64)
 lookup={int(n):i for i,n in enumerate(nodeids)};N=len(nodeids);coords=np.zeros((N,2))
 order=np.argsort(ids);ss=ids[order];pos=np.searchsorted(ss,nodeids);valid=pos<len(ss)
 valid[valid]=ss[pos[valid]]==nodeids[valid]
 baseix=np.full(N,-1,dtype=np.int64);baseix[valid]=order[pos[valid]]
 anchors=np.flatnonzero(valid & reachable[np.maximum(baseix,0)])
 assert len(anchors)>0
 arcs={};counts=collections.Counter()
 def base_allowed(i,j):
  u,v=baseix[i],baseix[j]
  if u<0 or v<0:return False
  a,b=G.indptr[u],G.indptr[u+1];k=np.searchsorted(G.indices[a:b],v)+a
  return k<b and G.indices[k]==v
 def setarc(i,j,grade,wayid,t,length):
  k=(i,j);x=arcs.get(k);rank={'BASELINE':0,'A_EXPLICIT_ACCESS_AND_SURFACE':1,'B_REVIEW_REQUIRED':2}
  if x is None or (rank[grade],length,wayid)<(rank[x['grade']],x['length_m'],x['way_id']):
   arcs[k]={'grade':grade,'way_id':wayid,'tags':t,'length_m':length}
 for wid,grade,t,nodes,byid,direct in ways:
  for nid,xy in byid.items():coords[lookup[nid]]=xy
  for a,b in zip(nodes,nodes[1:]):
   if a is None or b is None or a==b:continue
   i,j=lookup[a],lookup[b];ll=math.dist(byid[a],byid[b])
   if ll<.01:continue
   for u,v,aa,bb,allowed in ((i,j,a,b,direct[0]),(j,i,b,a,direct[1])):
    if base_allowed(u,v):
     # Preserve exact baseline arc; do not mislabel it as a new track merely sharing node IDs.
     if t.get('highway') in BASE_CLASSES and not (t.get('highway')=='service' and t.get('service') in ('parking_aisle','driveway','drive-through')):
      setarc(u,v,'BASELINE',wid,t,ll)
     continue
    if not allowed or aa in blocked or bb in blocked:continue
    if grade in ('A_EXPLICIT_ACCESS_AND_SURFACE','B_REVIEW_REQUIRED'):
     setarc(u,v,grade,wid,t,ll)
 for e in arcs.values():counts[e['grade']]+=1
 assert counts['BASELINE']>0
 return coords,nodeids,baseix,anchors,arcs,dict(counts)
def test_tier(label,allowed,coords,nodeids,baseix,anchors,arcs,points,units):
 keys=[k for k,e in arcs.items() if e['grade'] in allowed]
 assert len(keys)>0
 u,v=np.array(keys,dtype=int).T
 lengths=np.array([arcs[k]['length_m'] for k in keys])
 mat=csr_matrix((lengths,(u,v)),shape=(len(coords),len(coords)))
 dist,pred,source=dijkstra(mat.T.tocsr(),indices=anchors,min_only=True,directed=True,return_predecessors=True)
 reachable=np.isfinite(dist[v]);u=u[reachable];v=v[reachable];lengths=lengths[reachable]
 ls=shapely.linestrings(np.stack([coords[u],coords[v]],axis=1));tree=shapely.STRtree(ls)
 results=[]
 for k,(xy,meta) in enumerate(zip(points,units)):
  pt=shapely.Point(*xy);ix,distance=tree.query_nearest(pt,all_matches=True,return_distance=True)
  ix=np.atleast_1d(ix);distance=np.atleast_1d(distance)
  if not len(ix):results.append({**meta,'tier':label,'status':'NO_REACHABLE_SEGMENT_LOCAL'});continue
  # Choose closest off-network point, then shortest actual link to a shared reachable baseline anchor.
  proj=shapely.line_locate_point(ls[ix],pt);tot=lengths[ix]-proj+dist[v[ix]]
  j=int(np.lexsort((ix,tot,distance))[0]);e=int(ix[j]);off=float(distance[j])
  if off>MAX_OFF:
   results.append({**meta,'tier':label,'status':'OFF_NETWORK_GT_1KM','off_network_m':off})
   continue
  a,b=int(u[e]),int(v[e]);key=(a,b);edge=arcs[key]
  path=[{**edge,'from_osm_node':int(nodeids[a]),'to_osm_node':int(nodeids[b]),'traversed_m':float(lengths[e]-proj[j]),'partial_first_arc':True}]
  curr=b
  for _ in range(len(coords)):
   if dist[curr]<=1e-8:break
   nxt=int(pred[curr]);assert nxt>=0 and (curr,nxt) in arcs
   ee=arcs[(curr,nxt)];assert ee['grade'] in allowed and dist[nxt]<dist[curr]
   path.append({**ee,'from_osm_node':int(nodeids[curr]),'to_osm_node':int(nodeids[nxt]),'traversed_m':ee['length_m'],'partial_first_arc':False});curr=nxt
  else:raise AssertionError('predecessor chain cycle')
  assert baseix[curr]>=0 and source[b]==curr and np.isclose(sum(p['traversed_m'] for p in path),tot[j],rtol=1e-7,atol=1e-6)
  add=sum(p['traversed_m'] for p in path if p['grade']!='BASELINE')
  results.append({**meta,'tier':label,'status':'CANDIDATE_CONNECTED_WITHIN_1KM','off_network_m':off,'local_network_to_anchor_m':float(tot[j]),'added_local_network_m':float(add),'anchor_osm_node':int(nodeids[curr]),'anchor_baseline_index':int(baseix[curr]),'path':path,'review_required':any(p['grade']=='B_REVIEW_REQUIRED' for p in path),'driveway_terminal_review':any(p['tags'].get('service')=='driveway' and p['grade']!='BASELINE' for p in path)})
 return results
def tally(rs):
 return {'units':len(rs),'residents':sum(r['population'] for r in rs),'regression_units':sum(r['regression'] for r in rs),'regression_residents':sum(r['population'] for r in rs if r['regression'])}
def main():
 selftest();assert TOKEN and call('GET','')['private'] is True
 d,r2_digest=load_targets();origins=np.vstack([d[['COS_x','COS_y']].to_numpy(float),d[['origin_x','origin_y']].to_numpy(float)])
 meta=[dict(bgri2021=r.bgri2021,municipality=r.municipality_name,population=int(r.population_2021),regression=not bool(r.baseline_missing),origin=tag,reference_COS_vertex_m=float(r.COS_vertex_m),reference_baseline_vertex_m=float(r.baseline_vertex_m)) for tag in ('COS_WEIGHTED','ORIGINAL_CENTROID_OR_INTERIOR') for r in d.itertuples()]
 G,ids,reachable,baseqa,source=baseline();pbf=P/'portugal-261101.osm.pbf'
 subprocess.run(['curl','-fLsS','--connect-timeout','30','--max-time','900','--retry','2','-o',str(pbf),source['source_url']],check=True)
 assert pbf.stat().st_size==source['source_bytes'] and sha(pbf)==source['source_sha256']
 ways,blocked,wayqa=collect(pbf,origins);coords,nodeids,baseix,anchors,arcs,arcqa=build_local(ways,blocked,G,ids,reachable)
 del ways,G,ids;gc.collect()
 allresults=[]
 for label,grades in [('BASELINE_ONLY',{'BASELINE'}),('A_DOCUMENTED_LOCAL',{'BASELINE','A_EXPLICIT_ACCESS_AND_SURFACE'}),('B_CONDITIONAL_REVIEW',{'BASELINE','A_EXPLICIT_ACCESS_AND_SURFACE','B_REVIEW_REQUIRED'})]:
  allresults+=test_tier(label,grades,coords,nodeids,baseix,anchors,arcs,origins,meta)
 summary={}
 for label in ('BASELINE_ONLY','A_DOCUMENTED_LOCAL','B_CONDITIONAL_REVIEW'):
  summary[label]={}
  for orig in ('COS_WEIGHTED','ORIGINAL_CENTROID_OR_INTERIOR'):
   rr=[r for r in allresults if r['tier']==label and r['origin']==orig]
   good=[r for r in rr if r['status']=='CANDIDATE_CONNECTED_WITHIN_1KM']
   summary[label][orig]={'connected':tally(good),'residual':tally([r for r in rr if r not in good]),'uses_new_arcs':tally([r for r in good if r['added_local_network_m']>1e-6]),'uses_review_arcs':tally([r for r in good if r['review_required']])}
 # Only private candidate results. No result admits routes or changes production.
 report={'state':'R3_LOCAL_CONNECTOR_CANDIDATES_NOT_STABILIZED','run_id':RUN,'code_commit':CODE,'R2_asset_digest':r2_digest,'exact_OSM_sha256':source['source_sha256'],'source_vintage':'2026-11-01','population_denominator':118,'target_units':35,'regression_units':3,'regression_population':12,'radius_m':RADIUS,'max_off_network_connector_m':MAX_OFF,'baseline_service_reachability':baseqa,'anchors_reachable_all_three_services':len(anchors),'local_way_counts':wayqa,'local_arc_counts':arcqa,'summary':summary,'results':allresults,'limitations':['A and B remain candidate extensions; OSM tags do not establish current legal access, surface or maintenance. B requires explicit review, A requires confirmation and graph QA.','1 km applies to off-network connector only, not distance travelled on actual roads. No fabricated road segment or crossing; only shared original OSM IDs.','Origin-to-first-road offset remains a geometric proxy and requires physical access/barrier review.','Exact baseline directional arcs preserved; candidate local tracks/driveways are never allowed to create through shortcuts in production.','Anchors are reachable to CSP, schools and emergency baseline seeds; other equipment networks and speed profiles must be tested before production.','Original origin is a control for the three regressions, not an automatic fallback selection.'],'point_6':'HOLD_UNTIL_STABILIZATION','canonical_product_delta':0}
 out=P/'local_connector_QA.json';out.write_bytes(js(report))
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG R3 local road connector audit','--notes','Private candidates only. No F18 or facility product promotion.')
 gh('release','upload',TAG,str(out),'--repo',REPO)
 v=P/'verify';v.mkdir();gh('release','download',TAG,'--repo',REPO,'--pattern',out.name,'--dir',str(v));assert sha(v/out.name)==sha(out)
 # Private isolated branch, small QA summary available without release asset download.
 parent=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
 try:call('POST','/git/refs',{'ref':'refs/heads/'+TARGET,'sha':parent})
 except Exception:parent=call('GET','/git/ref/heads/'+TARGET)['object']['sha']
 compact={k:v for k,v in report.items() if k!='results'};compact['private_release_tag']=TAG;compact['full_report_sha256']=sha(out)
 files={DEST+'local_connector_summary.json':js(compact)}
 elems=[]
 for path,b in files.items():
  digest=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
  obj=call('POST','/git/blobs',{'content':base64.b64encode(b).decode(),'encoding':'base64'});assert obj['sha']==digest
  elems.append(dict(path=path,mode='100644',type='blob',sha=obj['sha']))
 tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+parent)['tree']['sha'],'tree':elems})['sha']
 commit=call('POST','/git/commits',{'message':'MN-SIG R3 local links: private candidate audit only; no canonical changes','tree':tree,'parents':[parent]})['sha']
 call('PATCH','/git/refs/heads/'+TARGET,{'sha':commit,'force':False})
 assert call('GET','/git/ref/heads/'+TARGET)['object']['sha']==commit
 log('Private local-connector QA verified; point 6 held')
if __name__=='__main__':main()

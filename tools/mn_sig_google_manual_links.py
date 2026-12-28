#!/usr/bin/env python3
"""Build a privately preserved set of manual Google Maps direction links using only own model inputs.
No Google requests, scraping, API key, Google-derived data, calibration or canonical modifications.
"""
import json, io, pathlib, os, zipfile, urllib.parse
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from pyproj import Transformer
import mn_sig_stabilization_r5 as r5
import mn_sig_stabilization_r4 as r4
import mn_sig_origin_road_audit as r2
from mn_f68_cos2025_refresh import call,sha,js,REPO,BRANCH,RUN,CODE
r4.TARGET='mn-sig-origin-road-audit-google-check-20261228'
r4.DEST='statistics/assessments/accessibility-origin-audit/20261228/Google_manual/'
# Bounded diagnostic selection spans each uncertainty mechanism; no population microdata.
CASES=[
 ('04060900134','CSP','COS_WEIGHTED',None,'local road connection; 11 people'),
 ('04060900134','EMERGENCY','COS_WEIGHTED',None,'local road connection; 11 people'),
 ('04040800168','CSP','ORIGINAL_CENTROID_OR_INTERIOR','COS_WEIGHTED','regression near 1 km threshold'),
 ('17121900129','CSP','ORIGINAL_CENTROID_OR_INTERIOR','COS_WEIGHTED','regression near 1 km threshold'),
 ('04102300210','CSP','ORIGINAL_CENTROID_OR_INTERIOR','COS_WEIGHTED','regression; seven people'),
 ('04024400111','CSP','OSM_EXPLICIT_RESIDENTIAL','COS_WEIGHTED','explicit residential recovery; 12 people'),
 ('04040400102','CSP','COS_WEIGHTED','OSM_GENERIC_UNCLASSIFIED','generic building candidate; nine people'),
 ('17050200118','CSP','COS_WEIGHTED','OSM_GENERIC_UNCLASSIFIED','generic building candidate; six people'),
 ('04091300102','CSP','COS_WEIGHTED',None,'conditional road without confirmed access'),
 ('04073400115','CSP','COS_WEIGHTED','COSC_ARTIFICIALISED_ONLY','conditional driveway and exploratory surface'),
 ('09141500119','CSP','COS_WEIGHTED',None,'remaining excluded; eight people'),
 ('17061900118','CSP','COS_WEIGHTED',None,'remaining excluded; longest tested minimum connector'),
 ('17020800101','CSP','COS_WEIGHTED',None,'remaining excluded; long tested minimum connector'),
 ('04120300111','CSP','COS_WEIGHTED','COSC_ARTIFICIALISED_ONLY','exploratory surface close to network')
]
def link(a,b):
 return 'https://www.google.com/maps/dir/?'+urllib.parse.urlencode(dict(api=1,origin=f'{a[0]:.7f},{a[1]:.7f}',destination=f'{b[0]:.7f},{b[1]:.7f}',travelmode='driving'))
def main():
 assert call('GET','')['private'] is True
 a=r5.asset(r5.R4TAG,'R4_full_case_QA.json','3724aa8d00d1ddfddf4815f2b71f1edd40423d3026214323fe78dd903c0d2183')
 full=json.loads(a.read_bytes())
 r5p=r5.asset('mn-sig-stabilization-r5-52299390704','R5_stabilization_gate.json','733077fe80b85c0ed2eb889e63f364c28fe84acb5dc0bd6b25920fb42448f69e')
 gate=json.loads(r5p.read_bytes());assert gate['no_control_regression']
 w=r5.asset('mn-f18-speed-profiles-v1-50439934757','F18-graph-speed-weights.npz','1f3ee19b19f6350eacff2d6901fab21f197ea49b0a3fc647d6e9a4898cf9e079')
 z=np.load(w);ids=z['osm_node_ids'];n=len(ids);assert n==5171924
 G=csr_matrix((z['seconds_A'],z['indices'],z['indptr']),shape=(n,n));rev=G.T.tocsr()
 tf=Transformer.from_crs(4326,3763,always_xy=True);tll=Transformer.from_crs(3763,4326,always_xy=True)
 x,y=tf.transform(z['longitude'],z['latitude']);coords=np.c_[x,y];tree=cKDTree(coords)
 def ll(p):
  lon,lat=tll.transform(float(p[0]),float(p[1]));return [lat,lon]
 raw=r2.raw(r2.BASE_PATH+'facility_snap_QA.csv.gz',r2.BASE);assert __import__('hashlib').sha256(raw).hexdigest()=='17da1176ad95373dbc40e33523a27b96ce9043c5bcd673fe92daa0e90c2c9f5b'
 f=pd.read_csv(io.BytesIO(raw),compression='gzip',dtype={'id':str})
 selected={x['bgri2021']:x for x in full['selected_cases']};ledger={x['bgri2021']:x for x in gate['cases']}
 packet=[]
 for svc in ('CSP','EMERGENCY'):
  ff=f[(f.service==svc)&(f.snap_status=='INCLUDED')].sort_values(['destination_connector_seconds','id']).drop_duplicates('snap_graph_vertex').sort_values('snap_graph_vertex').reset_index(drop=True)
  ti=ff.snap_graph_vertex.to_numpy(np.int32);tc=np.maximum(ff.destination_connector_seconds.to_numpy(float),1e-6)
  aug=csr_matrix((np.concatenate([rev.data.astype(float),tc]),np.concatenate([rev.indices,ti]),np.append(rev.indptr,rev.nnz+len(ti)).astype(np.int32)),shape=(n+1,n+1))
  ds,pred=dijkstra(aug,directed=True,indices=n,return_predecessors=True)
  def node_to_target(idx):
   ix=int(idx);j=0
   while int(pred[ix])!=n:
    ix=int(pred[ix]);j+=1;assert ix>=0 and j<100000
   k=int(np.searchsorted(ti,ix));assert ti[k]==ix
   return k
  for bid,s,primary,alt,reason in CASES:
   if s!=svc:continue
   case=selected[bid];c=ledger[bid];ev=full['origin_evidence'][bid];pr=np.array([ev[primary]['xy']])
   dm,idx,t=r5.snaps(pr,tree,coords,ds[:n]);idx=int(idx[0])
   local=bool(case['proposed'] and case['proposed']['tier']=='A_DOCUMENTED_LOCAL' and case['proposed']['origin']==primary)
   anchor=int(case['proposed']['anchor_baseline_index']) if local else idx;k=node_to_target(anchor);dest=ff.iloc[k]
   goal=[float(dest.lat),float(dest.lon)]
   main={'case_id':bid,'municipality':c['municipality'],'population':c['population'],'disposition':c['disposition'],'reason':reason,'service':svc,'origin_type':primary,'origin_lat_lon':ll(pr[0]),'destination_lat_lon':goal,'destination_id':str(dest.id),'origin_vertex_snap_m':float(dm[0]),'destination_snap_m':float(dest.snap_distance_m),'model_A_minutes':float(t[0]/60) if not local else None,'model_status':'QUALIFIED_BASELINE' if dm[0]<=1000 and not local else 'NO_DATA_UNQUALIFIED_CONNECTOR' if not local else 'UNQUALIFIED_LOCAL_EXTENSION_SPEED_SENSITIVITY','google_maps_link':link(ll(pr[0]),goal)}
   if local:
    v=gate['selected_cross_network_QA'][bid][svc+'|A']
    main['model_local_extension_minutes_at_10_20_kmh']=v['local_path_minutes_10_20']
    main['anchor_lat_lon']=ll(coords[anchor]);main['local_connection_google_maps_link']=link(ll(pr[0]),main['anchor_lat_lon'])
   packet.append(main)
   if alt:
    pp=np.array([ev[alt]['xy']]);ad,ai,_=r5.snaps(pp,tree,coords,ds[:n]);ix=int(ai[0])
    # Restrict the alternative to the identical registered destination.
    td=dijkstra(rev,directed=True,indices=int(ti[k]))[ix]
    vv=float((td+tc[k]+ad[0]*.18)/60) if np.isfinite(td) else None
    packet.append({**{x:main[x] for x in ('case_id','municipality','population','disposition','reason','service','destination_lat_lon','destination_id','destination_snap_m')},'origin_type':alt,'origin_lat_lon':ll(pp[0]),'origin_vertex_snap_m':float(ad[0]),'model_A_minutes':vv,'model_status':'EXPLORATORY_ORIGIN_OR_CONNECTOR' if alt.startswith(('COSC','OSM_GENERIC')) or ad[0]>1000 else 'ALTERNATIVE_ORIGIN_DIAGNOSTIC','google_maps_link':link(ll(pp[0]),goal)})
  del aug,ds,pred
 # Order like priority specification: primary before alternative.
 order={(x[0],x[1]):i for i,x in enumerate(CASES)}
 packet.sort(key=lambda x:order[x['case_id'],x['service']])
 q={'state':'MANUAL_GOOGLE_MAPS_LINKS_READY_NO_GOOGLE_DATA_ACQUIRED','run_id':RUN,'code_commit':CODE,'source_R4_sha256':sha(a),'source_R5_sha256':sha(r5p),'case_count':len(set(x['case_id'] for x in packet)),'directions_link_count':len(packet)+sum('local_connection_google_maps_link' in x for x in packet),'queries':packet,'limitations':['Google Maps route links use exact own model origin and registered facility coordinates; no service query has occurred.','NO_DATA cases retain hypothetical connector times only as diagnostics, not qualified baseline estimates.','Google Maps may snap the starting point to a different road, or choose another route. A returned route is not independent proof of dwelling occupancy or public motor access.','No Google Maps content copied to GitHub; manual inspection only. No canonical update.'],'point_6':'HOLD_FOR_TARGETED_MANUAL_CHECK'}
 r4.register({'manual_google_maps_route_links.json':js(q)})
 print('Manual comparison route links prepared privately; no Google requests or billing.',flush=True)
if __name__=='__main__':main()

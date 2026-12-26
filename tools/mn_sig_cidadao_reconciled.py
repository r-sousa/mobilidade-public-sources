#!/usr/bin/env python3
"""F239 Citizen services internal accessibility: same F18/BGRI model as urgency, no OSM facility POIs."""
import os,json,hashlib,pathlib,zipfile,urllib.error,gc,re,unicodedata,collections
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.spatial import cKDTree
from pyproj import Transformer
from shapely import make_valid
from shapely.geometry import shape,Point
from shapely.strtree import STRtree
import mn_sig_bgri_scenarios as b
from mn_sig_edu23 import route_one
from mn_f68_cos2025_refresh import call,gh,sha,js,contents,DATE,REPO,BRANCH,TOKEN,RUN,CODE
ROOT='statistics/derived/service-accessibility/20261226/cidadao-v1.1.1'
PIN='74167347983c48c300cc3dacdc6913e9e0ef3099'
F239_PIN='cd23bb0928d32c0be644024036a4901a0b1c8244'
SOURCE='statistics/source-sets/F239/20261125/arte_facility_qa.csv.gz'
F239_SHA='513048aea5c56d037966c137499e40bbe74964a624d362bff34a5e373f1f668c'
CAOP_SHA='892c5d7ea10d5d488c21223f74e6b98377d52ae4c6255baca21673e6b0064d38'
TAG='mn-sig-cidadao-v111-'+RUN
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-cidadao';P.mkdir(exist_ok=True)
OUT=P/'products';OUT.mkdir(exist_ok=True)
SERVICES=['CIDADAO_ALL','LOJA_CIDADAO','ESPACO_CIDADAO','CIDADAO_NORTE_ONLY']
SCENARIOS=b.SCENARIOS;AGES=b.AGES;BANDS=b.BANDS;BREAKS=b.BREAKS;SCOPES=b.SCOPES
def log(s):print(s,flush=True)
def save(d,name):
 p=OUT/name;p.parent.mkdir(exist_ok=True,parents=True);d.to_csv(p,index=False,compression={'method':'gzip','mtime':0} if str(p).endswith('.gz') else None,na_rep='',float_format='%.8f');return p
def write(name,obj):
 p=OUT/name;p.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n');return p
def norm(x):return re.sub(r'[^a-z0-9]','',unicodedata.normalize('NFKD',str(x)).encode('ascii','ignore').decode().lower())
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
 f=b.raw(SOURCE,F239_PIN);assert hashlib.sha256(f).hexdigest()==F239_SHA
 facilities=b.readcsv(f,dtype={'facility_key':str,'declared_norte_code':str});assert len(facilities)==1272 and facilities.facility_key.is_unique
 assert set(facilities.source_date)=={'2026-11-25'}
 assert int(facilities.routing_candidate_norte.astype(str).str.lower().eq('true').sum())==455
 w=json.loads(b.raw(b.WEIGHT_RECEIPT,PIN));assert w['baseline_graph_sha256']==b.GRAPH_SHA and w['baseline_exact_array_identity']
 wa=next(x for x in w['assets'] if x['name']=='F18-graph-speed-weights.npz');assert wa['sha256']==b.WEIGHT_SHA
 path=b.get_release(b.WEIGHT_TAG,wa['name'],wa)
 olda=next(x for x in old['assets'] if x['path']=='facility_snap_QA.csv.gz')
 snap=b.readcsv(b.verified(b.OLD+'/'+olda['path'],b.OLD_COMMIT,olda),dtype={'id':str})
 em=snap[(snap.service=='EMERGENCY')&(snap.snap_status=='INCLUDED')].sort_values(['destination_connector_seconds','id']).drop_duplicates('snap_graph_vertex').sort_values('snap_graph_vertex')
 assert len(em)==56
 control=(em.snap_graph_vertex.to_numpy(np.int32),np.maximum(em.destination_connector_seconds.to_numpy(float),1e-6),em.id.to_numpy())
 log('Pinned BGRI origins, F239 2026 edition, urgency control and F18 weight archive verified.')
 return d,facilities,path,control
def screen(f,d):
 # Exact DGT mainland municipality geometries. Infer the producer name field only by
 # validating its values against the independent pinned 86-municipality crosswalk.
 path=b.get_release('mn-src-f66-739d9b5aa830c8e6d9d8','features.geojson',{'bytes':45964257,'sha256':CAOP_SHA})
 fs=json.loads(path.read_bytes())['features'];assert len(fs)==278
 exp={str(c):norm(g.municipality_name.iloc[0]) for c,g in d.groupby('municipality_code')}
 codes=[str(x['properties']['dico']).zfill(4) for x in fs];assert len(set(codes))==278
 props=[x['properties'] for x in fs]
 scores={k:sum(c in exp and norm(p.get(k,''))==exp[c] for c,p in zip(codes,props)) for k in props[0]}
 namefield=max(scores,key=scores.get);assert scores[namefield]>=80,(namefield,scores)
 log('CAOP municipality name field '+namefield+' matches '+str(scores[namefield])+' of 86 BGRI municipalities.')
 byname=collections.defaultdict(set)
 for c,p in zip(codes,props):byname[norm(p[namefield])].add(c)
 for c,n in exp.items():byname[n].add(c)
 geom=[make_valid(shape(x['geometry'])) for x in fs];tree=STRtree(geom);norte=set(exp)
 f=f.copy()
 f['id']=f.facility_key;f['lon']=pd.to_numeric(f.longitude,errors='coerce');f['lat']=pd.to_numeric(f.latitude,errors='coerce')
 f['published_open_bool']=f.declared_open.astype(str).str.lower().eq('true')
 out=[]
 for r in f.itertuples():
  declared=byname.get(norm(r.declared_municipality),set());ncode=str(r.declared_norte_code)
  # Official source QA already supplies the Norte code; use it as consistent independent crosswalk.
  if ncode in norte:
   assert not declared or ncode in declared,(r.id,r.declared_municipality,ncode)
   declared={ncode}
  valid=np.isfinite(r.lat) and np.isfinite(r.lon) and -90<=r.lat<=90 and -180<=r.lon<=180
  matches={codes[int(i)] for i in tree.query(Point(r.lon,r.lat),predicate='covered_by')} if valid else set()
  declaredmatch=declared&matches
  actual=next(iter(declaredmatch)) if len(declaredmatch)==1 and len(declared)==1 else ''
  status='NOT_PUBLISHED_OPEN' if not r.published_open_bool else 'MISSING_OR_INVALID' if not valid else 'DECLARED_MUNICIPALITY_UNRESOLVED' if len(declared)!=1 else 'CAOP_COORDINATE_MISMATCH' if not actual else 'CAOP_MATCH_OPEN'
  out.append((actual,';'.join(sorted(declared)),';'.join(sorted(matches)),status,actual in norte))
 f[['validated_municipality_code','declared_candidate_codes','actual_caop_codes','validation_status','is_norte']]=pd.DataFrame(out,index=f.index)
 f['is_norte']=f.is_norte.astype(bool)
 f['in_graph_bbox']=f.lon.between(-9.8,-6.0)&f.lat.between(38.9,42.3)
 f['routing_candidate']=f.validation_status.eq('CAOP_MATCH_OPEN') & f.in_graph_bbox
 q=f[f.routing_candidate]
 assert len(q)>0 and q.id.is_unique and q.is_norte.sum()>=400
 assert (q.published_open_bool & q.in_graph_bbox & q.validation_status.eq('CAOP_MATCH_OPEN')).all()
 counts=f.groupby(['facility_type','validation_status'],dropna=False).size().reset_index(name='rows')
 metrics={'national_input_rows':len(f),'national_published_open':int(f.published_open_bool.sum()),'prior_F239_norte_candidate_rows':455,'CAOP_name_field':namefield,'CAOP_norte_name_matches':scores[namefield],'CAOP_open_matched_national':int(f.validation_status.eq('CAOP_MATCH_OPEN').sum()),'graph_bbox_CAOP_matched_candidate_rows':len(q),'graph_bbox_norte_rows':int(q.is_norte.sum()),'graph_bbox_adjacent_rows':int((~q.is_norte).sum()),'graph_bbox_distinct_coordinates':len(q[['lon','lat']].drop_duplicates()),'by_source_type_status':counts.to_dict('records'),'source_edition':'2026-11-25','no_imputation':True}
 save(f[['id','facility_type','declared_municipality','declared_norte_code','published_status','published_open_bool','lat','lon','geographic_qa','validation_status','validated_municipality_code','declared_candidate_codes','actual_caop_codes','is_norte','in_graph_bbox','routing_candidate','source_date']],'facility_geographic_QA.csv.gz')
 log('F239 routing eligibility '+json.dumps(metrics,ensure_ascii=False))
 return q,metrics
def targets(f,tree,tf,svc):
 q=f.copy()
 if svc=='LOJA_CIDADAO':q=q[q.facility_type=='LOJA'].copy()
 elif svc=='ESPACO_CIDADAO':q=q[q.facility_type=='ESPACO'].copy()
 elif svc=='CIDADAO_NORTE_ONLY':q=q[q.is_norte].copy()
 assert q.id.is_unique and len(q)>0
 xx,yy=tf.transform(q.lon.to_numpy(),q.lat.to_numpy());dist,idx=tree.query(np.column_stack([xx,yy]),workers=2)
 q['snap_distance_m']=dist;q['snap_graph_vertex']=idx;q['snap_status']=np.where(dist<=500,'INCLUDED','SNAP_GT_500M')
 q['destination_connector_seconds']=q.snap_distance_m*.18;q['service']=svc
 incl=q[q.snap_status=='INCLUDED'].sort_values(['destination_connector_seconds','id']).drop_duplicates('snap_graph_vertex').sort_values('snap_graph_vertex')
 ti=incl.snap_graph_vertex.to_numpy(np.int32);ts=np.maximum(incl.destination_connector_seconds.to_numpy(float),1e-6);assert len(ti)>0
 return (ti,ts,incl.id.to_numpy()), q[['service','id','facility_type','lat','lon','validated_municipality_code','is_norte','snap_distance_m','snap_graph_vertex','destination_connector_seconds','snap_status']]
# Reconciliation evidence remains private in the F239 discovery branch.
import time,copy,base64
EVIDENCE_BRANCH='mn-arte-reconciliation-20261226'
EVIDENCE_ROOT='statistics/source-sets/F239/20261226'
REVISION='2026-12-26'
FACILITY_LABEL='F239 ARTE 2026-11-25 + official geographic and opening reconciliation 2026-12-26'
def fetch_evidence():
    # Allow separate official-source probes to finish without requiring an operator.
    deadline=time.monotonic()+360
    while True:
        head=call('GET','/git/ref/heads/'+EVIDENCE_BRANCH)['object']['sha']
        try:
            b.raw(EVIDENCE_ROOT+'/evidence/legacy_2023_receipt.json',head)
            b.raw(EVIDENCE_ROOT+'/evidence/carreira_and_colocation_receipt.json',head)
            break
        except urllib.error.HTTPError as ex:
            if ex.code!=404:raise
            if time.monotonic()>deadline:break
            time.sleep(20)
    def read(rel,default=None):
        try:return json.loads(b.raw(EVIDENCE_ROOT+'/'+rel,head))
        except urllib.error.HTTPError as ex:
            if ex.code==404:return default
            raise
    manual=read('manual_evidence.json');supp=read('supplement.json')
    assert manual and supp
    assert any(e['facility_key']=='ARTE-ESPACO-0202' and e['method']=='OFFICIAL_PARISH_SERVICE_PAGE_MAP_POINT' for e in supp)
    assert any(e['facility_key']=='ARTE-ESPACO-0133' and e['method']=='OFFICIAL_SERVICE_COLOCATED_ADDRESS_SECONDARY_POINT' for e in supp)
    assert any(e['facility_key']=='ARTE-LOJA-0038' and e['lon']==-8.28311 for e in supp)
    scan=read('evidence/municipality_scan.json',[]);pages=read('evidence/exception_pages.json',[])
    return head,manual,supp,scan,pages,read('evidence/portal_deep_probe.json',[]),read('evidence/legacy_2023_receipt.json')
def reconcile(f,d):
    head,manual,supp,scan,pages,deep,legacy=fetch_evidence()
    baseline,baseqa=screen(f,d)
    assert len(baseline)==1015 and int(baseline.is_norte.sum())==456,(len(baseline),int(baseline.is_norte.sum()))
    raw=f.copy(); f=f.copy()
    f['revision_method']='UNALTERED_F239_SOURCE'
    f['revision_url']='';f['revision_date']='';f['revision_note']=''
    f['original_latitude']=f.latitude;f['original_longitude']=f.longitude;f['original_published_status']=f.published_status
    provenance={}
    def apply(e,method=None):
        key=e['facility_key']; mask=f.facility_key.eq(key);assert int(mask.sum())==1,key
        k=f.index[mask][0]
        if e.get('lat') is not None and e.get('lon') is not None:
            f.loc[k,'latitude']=e['lat'];f.loc[k,'longitude']=e['lon']
        if e.get('observed_closure'): f.loc[k,'published_status']='Encerrado por tempo indeterminado (gov.pt)';f.loc[k,'declared_open']=False
        if e.get('open'): f.loc[k,'published_status']='Aberto (comunicação oficial)';f.loc[k,'declared_open']=True
        if e.get('address'): f.loc[k,'address']=e['address']
        if e.get('name'): f.loc[k,'name']=e['name']
        f.loc[k,'revision_method']=method or e.get('method','OFFICIAL_DIRECTIONS_LINK')
        f.loc[k,'revision_url']=e['url'];f.loc[k,'revision_date']=REVISION
        f.loc[k,'revision_note']=e.get('evidence','Official page direction link; original edition retained.')
        provenance[key]=e
    for e in manual:
        # Keep prior outside-Norte facilities unchanged, but retain their identity evidence.
        k=e['facility_key'];ix=f.index[f.facility_key.eq(k)][0]
        if str(f.loc[ix,'declared_norte_code']) not in set(d.municipality_code):
            provenance[k]=e; f.loc[ix,'revision_method']='FALSE_POSITIVE_NORTE_COORDINATE_EXCLUDED'
            f.loc[ix,'revision_url']=e['url'];f.loc[ix,'revision_date']=REVISION
            continue
        apply(e)
    for e in supp:
        if e.get('source_ref'):
            r=f.loc[f.facility_key.eq(e['source_ref'])].iloc[0].copy()
            r['facility_key']=e['facility_key'];r['facility_type']=e['facility_type'];r['source_row']=None;r['source_sheet']='Official ARTE opening supplement';r['source_date']=e['date']
            r['original_latitude']=np.nan;r['original_longitude']=np.nan;r['original_published_status']='NOT_IN_2026_11_25_EDITION'
            r['name']=e['name']
            f=pd.concat([f,pd.DataFrame([r])],ignore_index=True)
        apply(e)
    # The current gov.pt directions point replaces the original planned point.
    # A new integrated Espaço is known; previous separately-listed municipal point is not
    # asserted closed. This is potential-accessibility modelling, not live service availability.
    q,metrics=screen(f,d)
    baseids=set(baseline.id);newids=set(q.id)
    prior_geo=pd.read_csv(OUT/'facility_geographic_QA.csv.gz',dtype={'id':str,'validated_municipality_code':str,'declared_norte_code':str})
    fm=f.merge(prior_geo[['id','validation_status','validated_municipality_code','actual_caop_codes','is_norte','routing_candidate']],left_on='facility_key',right_on='id',how='left',validate='one_to_one')
    assert fm.routing_candidate.notna().all()
    fm['included_baseline']=fm.facility_key.isin(baseids);fm['included_reconciled']=fm.facility_key.isin(newids)
    fm['change']=np.select([~fm.included_baseline&fm.included_reconciled,fm.included_baseline&~fm.included_reconciled, fm.revision_method.ne('UNALTERED_F239_SOURCE')&fm.included_reconciled],['ADMITTED','REMOVED','RECONCILED_EXISTING'],'UNCHANGED_OR_UNRESOLVED')
    cols=['facility_key','facility_type','name','declared_municipality','declared_norte_code','nuts3','original_latitude','original_longitude','latitude','longitude','original_published_status','published_status','revision_method','revision_url','revision_note','validation_status','validated_municipality_code','actual_caop_codes','included_baseline','included_reconciled','change']
    save(fm,'facility_reconciled_all.csv.gz')
    save(fm[fm.declared_norte_code.isin(set(d.municipality_code))][cols],'norte_facilities_reconciled.csv')
    exc=fm[fm.revision_method.ne('UNALTERED_F239_SOURCE')][cols]
    save(exc,'facility_reconciliation_log.csv')
    for k in sorted(provenance): assert k in set(fm.facility_key)
    assert len(newids-baseids)>=3,(len(newids-baseids),len(baseids-newids))
    # Count both service-point entries and unique physical coordinate pairs.
    rows=[]
    for code,g in d.groupby('municipality_code'):
        old=baseline[baseline.validated_municipality_code.eq(code)]
        new=q[q.validated_municipality_code.eq(code)]
        rows.append(dict(municipality_code=code,municipality_name=g.municipality_name.iloc[0],nuts3=g.nuts3_2024.iloc[0],lojas_before=int(old.facility_type.eq('LOJA').sum()),lojas_after=int(new.facility_type.eq('LOJA').sum()),espacos_before=int(old.facility_type.eq('ESPACO').sum()),espacos_after=int(new.facility_type.eq('ESPACO').sum()),entries_before=len(old),entries_after=len(new),coordinate_pairs_before=len(old[['lon','lat']].drop_duplicates()),coordinate_pairs_after=len(new[['lon','lat']].drop_duplicates())))
    save(pd.DataFrame(rows),'facility_inventory_comparison_municipal.csv')
    accepted=exc[exc.included_reconciled]
    unresolved=exc[~exc.included_reconciled]
    metrics.update(base_metrics=baseqa,source_revision=REVISION,official_evidence_ref=head,official_evidence_path=EVIDENCE_ROOT,source_identity_preserved=True,source_retrieval_scope='86 municipal entity endpoints probed; client-rendered listings exposed no facility links; no absence inferred. Primary inventory and current official individual pages, DGAL co-location, ARTE openings, parish service map and same-address secondary building coordinate reconciled. Historical 2023 directory checked for distinct facilities; candidate dispositions and geometry receipts in evidence branch.',municipal_entity_endpoints_checked=len(scan),municipal_entity_endpoints_verified=sum(bool(x.get('matched_url')) for x in scan),municipal_entity_facility_links=sum(len(x.get('official_facility_links',[])) for x in scan),exception_pages_verified=sum(x.get('status')==200 for x in pages),official_legacy_directory=legacy,legacy_used_as_current=False,admitted_keys=sorted(newids-baseids),removed_keys=sorted(baseids-newids),reviewed_admitted_keys=accepted.facility_key.tolist(),reviewed_not_admitted_keys=unresolved.facility_key.tolist(),closure_explicit_keys=exc[exc.published_status.astype(str).str.contains('tempo indeterminado')].facility_key.tolist(),lousada_position_qualification='Official gov.pt published directions on 21 December 2026 supersede planned F239 coordinates',old_lousada_espaco_status='Separate old directory record retained; not verified open after new Loja inauguration; counts not an independently verified unique establishment census',remaining_exceptions_not_imputed=True)
    write('facility_reconciliation_receipt.json',metrics)
    log('RECONCILIATION '+json.dumps({k:metrics[k] for k in ['source_revision','admitted_keys','removed_keys','reviewed_not_admitted_keys','graph_bbox_norte_rows','municipal_entity_endpoints_verified']},ensure_ascii=False))
    return q,metrics

# Add P10 to the identical original weighted estimator, with no interpolation.
_original_stats=b.stats
def stats_with_p10(v,w):
    out=_original_stats(v,w)
    if int(w.sum()):
        positive=w>0; vv=v[positive]; ww=w[positive]; idx=np.argsort(vv,kind='stable')
        out['p10_minutes']=float(vv[idx][np.searchsorted(np.cumsum(ww[idx]),.1*int(ww.sum()))]/60)
    else:out['p10_minutes']=None
    return out
b.stats=stats_with_p10

def main():
 assert TOKEN and call('GET','')['private'] is True
 d,f,path,control=load();f,sourceqa=reconcile(f,d);n=5171924
 with np.load(path) as z:
  indptr=z['indptr'];indices=z['indices'];weights=[z['seconds_'+s] for s in SCENARIOS]
  tf=Transformer.from_crs(4326,3763,always_xy=True);xx,yy=tf.transform(z['longitude'],z['latitude']);xy=np.column_stack([xx,yy]);del xx,yy
 assert len(xy)==n and len(indices)==10042542 and len(indptr)==n+1
 assert np.all(np.isfinite(weights[0])&np.isfinite(weights[1])&np.isfinite(weights[2])&(weights[0]>0)&(weights[0]<=weights[1])&(weights[1]<=weights[2]))
 tree=cKDTree(xy);orig=d[['easting_3763_m','northing_3763_m']].to_numpy();osnap,oi=tree.query(orig,workers=2);oi=oi.astype(np.int32)
 assert np.array_equal(oi,d.nearest_road_vertex.to_numpy()) and np.allclose(osnap,d.nearest_road_snap_m,atol=2e-6,rtol=0)
 sel={};targs=[];metrics=[];res={}
 for svc in SERVICES:
  sel[svc],t=targets(f,tree,tf,svc);targs.append(t)
 del tree
 control_result=None
 for sc,w in zip(SCENARIOS,weights):
  rev=csr_matrix((w,indices,indptr),shape=(n,n)).transpose().tocsr()
  if sc=='A':
   got,_=route_one(rev,xy,orig,oi,osnap,control)
   prev=d.emergency_candidate_seconds.to_numpy(float);err=float(np.max(np.abs(prev-got['candidate_seconds'])))
   assert err<=2e-6 and np.array_equal(got['time_class'],d.emergency_time_class.to_numpy()),err
   control_result={'status':'PASS','max_abs_seconds_difference':err,'class_identity':True};del got
  for s in SERVICES:
   v,q=route_one(rev,xy,orig,oi,osnap,sel[s])
   if sc!='A':
    prior=res['A' if sc=='B' else 'B',s]
    assert np.array_equal(v['origin_vertex'],prior['origin_vertex']) and np.array_equal(np.isfinite(v['seconds']),np.isfinite(prior['seconds']))
    assert np.all(v['candidate_seconds']>=prior['candidate_seconds']-1e-6)
   res[sc,s]=v;t=targs[SERVICES.index(s)];ok=np.isfinite(v['seconds'])
   metrics.append(dict(scenario=sc,service=s,input_destinations=len(t),included_destinations=int(t.snap_status.eq('INCLUDED').sum()),included_norte_destinations=int((t.snap_status.eq('INCLUDED')&t.is_norte).sum()),distinct_target_nodes=len(sel[s][0]),population_routed=int(d.population_2021[ok].sum()),population_no_data=int(d.population_2021[~ok].sum()),fallback_origin_cells=int(v['reachable_vertex_fallback'].sum()),**q))
   log('Route verified: '+sc+' / '+s)
  a=res[sc,'CIDADAO_ALL']
  for s in SERVICES[1:]:
   p=res[sc,s];shared=a['origin_vertex']==p['origin_vertex'];assert np.all(a['candidate_seconds'][shared]<=p['candidate_seconds'][shared]+1e-6)
  del rev;gc.collect()
 save(pd.concat(targs,ignore_index=True),'facility_snap_QA.csv.gz')
 summary=[];bands=[];cum=[];tails=[];trans=[]
 for sc in SCENARIOS:
  for s in SERVICES:
   v=res[sc,s]
   for scope in SCOPES:
    key='seconds' if scope==SCOPES[0] else 'candidate_seconds';a=res['A',s][key];t=v[key];bc=b.band(t)
    for level,code,name,ix in b.group_indices(d):
     tt=t[ix];aa=a[ix];valid=np.isfinite(tt);base=np.isfinite(aa);assert np.array_equal(valid,base)
     for age,col in AGES.items():
      ww=d[col].to_numpy(np.int64)[ix];pop=int(ww.sum());r=int(ww[valid].sum());no=pop-r
      h=dict(scenario=sc,service=s,facility_source=FACILITY_LABEL,model='F18_OSM_N1_CAR_'+sc,population_reference='INE BGRI 2021',scope=scope,level=level,geography_code=code,geography_name=name,age_group=age,population=pop,population_routed=r,population_no_data=no,subsections=len(ix),subsections_routed=int(valid.sum()),coverage_pct=100*r/pop if pop else None)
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
 assert len(a)==9120 and len(l)==72960 and len(c)==54720 and len(tail)==18240
 countcols=['population','population_routed','population_no_data']+['pop_'+x for x in BANDS]
 for k,g in a.groupby(['scenario','service','scope','age_group']):
  for col in countcols:assert g.loc[g.level=='NUTS2',col].sum()==g.loc[g.level=='NUTS3',col].sum()==g.loc[g.level=='MUNICIPIO',col].sum()
 aa=a.set_index(['scenario','service','scope','level','geography_code','age_group'])
 for col in countcols:
  z=aa[col].unstack('age_group');assert (z.TOTAL==z.AGE_0_14+z.AGE_15_64+z.AGE_65PLUS).all()
 for sc in SCENARIOS:
  for s in SERVICES:
   v=res[sc,s];part=d[b.BASECOLS].copy()
   for k,x in v.items():part[k]=x
   for code,ix in d.groupby('nuts3_2024').indices.items():save(part.iloc[ix],f'cells/{s}_{sc}_{code}.csv.gz')
 for s in SERVICES:
  for scope in SCOPES:
   key='seconds' if scope==SCOPES[0] else 'candidate_seconds'
   for first,last in [('A','B'),('A','C'),('B','C')]:
    lo=res[first,s][key];hi=res[last,s][key]
    for level,code,name,ix in b.group_indices(d):
     x=lo[ix];y=hi[ix];valid=np.isfinite(x)&np.isfinite(y)
     for age,col in AGES.items():
      w=d[col].to_numpy(np.int64)[ix]
      for th in (1800,3600):
       entered=valid&(x<=th)&(y>th);persist=valid&(x>th)&(y>th);ex=valid&(x>th)&(y<=th);assert not ex.any()
       trans.append(dict(service=s,scope=scope,scenario_from=first,scenario_to=last,level=level,geography_code=code,geography_name=name,age_group=age,threshold_minutes=int(th/60),population=int(w.sum()),population_newly_gt=int(w[entered].sum()),population_persist_gt=int(w[persist].sum()),population_exiting_gt=int(w[ex].sum()),population_no_data=int(w[~valid].sum())))
 assert len(trans)==18240
 for x,name in [(a,'territorial_summary.csv.gz'),(a[a.scope==SCOPES[0]],'territorial_summary_primary.csv.gz'),(l,'territorial_classes.csv.gz'),(c,'territorial_cumulative.csv.gz'),(tail,'territorial_tail_30_60.csv.gz'),(tail[tail.scope==SCOPES[0]],'territorial_tail_30_60_primary.csv.gz'),(pd.DataFrame(trans),'territorial_tail_transitions.csv.gz')]:save(x,name)
 for level,name in [('NUTS2','norte'),('NUTS3','nuts3')]:
  save(a[(a.level==level)&(a.scope==SCOPES[0])],name+'_summary_primary.csv');save(tail[(tail.level==level)&(tail.scope==SCOPES[0])],name+'_tail_30_60_primary.csv')
 for sc in SCENARIOS:
  for s in SERVICES:
   q=pd.concat([pd.read_csv(x,dtype={'bgri2021':str}) for x in sorted((OUT/'cells').glob(s+'_'+sc+'_*.csv.gz'))]).sort_values('bgri2021').reset_index(drop=True)
   assert len(q)==len(d) and np.array_equal(q.bgri2021,d.bgri2021) and np.array_equal(q.population_2021,d.population_2021)
   v=res[sc,s];assert np.array_equal(q.time_class,v['time_class']) and np.allclose(q.seconds,v['seconds'],atol=1e-7,rtol=0,equal_nan=True)
 qa={'status':'PASS_WITH_EXPLICIT_SOURCE_AND_MODEL_RESERVATIONS','control_EMERGENCY_A_reproduction':control_result,'routes':metrics,'source_F239_sha256':F239_SHA,'source_F66_sha256':CAOP_SHA,'source_F18_weights_sha256':b.WEIGHT_SHA,'source_eligibility':sourceqa,'inherited_BGRI_native_QA_pin':PIN,'origin_cells':69338,'summary_rows':len(a),'class_rows':len(l),'tail_rows':len(tail),'transition_rows':len(trans),'reconciliation':'PASS','serialized_row_check':'PASS','no_data_separate':True,'public_delivery_authorized':False}
 write('qa.json',qa)
 (OUT/'README.md').write_text('# MN-SIG-BGRI-N1-CIDADAO v1.1.1\n\nPrivate analytical product, ARTE F239 25/11/2026 plus official reconciliation through 26/12/2026; source edition preserved, incomplete current-directory coverage, exact geographic QA, precise F66 CAOP validation. Combined nearest Loja/Espaço in the same graph envelope as urgency; Loja and Espaço separately and combined Norte-only sensitivity. Same INE BGRI 2021/F67, F18 A/B/C, destination connector <=500m, origin <=1000m (all-snap sensitivity), connector 20km/h. Seven time classes and NO_DATA, 30 min principal reference, 60 min deep tail, P50/P90 and population-weighted worst decile. All age groups including 0–14 and 65+. No OSM-derived facility inventory; one qualified exact co-location geometry from an OSM post-office node and verified same address; original edition and supplementary operational evidence explicitly distinguished, no coordinate imputation. This is potential car accessibility, not assurance of actual hours, service availability, appointment or equivalent service menus across Loja and Espaço. No public delivery.\n')
 primary=a[(a.level=='NUTS2')&(a.scope==SCOPES[0])&(a.age_group=='TOTAL')].copy()
 primary['pop_LE30']=primary[['pop_LE5','pop_GT5_LE10','pop_GT10_LE15','pop_GT15_LE30']].sum(axis=1)
 primary['pct_LE30']=100*primary.pop_LE30/primary.population
 primary['pop_GT30']=primary[['pop_GT30_LE45','pop_GT45_LE60','pop_GT60']].sum(axis=1)
 log('REGIONAL_PRIMARY '+primary[['service','scenario','population','population_no_data','pop_LE30','pct_LE30','pop_GT30','mean_minutes','p50_minutes','p90_minutes','mean_worst_10pct_minutes']].to_json(orient='records'))
 publish(qa)
def publish(qa):
    # Build audited old/new comparison with exact previous release and unchanged resident denominator.
    previous='statistics/derived/service-accessibility/20261220/cidadao-v1.0.0'
    head=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
    old=json.loads(b.raw(previous+'/manifest.json',head))
    previous_current='statistics/derived/service-accessibility/20261226/cidadao-v1.1.0'
    old_current=json.loads(b.raw(previous_current+'/manifest.json',head));assert old_current['version']=='1.1.0'
    assert old['version']=='1.0.0'
    def add_counts(x):
        x=x.copy()
        x['pop_le30']=x[['pop_LE5','pop_GT5_LE10','pop_GT10_LE15','pop_GT15_LE30']].sum(axis=1)
        x['pct_le30']=100*x.pop_le30/x.population
        return x
    frames=[]
    for name in ['norte_summary_primary.csv','nuts3_summary_primary.csv']:
        oldf=add_counts(b.readcsv(b.verified(previous+'/'+name,head,next(x for x in old['file_manifest'] if x['path']==name)),dtype={'geography_code':str}))
        newf=add_counts(pd.read_csv(OUT/name,dtype={'geography_code':str}))
        keys=['scenario','service','scope','level','geography_code','geography_name','age_group']
        vals=['population','population_routed','population_no_data','pop_le30','pct_le30','p50_minutes','p90_minutes']
        comp=oldf[keys+vals].merge(newf[keys+vals],on=keys,suffixes=('_before','_after'),validate='one_to_one')
        assert len(comp)==len(oldf)==len(newf) and (comp.population_before==comp.population_after).all()
        comp['pop_le30_delta']=comp.pop_le30_after-comp.pop_le30_before;comp['pct_le30_delta_pp']=comp.pct_le30_after-comp.pct_le30_before
        comp['p50_delta_minutes']=comp.p50_minutes_after-comp.p50_minutes_before
        frames.append(comp)
    comparison=pd.concat(frames,ignore_index=True)
    save(comparison,'accessibility_comparison_v1_v1_1_1.csv')
    core=pd.read_csv(OUT/'territorial_summary_primary.csv.gz',dtype={'geography_code':str})
    cum=pd.read_csv(OUT/'territorial_cumulative.csv.gz',dtype={'geography_code':str})
    core.insert(0,'population_geometry','subsection');core['nuts_vintage']=2024
    cum.insert(0,'population_geometry','subsection');cum['nuts_vintage']=2024
    cum=cum[(cum.scope==SCOPES[0])&cum.threshold_minutes.isin([15,30,60])]
    save(core,'cidadao-subsection-summary.csv.gz');save(cum,'cidadao-subsection-15-30-60.csv.gz')
    for service in SERVICES[:3]:
        subset=cum[(cum.scenario=='A')&(cum.service==service)&(cum.level=='NUTS3')&(cum.age_group=='TOTAL')&(cum.threshold_minutes==30)]
        assert len(subset)==8
        save(subset,f'cidadao-{service.lower()}-A-30min-nuts3.csv')
    quant=core[(core.scenario=='A')&(core.age_group=='TOTAL')][['population_geometry','scenario','service','scope','level','geography_code','geography_name','age_group','population','population_routed','population_no_data','p10_minutes','p50_minutes','p90_minutes','nuts_vintage']]
    assert len(quant)==380;save(quant,'cidadao-A-resident-weighted-p10-p50-p90.csv')
    qa['version_comparison_rows']=len(comparison);qa['reconciled_input_hash']=sha(OUT/'facility_reconciled_all.csv.gz')
    write('qa.json',qa)
    files=[f for f in OUT.rglob('*') if f.is_file()];zfiles=[]
    for name,members in [('cells',[f for f in files if f.parent.name=='cells']),('territorial',[f for f in files if f.parent==OUT])]:
        z=P/f'MN-SIG-CIDADAO-{name}.zip'
        with zipfile.ZipFile(z,'w',zipfile.ZIP_DEFLATED) as a:
            for f in sorted(members):a.write(f,f.relative_to(OUT))
        with zipfile.ZipFile(z) as a:assert a.testzip() is None
        zfiles.append(z)
    gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG-CIDADAO v1.1.1 — F239 geographic reconciliation','--notes','Private internal estimates, original official F239 edition preserved, verified geographic/operational reconciliation. No public redistribution.')
    rel=call('GET','/releases/tags/'+TAG);vr=P/'readback';vr.mkdir(exist_ok=True);records=[]
    for f in zfiles:
        gh('release','upload',TAG,str(f),'--repo',REPO)
        gh('release','download',TAG,'--repo',REPO,'--pattern',f.name,'--dir',str(vr));assert sha(vr/f.name)==sha(f)
        records.append(dict(name=f.name,bytes=f.stat().st_size,sha256=sha(f),readback='PASS'))
    m={'product_id':'MN-SIG-BGRI-N1-CIDADAO','version':'1.1.1','title':'Mobilidade Norte — acessibilidade rodoviária a Lojas e Espaços Cidadão, BGRI 2021, cenários A/B/C','previous_version':{'version':'1.1.0','manifest_path':previous_current+'/manifest.json','release_url':old_current['release_url']},'comparison_baseline':{'version':'1.0.0','manifest_path':previous+'/manifest.json'},'parent_product':'MN-SIG-BGRI-N1 v2.0.0','parent_pin':PIN,'source_set_ids':['F239','F67','F18','F68','F66','F207'],'source_reference':SOURCE,'source_sha256':F239_SHA,'facility_edition':'2026-11-25','facility_reconciliation_date':REVISION,'reconciled_source_reference':EVIDENCE_ROOT+'/reconciled-v1.1.1/facility_reconciled_all.csv.gz','reconciled_source_sha256':qa['reconciled_input_hash'],'principal_service':'CIDADAO_ALL','principal_threshold_minutes':30,'release_tag':TAG,'release_url':rel['html_url'],'release_assets':records,'file_manifest':[dict(path=str(f.relative_to(OUT)),bytes=f.stat().st_size,sha256=sha(f)) for f in sorted(files)],'qa':qa,'authority':'PRIVATE_ANALYTICAL_LAYER','evidence_class':'estimated','site_access':'private','public_delivery_authorized':False,'code_commit':CODE,'completed_at':DATE(),'canonical_observation_delta':0,'canonical_source_set_delta':0}
    mf=write('manifest.json',m);gh('release','upload',TAG,str(mf),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',mf.name,'--dir',str(vr));assert sha(vr/mf.name)==sha(mf)
    # Register only after full routing QA, hash readback and original denominator reconciliation.
    for attempt in range(5):
        h=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
        idx=json.loads(b.raw('statistics/derived/index.json',h));cat=json.loads(b.raw('statistics/catalogue-current.json',h))
        delivery=json.loads(b.raw('statistics/analytical-delivery/index.json',h));internal=json.loads(b.raw('statistics/internal-assessment/index.json',h))
        src=json.loads(b.raw('statistics/source-sets/F239/manifest.json',h))
        prior=next(x for x in idx['products'] if x['product_id']==m['product_id'])
        assert prior['version']=='1.1.0'
        new=prior|{'version':'1.1.1','manifest_path':ROOT+'/manifest.json','release_tag':TAG,'release_url':m['release_url'],'qa_state':qa['status'],'previous_version':m['previous_version']}
        idx['products']=[new if x['product_id']==m['product_id'] else x for x in idx['products']]
        cat['mn_sig_cidadao']=new|{'canonical_observation_delta':0,'canonical_source_set_delta':0,'summary_rows':qa['summary_rows']}
        def ga(path,p,qual,rows=None):
            v=dict(kind='git',label=p.name,path=path,ref=BRANCH,url='https://github.com/'+REPO+'/blob/'+BRANCH+'/'+path,bytes=p.stat().st_size,sha256=sha(p),role='qualified_internal_analytical_consumer',format='csv' if '.csv' in p.name else 'json',gzip=p.name.endswith('.gz'),preview='.csv' in p.name,qualification=qual)
            if rows is not None:v['rows']=rows
            return v
        qual='Official base edition plus targeted current official reconciliation; modelled accessibility, incomplete live-directory census; preserve residual geometry and relocation uncertainty; no publication.'
        previews=['norte_summary_primary.csv','nuts3_summary_primary.csv','accessibility_comparison_v1_v1_1_1.csv','facility_inventory_comparison_municipal.csv','cidadao-subsection-summary.csv.gz','cidadao-subsection-15-30-60.csv.gz','cidadao-cidadao_all-A-30min-nuts3.csv','cidadao-loja_cidadao-A-30min-nuts3.csv','cidadao-espaco_cidadao-A-30min-nuts3.csv','cidadao-A-resident-weighted-p10-p50-p90.csv']
        assets=[ga(ROOT+'/'+n,OUT/n,qual,len(pd.read_csv(OUT/n))) for n in previews]
        for z in records:assets.append(dict(kind='release',label=z['name'],tag=TAG,url=m['release_url'].replace('/tag/','/download/')+'/'+z['name'],bytes=z['bytes'],sha256=z['sha256'],format=None,gzip=False,preview=False,role='private_verified_analytical_archive',asset_id=None))
        assets.append(dict(kind='release_collection',label='Release privada · '+TAG,url=m['release_url'],preview=False))
        de=delivery['derived'][m['product_id']]
        de.update(version='1.1.1',manifest_path=ROOT+'/manifest.json',qualification=qual,assets=assets,previous_version=m['previous_version'])
        ir=internal['derived_records'][m['product_id']];ir.update(manifest_path=ROOT+'/manifest.json',asset_links=len(assets),qualification=qual)
        # Source identity unchanged; append a derived reconciliation overlay rather than replacing native bytes.
        sp=EVIDENCE_ROOT+'/reconciled-v1.1.1/'
        sf=['facility_reconciled_all.csv.gz','norte_facilities_reconciled.csv','facility_reconciliation_log.csv','facility_inventory_comparison_municipal.csv','facility_reconciliation_receipt.json']
        src['geographic_reconciliation_20261226_v1_1_0']=src['geographic_reconciliation_20261226']
        src['geographic_reconciliation_20261226']={'status':'AVAILABLE_INTERNAL_QUALIFIED_WITH_EXPLICIT_RESIDUALS','source_edition':'2026-11-25','revision_date':REVISION,'evidence_ref':qa['source_eligibility']['official_evidence_ref'],'evidence_branch':EVIDENCE_BRANCH,'derived_assets':[dict(path=sp+n,bytes=(OUT/n).stat().st_size,sha256=sha(OUT/n)) for n in sf],'product_manifest':ROOT+'/manifest.json','scope':qual,'native_edition_unchanged':True}
        src['project_reuse']['geographic_reconciliation_path']=sp+'norte_facilities_reconciled.csv'
        dd=delivery['sources']['F239'];dd['assets'] += [ga(sp+n,OUT/n,qual) for n in sf];dd['qualification']='Original F239 inventory retained; reconciled territorial inventory and exact facility change ledger available.'
        internal['source_records']['F239']['consumer_paths_found'] += [sp+n for n in sf]
        # Refresh the downstream subsection consumer while retaining the previous section-level age product
        # explicitly labelled as old network. Attendance figures are unchanged.
        cid='MN-DIG-CONSUMER-CITIZEN';child=delivery['derived'][cid]; child_old=child['manifest_path']
        cm=json.loads(b.raw(child_old,h));croot='statistics/derived/digital-territorial-consumers/20261226/citizen-v1.1.1'
        updates={n:ga(ROOT+'/'+n,OUT/n,qual,len(pd.read_csv(OUT/n))) for n in previews if n.startswith('cidadao-')}
        child['assets']=[updates.get(x['label'],x|{'qualification':(x.get('qualification') or '')+' | Previous 25 November facility network; not recalculated at statistical-section level.'} if x['label'].startswith('cidadao-section-') else x) for x in child['assets']]
        child.update(version='1.1.1',manifest_path=croot+'/manifest.json',qualification=qual+' Subsection results updated; section age results remain explicitly historical pending separate re-route.',previous_version={'version':'1.1.0','manifest_path':child_old})
        cm.update(version='1.1.1',manifest_path=croot+'/manifest.json',previous_version={'version':'1.1.0','manifest_path':child_old},subsection_accessibility_manifest=ROOT+'/manifest.json',section_accessibility_version='2026-11-25 facility network, historical retained',current_assets=child['assets'],qualification=child['qualification'])
        for e in idx['products']:
            if e['product_id']==cid:e.update(version='1.1.1',manifest_path=croot+'/manifest.json',previous_version=child['previous_version'])
        internal['derived_records'][cid].update(manifest_path=croot+'/manifest.json',qualification=child['qualification'])
        delivery['as_of']=REVISION;delivery['arte_geographic_reconciliation']={'manifest_path':ROOT+'/manifest.json','source_reconciliation':sp+'facility_reconciliation_receipt.json','canonical_observation_delta':0,'publication_delta':0}
        f={'statistics/derived/index.json':js(idx),'statistics/catalogue-current.json':js(cat),'statistics/analytical-delivery/index.json':js(delivery),'statistics/internal-assessment/index.json':js(internal),'statistics/source-sets/F239/manifest.json':js(src),croot+'/manifest.json':js(cm)}
        for name in set(['manifest.json','qa.json','README.md','norte_summary_primary.csv','norte_tail_30_60_primary.csv','nuts3_summary_primary.csv','nuts3_tail_30_60_primary.csv']+previews):f[ROOT+'/'+name]=(OUT/name).read_bytes()
        for name in sf:f[sp+name]=(OUT/name).read_bytes()
        elems=[]
        for p,bb in f.items():
            oid=call('POST','/git/blobs',{'content':base64.b64encode(bb).decode(),'encoding':'base64'})['sha'];assert oid==hashlib.sha1(b'blob '+str(len(bb)).encode()+b'\0'+bb).hexdigest();elems.append(dict(path=p,mode='100644',type='blob',sha=oid))
        tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+h)['tree']['sha'],'tree':elems})['sha']
        comm=call('POST','/git/commits',{'message':'MN: register F239 reconciled facility inventory and rerouted BGRI accessibility v1.1.1','tree':tree,'parents':[h]})['sha']
        try:call('PATCH','/git/refs/heads/'+BRANCH,{'sha':comm,'force':False})
        except urllib.error.HTTPError as ex:
            if ex.code not in (409,422):raise
            continue
        for e in elems:assert call('GET','/contents/'+e['path']+'?ref='+comm)['sha']==e['sha']
        log('PRIVATE_CATALOGUE_REGISTERED '+comm)
        log('NUTS3_DELTA '+comparison[(comparison.scenario=='A')&(comparison.age_group=='TOTAL')][['service','geography_code','pct_le30_before','pct_le30_after','pop_le30_delta']].to_json(orient='records'))
        return
    raise RuntimeError('Private catalogue contention, verified release preserved')
if __name__=='__main__':main()

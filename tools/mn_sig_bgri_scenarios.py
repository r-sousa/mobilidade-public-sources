#!/usr/bin/env python3
"""MN-SIG-BGRI-N1 v2: fixed origin/facility locations and three validated F18 weights.
No public data output, no new source acquisition, no 2023 or OSM POI destinations.
"""
import base64, hashlib, io, json, math, os, pathlib, sqlite3, zipfile, shutil, urllib.error
from collections import defaultdict
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from mn_f68_cos2025_refresh import call, gh, sha, js, contents, DATE, REPO, BRANCH, TOKEN, RUN, CODE
ROOT='statistics/derived/service-accessibility/20261219/bgri2021-n1-v2.0'
OLD='statistics/derived/service-accessibility/20261218/bgri2021-n1-v1.0'
OLD_COMMIT='104bd8e914a76327005d7b487829e4453191beae'
WEIGHT_RECEIPT='statistics/derived/road-speed-profiles/v1.0/receipt.json'
WEIGHT_TAG='mn-f18-speed-profiles-v1-50439934757'
BGRI_TAG='mn-src-f67-03b729e73f0adf411f89'
F67_SHA='3eb49fb9e262e9d6ccb4b493811b7e21e2bbb31b0afe1431851ddd459ad7f171'
GRAPH_SHA='13ac773f62630ab7c2e14adcd779cae6727214d229574f528cd5a8f5f5268643'
WEIGHT_SHA='1f3ee19b19f6350eacff2d6901fab21f197ea49b0a3fc647d6e9a4898cf9e079'
TAG='mn-sig-bgri-n1-v2-'+RUN
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-bgri-scenarios';P.mkdir(exist_ok=True)
OUT=P/'products';OUT.mkdir(exist_ok=True)
BREAKS=np.array([300,600,900,1800,2700,3600])
BANDS=['LE5','GT5_LE10','GT10_LE15','GT15_LE30','GT30_LE45','GT45_LE60','GT60','NO_DATA']
SERVICES=['CSP','SCHOOLS','EMERGENCY','EMERGENCY_ALL_FLAGGED_SENSITIVITY']
SCENARIOS=['A','B','C']
AGES={'TOTAL':'population_2021','AGE_0_14':'population_0_14','AGE_65PLUS':'population_65plus','AGE_15_64':'population_15_64'}
IDCOLS=['bgri2021','municipality_code','native_nuts3_2021','nuts3_2024']
BASECOLS=IDCOLS+['municipality_name','nuts3_name','population_2021','population_0_14','population_65plus','population_15_64','easting_3763_m','northing_3763_m','origin_point_method','nearest_road_vertex','nearest_road_snap_m']
SCOPES=['PRIMARY_SNAP_LE1000M','SENSITIVITY_ALL_CANDIDATE_SNAPS']
def log(msg):print(msg,flush=True)
def raw(path,ref):
    m=call('GET','/contents/'+path+'?ref='+ref)
    b=m if m.get('encoding')=='base64' else call('GET','/git/blobs/'+m['sha'])
    return base64.b64decode(b['content'])
def verified(path,ref,expect):
    b=raw(path,ref);assert len(b)==expect['bytes'] and hashlib.sha256(b).hexdigest()==expect['sha256'],path
    return b
def readcsv(b,**kw):
    return pd.read_csv(io.BytesIO(b),compression='gzip' if b[:2]==b'\x1f\x8b' else None,**kw)
def save(d,name):
    f=OUT/name;f.parent.mkdir(exist_ok=True,parents=True)
    d.to_csv(f,index=False,compression={'method':'gzip','mtime':0} if str(f).endswith('.gz') else None,na_rep='',float_format='%.8f')
    return f
def write(name,obj):
    f=OUT/name;f.parent.mkdir(parents=True,exist_ok=True)
    f.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
    return f
def get_release(tag,name,expected):
    f=P/name;gh('release','download',tag,'--repo',REPO,'--pattern',name,'--dir',str(P),'--clobber')
    assert f.stat().st_size==expected['bytes'] and sha(f)==expected['sha256'],name
    return f
def band(t):
    x=np.full(len(t),7,np.int8);valid=np.isfinite(t);x[valid]=np.searchsorted(BREAKS,t[valid],side='left')
    return x
def stats(v,w):
    n=int(w.sum())
    if not n:return dict(mean_minutes=None,p50_minutes=None,p90_minutes=None,mean_worst_10pct_minutes=None,max_minutes=None)
    k=w>0;v=v[k];w=w[k];o=np.argsort(v,kind='stable');v=v[o];w=w[o];cw=np.cumsum(w)
    top=np.minimum(w,np.maximum(0,cw-.9*n))
    assert abs(top.sum()-.1*n)<1e-6
    return dict(mean_minutes=float(np.average(v,weights=w)/60),p50_minutes=float(v[np.searchsorted(cw,.5*n)]/60),p90_minutes=float(v[np.searchsorted(cw,.9*n)]/60),mean_worst_10pct_minutes=float(np.dot(v,top)/top.sum()/60),max_minutes=float(v[-1]/60))
def validate_native(d,src):
    f=get_release(BGRI_TAG,src['name'],src)
    assert sha(f)==F67_SHA
    with zipfile.ZipFile(f) as z:
        assert 'BGRI21_CONT.gpkg' in z.namelist()
        z.extract('BGRI21_CONT.gpkg',P)
    conn=sqlite3.connect(f'file:{P/"BGRI21_CONT.gpkg"}?mode=ro',uri=True)
    assert conn.execute('select count(*) from BGRI21_CONT').fetchone()[0]==203264
    assert conn.execute("select srs_id from gpkg_contents where table_name='BGRI21_CONT'").fetchone()[0]==3763
    q="select BGRI2021, DTMN21, NUTS3, N_INDIVIDUOS, N_INDIVIDUOS_0_14, N_INDIVIDUOS_65_OU_MAIS from BGRI21_CONT where NUTS2='11' order by BGRI2021"
    native=pd.read_sql_query(q,conn);conn.close()
    assert len(native)==len(d)==69338
    for a,b in zip(native.columns,['bgri2021','municipality_code','native_nuts3_2021','population_2021','population_0_14','population_65plus']):
        if b.startswith('population'):assert np.array_equal(native[a].to_numpy(dtype=np.int64),d[b].to_numpy(dtype=np.int64)),b
        else:assert np.array_equal(native[a].astype(str).to_numpy(),d[b].astype(str).to_numpy()),b
    f.unlink();(P/'BGRI21_CONT.gpkg').unlink()
    return {'native_rows':len(native),'census_population_totals':{g:int(d[c].sum()) for g,c in AGES.items()},'native_ids_territory_and_three_census_weights_exact':'PASS'}
def load_inputs(head):
    old=json.loads(raw(OLD+'/manifest.json',head))
    assert old['product_id']=='MN-SIG-BGRI-N1' and old['version']=='1.0.0'
    asset={a['path']:a for a in old['assets']}
    parts=[];sensitivity=[]
    for a in sorted(asset):
        if a.startswith('cells/'):
            parts.append(readcsv(verified(OLD+'/'+a,OLD_COMMIT,asset[a]),dtype={x:str for x in IDCOLS}))
        elif a.startswith('sensitivity/'):
            sensitivity.append(readcsv(verified(OLD+'/'+a,OLD_COMMIT,asset[a]),dtype={'bgri2021':str}))
    d=pd.concat(parts,ignore_index=True).merge(pd.concat(sensitivity,ignore_index=True),on='bgri2021',validate='one_to_one').sort_values('bgri2021').reset_index(drop=True)
    assert len(d)==69338 and d.bgri2021.is_unique and d.population_2021.sum()==3586586
    assert d.municipality_code.nunique()==86 and d.nuts3_2024.nunique()==8
    for c in ('population_2021','population_0_14','population_65plus'):
        assert d[c].notna().all() and (d[c]>=0).all() and (d[c]%1==0).all()
        d[c]=d[c].astype(np.int64)
    d['population_15_64']=d.population_2021-d.population_0_14-d.population_65plus
    assert (d.population_15_64>=0).all()
    snap=readcsv(verified(OLD+'/facility_snap_QA.csv.gz',OLD_COMMIT,asset['facility_snap_QA.csv.gz']),dtype={'id':str})
    assert set(snap.service)==set(SERVICES)
    q=json.loads(verified(OLD+'/routing_QA.json',OLD_COMMIT,asset['routing_QA.json']))
    oldsummary=readcsv(verified(OLD+'/territorial_summary_primary.csv',OLD_COMMIT,asset['territorial_summary_primary.csv']),dtype={'geography_code':str})
    f67=json.loads(raw('statistics/source-sets/F67/manifest.json',head))['preservation']
    src=next(x for x in f67['release_assets'] if x['sha256']==F67_SHA)
    nativeqa=validate_native(d,src);log('Exact F67 BGRI IDs and population by age independently verified.')
    w=json.loads(raw(WEIGHT_RECEIPT,head));assert w['run_id']=='50439934757' and w['state']=='PASS_NETWORK_WEIGHTS_PROVISIONAL_NOT_CALIBRATED' and w['baseline_graph_sha256']==GRAPH_SHA and w['baseline_exact_array_identity']
    wa=next(x for x in w['assets'] if x['name']=='F18-graph-speed-weights.npz')
    assert wa['sha256']==WEIGHT_SHA
    path=get_release(WEIGHT_TAG,wa['name'],wa);log('F18 three-profile network archive SHA256 verified.')
    return d,snap,q,old,oldsummary,w,path,nativeqa
def route(d,snap,oldqa,weight):
    n=5171924;results={};metrics=[];repro=[];selected={}
    with np.load(weight) as z:
        assert len(z['osm_node_ids'])==n
        indptr=z['indptr'];indices=z['indices'];assert len(indptr)==n+1 and len(indices)==10042542
        weights=[z['seconds_'+s] for s in SCENARIOS]
    assert np.all(np.isfinite(weights[0])&np.isfinite(weights[1])&np.isfinite(weights[2])&(weights[0]>0)&(weights[0]<=weights[1])&(weights[1]<=weights[2]))
    for svc in SERVICES:
        rows=snap[snap.service.eq(svc)];incl=rows[rows.snap_status.eq('INCLUDED')].copy()
        assert len(incl)==oldqa['metrics'][svc]['included']
        incl=incl.sort_values(['destination_connector_seconds','id']).drop_duplicates('snap_graph_vertex').sort_values('snap_graph_vertex')
        ti=incl.snap_graph_vertex.to_numpy(np.int32);ts=np.maximum(incl.destination_connector_seconds.to_numpy(float),1e-6)
        assert len(ti)==oldqa['metrics'][svc]['distinct_target_nodes'] and len(ti)>0 and (ti>=0).all() and (ti<n).all()
        selected[svc]=(ti,ts,incl.id.to_numpy())
    for sc,ww in zip(SCENARIOS,weights):
        rev=csr_matrix((ww,indices,indptr),shape=(n,n)).transpose().tocsr()
        for svc in SERVICES:
            col=svc.lower();ti,ts,fids=selected[svc]
            aug=csr_matrix((np.concatenate([rev.data.astype(np.float64),ts]),np.concatenate([rev.indices,ti]),np.append(rev.indptr,rev.nnz+len(ti)).astype(np.int32)),shape=(n+1,n+1))
            ds,pred=dijkstra(aug,directed=True,indices=n,return_predecessors=True)
            oi=d[col+'_origin_vertex'].to_numpy(np.int32);osnap=d[col+'_origin_snap_m'].to_numpy(float)
            nearest=d.nearest_road_vertex.to_numpy(np.int32)
            fallback=d[col+'_reachable_vertex_fallback'].to_numpy(bool)
            assert np.array_equal(~np.isfinite(ds[nearest]),fallback)
            assert np.isfinite(ds[oi]).all() and (osnap>=0).all()
            t=ds[oi]+osnap*.18;good=osnap<=1000.
            primary=np.where(good,t,np.nan)
            # Follow actual predecessor chain to selected destination root, preserving tie outcomes.
            node=oi.copy();active=np.ones(len(node),bool);loops=0
            while active.any():
                ii=np.flatnonzero(active);parent=pred[node[ii]];assert (parent>=0).all()
                done=parent==n;active[ii[done]]=False;node[ii[~done]]=parent[~done]
                loops+=1;assert loops<100000
            ix=np.searchsorted(ti,node);assert np.array_equal(ti[ix],node)
            out=d[BASECOLS].copy() if (sc,svc)==('A','CSP') else None
            b=band(primary)
            if sc=='A':
                prev=d[col+'_candidate_seconds'].to_numpy(float)
                diff=float(np.max(np.abs(prev-t)));assert diff<=2e-6,(svc,diff)
                assert np.array_equal(np.isfinite(d[col+'_seconds']),good)
                assert np.array_equal(np.array(BANDS)[b],d[col+'_time_class'].to_numpy())
                mismatch=int(np.count_nonzero(d[col+'_nearest_facility_id'].astype(str).to_numpy()!=fids[ix].astype(str)))
                repro.append({'service':svc,'cells':len(t),'maximum_absolute_seconds_difference':diff,'class_identity':True,'coverage_identity':True,'facility_id_differences_possible_equal_cost_ties':mismatch})
            else:
                prev=results[('A' if sc=='B' else 'B',svc)]['candidate_seconds']
                assert np.all(t>=prev-1e-6),(sc,svc)
            # Test shortest-path inequalities on random edges and all destination seeds.
            rng=np.random.default_rng(20261219);ii=rng.integers(0,n,size=60000);jj=rev.indptr[ii];k=jj<rev.indptr[ii+1];ii=ii[k];jj=jj[k]
            a=ds[ii];b1=ds[rev.indices[jj]];valid=np.isfinite(a)&np.isfinite(b1)
            assert (b1[valid]<=a[valid]+rev.data[jj][valid]+1e-6).all() and (ds[ti]<=ts+1e-6).all()
            results[sc,svc]={'candidate_seconds':t,'seconds':primary,'time_class':np.array(BANDS)[b],'nearest_facility_id':fids[ix],'road_plus_destination_s':ds[oi],'origin_snap_m':osnap,'origin_vertex':oi,'reachable_vertex_fallback':fallback,'status':np.where(good,np.where(fallback,'ROUTED_ALTERNATE_REACHABLE_VERTEX','ROUTED_NEAREST_VERTEX'),'SNAP_GT_1000M_CANDIDATE_ONLY')}
            metrics.append({'scenario':sc,'service':svc,'included_destinations':int(oldqa['metrics'][svc]['included']),'distinct_target_nodes':len(ti),'routing_primary_cells':int(good.sum()),'routing_primary_population':int(d.population_2021.to_numpy()[good].sum()),'reachable_graph_nodes':int(np.isfinite(ds[:n]).sum()),'shortest_path_checks':'PASS','max_predecessor_iterations':loops})
            del aug,ds,pred
            log('Routed '+sc+' / '+svc)
        del rev
    for svc in SERVICES:
        assert len({m['reachable_graph_nodes'] for m in metrics if m['service']==svc})==1
    for sc in SCENARIOS:
        a=results[sc,'EMERGENCY'];b=results[sc,'EMERGENCY_ALL_FLAGGED_SENSITIVITY'];shared=a['origin_vertex']==b['origin_vertex']
        assert np.all(b['candidate_seconds'][shared]<=a['candidate_seconds'][shared]+1e-6)
    return results,metrics,repro
def group_indices(d):
    ret=[('NUTS2','PT11','Norte',np.arange(len(d)))]
    for level,key,name in [('NUTS3','nuts3_2024','nuts3_name'),('MUNICIPIO','municipality_code','municipality_name')]:
        for code,ix in d.groupby(key,sort=True).indices.items():ret.append((level,code,d[name].iloc[ix[0]],ix))
    assert len(ret)==95
    return ret
def aggregates(d,results,oldqa,oldsummary):
    rows=[];long=[];cum=[];tails=[];trans=[];groups=group_indices(d)
    ww={age:d[col].to_numpy(np.int64) for age,col in AGES.items()}
    for sc in SCENARIOS:
      for svc in SERVICES:
       for scope in SCOPES:
        key='seconds' if scope==SCOPES[0] else 'candidate_seconds'
        ts=results[sc,svc][key];base=results['A',svc][key];bs=band(ts)
        for level,code,name,ix in groups:
         t=ts[ix];valid=np.isfinite(t);b=bs[ix]
         for age,arr in ww.items():
          w=arr[ix];n=int(w.sum());r=int(w[valid].sum());no=n-r
          hdr=dict(scenario=sc,service=svc,facility_source=oldqa['metrics'][svc]['source'],model='F18_OSM_N1_CAR_'+sc,population_reference='INE BGRI 2021',scope=scope,level=level,geography_code=code,geography_name=name,age_group=age,subsections=len(ix),subsections_routed=int(valid.sum()),population=n,population_routed=r,population_no_data=no,coverage_pct=100*r/n if n else None)
          record=hdr|stats(t[valid],w[valid])
          for i,label in enumerate(BANDS):
           cnt=int(w[b==i].sum());pct=100*cnt/n if n else None
           record['pop_'+label]=cnt;record['pct_'+label]=pct
           long.append(hdr|dict(time_class=label,class_order=i+1,class_population=cnt,share_pct=pct))
          assert sum(record['pop_'+x] for x in BANDS)==n
          for th in BREAKS:
           le=int(w[valid&(t<=th)].sum());gt=int(w[valid&(t>th)].sum());assert le+gt+no==n
           cum.append(hdr|dict(threshold_minutes=int(th/60),population_le=le,population_gt=gt,pct_le=100*le/n if n else None,pct_gt=100*gt/n if n else None))
           if th in (1800,3600):
            tail=valid&(t>th);base_t=base[ix];known=np.isfinite(base_t)&valid
            alltail=int(ww['TOTAL'][ix][tail].sum())
            total_group=int(ww['TOTAL'][ix].sum());total_routed=int(ww['TOTAL'][ix][valid].sum())
            baseline_tail=known&(base_t>th);entered=known&(base_t<=th)&tail;exited=known&(base_t>th)&~tail
            ent=int(w[entered].sum());ex=int(w[exited].sum());basepop=int(w[baseline_tail].sum())
            assert ex==0 and basepop+ent==gt
            tailst=stats(t[tail],w[tail])
            tailhdr=hdr|dict(threshold_minutes=int(th/60),population_gt=gt,pct_gt_all_group=100*gt/n if n else None,pct_gt_routed_group=100*gt/r if r else None,share_of_all_exposed_population_pct=100*gt/alltail if alltail else None,share_of_total_geographic_population_pct=100*n/total_group if total_group else None,relative_risk_vs_total=(gt/n)/(alltail/total_group) if n and alltail else None,subsections_with_age_group_exposed=int(np.count_nonzero(tail&(w>0))),population_gt_baseline_A=basepop,population_newly_gt_vs_A=ent,population_exiting_gt_vs_A=ex,mean_excess_minutes_gt_threshold=float(np.average((t[tail]-th)/60,weights=w[tail])) if gt else None,population_weighted_excess_person_minutes=float(np.dot(w[tail],(t[tail]-th)/60)) if gt else 0.,mean_added_minutes_vs_A_tail_population=float(np.average((t[tail]-base_t[tail])/60,weights=w[tail])) if gt else None)
            tails.append(tailhdr|{'tail_'+k:v for k,v in tailst.items()})
          rows.append(record)
    a=pd.DataFrame(rows);l=pd.DataFrame(long);c=pd.DataFrame(cum);tail=pd.DataFrame(tails)
    # Hierarchy, age partition and no-data QA, on every scenario/service/scope.
    countcols=['population','population_routed','population_no_data']+['pop_'+b for b in BANDS]
    for k,g in a.groupby(['scenario','service','scope','age_group']):
        assert len(g)==95
        for col in countcols:assert g.loc[g.level=='NUTS2',col].sum()==g.loc[g.level=='NUTS3',col].sum()==g.loc[g.level=='MUNICIPIO',col].sum(),(k,col)
    gkeys=['scenario','service','scope','level','geography_code']
    aa=a.set_index(gkeys+['age_group']).sort_index()
    for col in countcols:
        v=aa[col].unstack('age_group');assert (v.TOTAL==v.AGE_0_14+v.AGE_15_64+v.AGE_65PLUS).all()
    assert (c.groupby(gkeys+['age_group']).population_le.diff().dropna()>=0).all()
    for k,g in tail.groupby(['scenario','service','scope','age_group','threshold_minutes']):
        for col in ('population_gt','population_newly_gt_vs_A'):
            assert g.loc[g.level=='NUTS2',col].sum()==g.loc[g.level=='NUTS3',col].sum()==g.loc[g.level=='MUNICIPIO',col].sum()
    # Full original summary A comparison; exact all counts and weighted stats to serialization tolerance.
    core=a.scope.eq(SCOPES[0])&~a.service.str.contains('SENSITIVITY')
    k=['service','scope','level','geography_code','age_group']
    r=a[core&a.scenario.eq('A')&a.age_group.ne('AGE_15_64')].merge(oldsummary,on=k,suffixes=('','_prior'),validate='one_to_one')
    assert len(r)==855
    for col in countcols:assert np.array_equal(r[col],r[col+'_prior']),col
    for col in ('mean_minutes','p50_minutes','p90_minutes','mean_worst_10pct_minutes','max_minutes'):
        assert np.allclose(r[col],r[col+'_prior'],atol=1e-7,rtol=0,equal_nan=True),col
    lc=l.scope.eq(SCOPES[0])&~l.service.str.contains('SENSITIVITY')
    cc=c.scope.eq(SCOPES[0])&~c.service.str.contains('SENSITIVITY')
    tc=tail.scope.eq(SCOPES[0])&~tail.service.str.contains('SENSITIVITY')
    # Separate direct comparisons for all three pairs: A->B, A->C, B->C.
    for svc in SERVICES[:3]:
     for first,last in [('A','B'),('A','C'),('B','C')]:
      lo=results[first,svc]['seconds'];hi=results[last,svc]['seconds']
      for level,code,name,ix in groups:
       x=lo[ix];y=hi[ix];valid=np.isfinite(x)&np.isfinite(y)
       for age,arr in ww.items():
        w=arr[ix];n=int(w.sum())
        for th in (1800,3600):
         entered=valid&(x<=th)&(y>th);persist=valid&(x>th)&(y>th);exited=valid&(x>th)&(y<=th)
         assert not exited.any()
         cnt=int(w[entered].sum())
         trans.append(dict(service=svc,scenario_from=first,scenario_to=last,threshold_minutes=int(th/60),level=level,geography_code=code,geography_name=name,age_group=age,population=n,population_common_routed=int(w[valid].sum()),population_newly_gt=cnt,pct_newly_gt_total=100*cnt/n if n else None,population_persistently_gt=int(w[persist].sum()),population_exiting_gt=0,population_no_data=int(w[~valid].sum())))
    save(a[core],'territorial_summary_primary.csv.gz');save(a[~core],'territorial_summary_sensitivity.csv.gz')
    save(l[lc],'territorial_7classes_primary.csv.gz');save(c[cc],'territorial_cumulative_primary.csv.gz')
    save(l[~lc],'territorial_7classes_sensitivity.csv.gz');save(c[~cc],'territorial_cumulative_sensitivity.csv.gz')
    save(tail[tc],'territorial_tail_30_60_primary.csv.gz');save(tail[~tc],'territorial_tail_30_60_sensitivity.csv.gz');save(pd.DataFrame(trans),'territorial_tail_transitions_primary.csv.gz')
    save(a[core&a.level.eq('NUTS2')],'norte_summary_primary.csv');save(a[core&a.level.eq('NUTS3')],'nuts3_summary_primary.csv')
    save(tail[tc&tail.level.eq('NUTS2')],'norte_tail_30_60_primary.csv');save(tail[tc&tail.level.eq('NUTS3')],'nuts3_tail_30_60_primary.csv')
    return {'primary_summary_rows':int(core.sum()),'primary_7classes_rows':int(lc.sum()),'primary_cumulative_rows':int(cc.sum()),'primary_tail_rows':int(tc.sum()),'primary_transitions_rows':len(trans),'sensitivity_summary_rows':int((~core).sum()),'scenario_A_prior_summary_rows_exact_counts_and_stats':len(r),'hierarchies_and_age_partition':'PASS','threshold_mass_balance':'PASS','population_age_groups':list(AGES)}
def cell_products(d,results):
    for sc in SCENARIOS:
        out=d[BASECOLS].copy();sens=d[['bgri2021']].copy()
        for svc in SERVICES:
            r=results[sc,svc];dest=sens if 'SENSITIVITY' in svc else out;col=svc.lower()
            for k,v in r.items():dest[col+'_'+k]=v
            if 'SENSITIVITY' not in svc:
                t=r['seconds'];valid=np.isfinite(t);base=results['A',svc]['seconds']
                for th in (30,60):
                    tail=valid&(t>th*60)
                    dest[col+'_gt'+str(th)]=np.where(valid,tail.astype(int),np.nan)
                    dest[col+'_new_gt'+str(th)+'_vs_A']=np.where(valid,(tail&(base<=th*60)).astype(int),np.nan)
                dest[col+'_added_minutes_vs_A']=(t-base)/60
        out['scenario']=sc;sens['scenario']=sc
        for code,idx in d.groupby('nuts3_2024').indices.items():
            save(out.iloc[idx],f'cells/BGRI2021_{code}_scenario_{sc}.csv.gz')
            save(sens.iloc[idx],f'sensitivity/BGRI2021_{code}_scenario_{sc}_emergency_all_flagged.csv.gz')
    # Long spatial comparison table, one row per origin/network, age-specific count derivable directly.
    for svc in SERVICES[:3]:
        z=d[BASECOLS[:11]].copy()
        for sc in SCENARIOS:
            t=results[sc,svc]['seconds'];valid=np.isfinite(t);z[sc+'_seconds']=t;z[sc+'_time_class']=results[sc,svc]['time_class']
            for th in (30,60):
                z[sc+'_gt'+str(th)]=np.where(valid,(t>th*60).astype(int),np.nan)
                z[sc+'_new_gt'+str(th)+'_vs_A']=np.where(valid,((t>th*60)&(results['A',svc]['seconds']<=th*60)).astype(int),np.nan)
                for age,c in AGES.items():
                    z[sc+'_pop_'+age+'_gt'+str(th)]=np.where(valid,np.where(t>th*60,d[c],0),np.nan)
            z[sc+'_added_minutes_vs_A']=(t-results['A',svc]['seconds'])/60
        save(z,f'tails/BGRI2021_{svc}_scenario_comparison.csv.gz')
def readback_cells(d,results):
    # Independent serialized file audit: all ID populations, class bounds, and tail membership.
    totals=defaultdict(int)
    for sc in SCENARIOS:
        seen=set()
        for f in sorted((OUT/'cells').glob('*_scenario_'+sc+'.csv.gz')):
            p=pd.read_csv(f,dtype={x:str for x in IDCOLS});assert set(p.bgri2021).isdisjoint(seen);seen.update(p.bgri2021)
            native=d.set_index('bgri2021').loc[p.bgri2021]
            for age,c in AGES.items():assert np.array_equal(native[c].to_numpy(),p[c].to_numpy())
            for svc in SERVICES[:3]:
                col=svc.lower();t=p[col+'_seconds'].to_numpy(float);b=np.array(BANDS)[band(t)]
                assert np.array_equal(b,p[col+'_time_class'])
                for th in (30,60):
                    flag=p[col+'_gt'+str(th)].to_numpy(float);known=np.isfinite(t)
                    assert np.array_equal(np.isfinite(flag),known) and np.array_equal(flag[known],(t[known]>th*60).astype(int))
                    for age,c in AGES.items():totals[sc,svc,age,th]+=int(p.loc[known&(t>th*60),c].sum())
        assert len(seen)==69338
    a=pd.read_csv(OUT/'norte_tail_30_60_primary.csv')
    for row in a.itertuples():assert totals[row.scenario,row.service,row.age_group,row.threshold_minutes]==row.population_gt
    return {'serialized_cells_checked':69338*3,'regional_tail_population_checks':len(a),'status':'PASS'}
def zip_files(name,paths):
    f=P/name
    with zipfile.ZipFile(f,'w',compression=zipfile.ZIP_STORED) as z:
        for q in sorted(paths):z.write(q,q.relative_to(OUT))
    with zipfile.ZipFile(f) as z:assert z.testzip() is None
    return f
def publish(old,w,nativeqa,metrics,repro,agg,serial,head):
    inputs=old['inputs']+[{'source_set_id':'F68','edition':'COS2025v1-S2','representation':'DGT-OGC-MVT-Z11','via':'F18-weight profile receipt'},{'source_set_id':'F18','reference':WEIGHT_RECEIPT,'release':WEIGHT_TAG,'filename':'F18-graph-speed-weights.npz','sha256':WEIGHT_SHA,'baseline_graph_sha256':GRAPH_SHA}]
    qa={'state':'PASS_WITH_EXPLICIT_SOURCE_AND_MODEL_RESERVATIONS','run_id':RUN,'public_code_commit':CODE,'input_private_head':head,'previous_product_commit':OLD_COMMIT,'native_population_qa':nativeqa,'routing_metrics':metrics,'scenario_A_cell_reproduction':repro,'aggregate_qa':agg,'readback_qa':serial,'constraints':'Same eligible official facility candidates and origin/snap/connector rules as v1; all scenarios same reachable population; A/B/C ordered; no-data not >60.','publication_authorized':False}
    write('qa.json',qa)
    readme="""# MN-SIG-BGRI-N1 v2.0.0 — Acessibilidade rodoviária, BGRI 2021, Norte

Produto derivado privado. Três perfis F18 (A fluxo livre; B circulação normal; C hora de ponta da manhã). B/C são cenários modelados com COS2025, não tráfego medido. F67 BGRI 2021: 69 338 subsecções, 86 municípios, oito NUTS III 2024, PT11. Pesos originais por idade, 0–14, 65+ e complementar 15–64; nenhum cálculo de idade a partir de proporções municipais. Destinos 2026: F237 BI-CSP (USF/UCSP localizações candidatas, cobertura incompleta), F209 GISCO/IGeFE ISCED1 e F238 SPMS urgência geral/indiferenciada (flag não certifica valência/funcionamento). Sem POI OSM, instalações 2023, raster GISCO ou novos pedidos DGT. Rede OSM F18 2026-11-01, coordenadas EPSG:3763.

Os mesmos pontos e vértices de origem/destino que v1; conector a 20 km/h, limite origem 1000 m / destino 500 m, fallback alcançável explicitado; vizinhos fora do Norte incluídos tal como v1. Recalcular A/B/C via Dijkstra dirigido reverso com fonte virtual, conector destino e predecessor. Tempo não válido é NO_DATA, não >60. Cálculo por todas as idades usa a mesma rede; não pressupõe disponibilidade pediátrica/geriátrica, percurso escolar individual ou utilização do serviço.

- cells.zip: 8 partições NUTS III × 3 perfis (todas as redes na mesma linha); a chave BGRI2021 é textual de 11 caracteres. Juntar a F67 por ID. Minutos = seconds/60. Flags gt30/gt60 e new_gt30/new_gt60 (1/0, vazio para sem dados), acréscimo face a A.
- tails.zip: três ficheiros BGRI comparativos, por rede, com tempos A/B/C, classes, flags de limiar, população exposta por idade e acréscimo face a A. Vazio significa tempo não qualificado, não zero expostos.
- territorial-products.zip: tabela de resumo e sete classes e seis limiares cumulativos, 95 geografias × 3 redes × 3 cenários × 4 grupos. Média ponderada, P50/P90 empíricos inferiores e média do pior decil, apenas residentes com tempo. Classes disjuntas, fronteiras superiores inclusivas (5/10/15/30/45/60/>60), no-data separado. Denominador das percentagens principais toda a população do grupo, incluindo sem dados. Não agregar médias/percentis municipais por simples média.
- territorial_tail_30_60_primary: >30 e >60 min (estritamente superiores, não arredondar), população e percentagem do próprio grupo, percentagem dos residentes com tempo, composição da população exposta, risco relativo face a total, número de subsecções com população exposta da idade, média/P50/P90/média pior decil da cauda, minutos acima do limiar, pessoa-minutos excedentes e população que passa o limiar versus A.
- territorial_tail_transitions_primary: A→B, A→C, B→C; habitantes que passam de <= para >30 ou >60, persistem acima e sem dados. Não somar grupos TOTAL + idades nem >30 com >60 (subconjunto).
- sensitivity.zip: destinos especializados de urgência (separados); tabelas sensitivity de todas as origens candidatas sem limite 1000 m e variante todos os flags, não substituir série principal.

A reprodução independente da série A confronta tempos, classes, população e agregados com v1.0.0; a população e idade reconciliadas com o GPKG original INE. QA e hashes no manifesto. Não representa espera, hora de funcionamento, qualidade, capacidade, valência, ambulância, transporte público ou caminhada. As restrições de cobertura dos destinos oficiais v1 persistem. Não se alteram observações Fxx canónicas, direitos nem publicação/site.
"""
    (OUT/'README.md').write_text(readme)
    zp=[zip_files('MN-SIG-BGRI-N1-v2-cells.zip',list((OUT/'cells').glob('*.gz'))),zip_files('MN-SIG-BGRI-N1-v2-tails.zip',list((OUT/'tails').glob('*.gz'))),zip_files('MN-SIG-BGRI-N1-v2-sensitivity.zip',list((OUT/'sensitivity').glob('*.gz'))),zip_files('MN-SIG-BGRI-N1-v2-territorial-products.zip',list(OUT.glob('*.csv*'))+[OUT/'qa.json',OUT/'README.md'])]
    gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG-BGRI-N1 v2.0.0 — three road-speed scenarios and age-specific tails','--notes','Private analytical candidate products, source version frozen, B/C provisional, no publication authorized.')
    rel=call('GET','/releases/tags/'+TAG)
    records=[];verify=P/'verify';verify.mkdir(exist_ok=True)
    for f in zp:
        gh('release','upload',TAG,str(f),'--repo',REPO)
        gh('release','download',TAG,'--repo',REPO,'--pattern',f.name,'--dir',str(verify))
        q=verify/f.name;assert q.stat().st_size==f.stat().st_size and sha(q)==sha(f);q.unlink()
        records.append(dict(name=f.name,bytes=f.stat().st_size,sha256=sha(f),readback='PASS'))
    members=[]
    for f in sorted(OUT.rglob('*')):
        if f.is_file():members.append(dict(path=str(f.relative_to(OUT)),bytes=f.stat().st_size,sha256=sha(f)))
    manifest={'schema_version':'1.0.0','product_id':'MN-SIG-BGRI-N1','version':'2.0.0','title':'Mobilidade Norte — Acessibilidade rodoviária a serviços de interesse geral, BGRI 2021, Norte — cenários A/B/C e grupos etários','authority':'PRIVATE_ANALYTICAL_LAYER','evidence_class':'estimated','site_access':'private','public_delivery_authorized':False,'previous_version':{'version':'1.0.0','manifest_path':OLD+'/manifest.json','commit':OLD_COMMIT},'input_source_set_ids':['F67','F18','F68','F207','F209','F237','F238'],'inputs':inputs,'release_tag':TAG,'release_url':rel['html_url'],'release_assets':records,'file_manifest':members,'qa':qa,'transformation':{'code_commit':CODE,'script':'tools/mn_sig_bgri_scenarios.py','crs':'EPSG:3763','scenario_profiles':{'A':'Fluxo livre','B':'Circulação normal (modelada)','C':'Hora de ponta da manhã (modelada)'},'age_groups':AGES,'tail_thresholds_minutes':[30,60],'source_population_year':2021,'facility_year':2026,'age_eligibility_assessed':False},'completed_at':DATE(),'canonical_statistical_observation_delta':0,'canonical_spatial_feature_delta':0}
    mf=write('manifest.json',manifest);gh('release','upload',TAG,str(mf),'--repo',REPO)
    gh('release','download',TAG,'--repo',REPO,'--pattern',mf.name,'--dir',str(verify));assert sha(verify/mf.name)==sha(mf)
    # Private atomic registry update. Keep prior version addressable and canonical source IDs unchanged.
    for i in range(5):
        h=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
        ix,_=contents('statistics/derived/index.json',h);cat,_=contents('statistics/catalogue-current.json',h)
        entry=next(x for x in ix['products'] if x['product_id']=='MN-SIG-BGRI-N1')
        assert entry['version']=='1.0.0' or entry['version']=='2.0.0'
        new={'product_id':'MN-SIG-BGRI-N1','version':'2.0.0','title':manifest['title'],'manifest_path':ROOT+'/manifest.json','site_access':'private','public_delivery_authorized':False,'evidence_class':'estimated','release_tag':TAG,'release_url':manifest['release_url'],'previous_versions':[manifest['previous_version']],'qa_state':qa['state']}
        ix['products']=[new if x['product_id']=='MN-SIG-BGRI-N1' else x for x in ix['products']]
        cat['mn_sig_bgri_scenarios']=new|{'core_summary_rows':agg['primary_summary_rows'],'tail_rows':agg['primary_tail_rows'],'canonical_observation_delta':0}
        files={'statistics/derived/index.json':js(ix).decode(),'statistics/catalogue-current.json':js(cat).decode(),ROOT+'/manifest.json':mf.read_text(),ROOT+'/qa.json':(OUT/'qa.json').read_text(),ROOT+'/README.md':readme,ROOT+'/norte_summary_primary.csv':(OUT/'norte_summary_primary.csv').read_text(),ROOT+'/norte_tail_30_60_primary.csv':(OUT/'norte_tail_30_60_primary.csv').read_text(),ROOT+'/nuts3_summary_primary.csv':(OUT/'nuts3_summary_primary.csv').read_text(),ROOT+'/nuts3_tail_30_60_primary.csv':(OUT/'nuts3_tail_30_60_primary.csv').read_text()}
        tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+h)['tree']['sha'],'tree':[{'path':p,'mode':'100644','type':'blob','content':v} for p,v in files.items()]})['sha']
        cm=call('POST','/git/commits',{'message':'MN-SIG-BGRI-N1 v2: verified three speed scenarios and age-specific distant-access indicators','tree':tree,'parents':[h]})['sha']
        try:call('PATCH','/git/refs/heads/'+BRANCH,{'sha':cm,'force':False})
        except urllib.error.HTTPError as ex:
            if ex.code not in (409,422):raise
            continue
        assert contents(ROOT+'/manifest.json',cm)[0]['qa']['run_id']==RUN
        log('PRIVATE_CATALOGUE_REGISTERED '+cm);return
    raise RuntimeError('Private branch contention; verified private release retained')
def main():
    assert TOKEN and call('GET','')['private'] is True
    head=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
    d,snap,oldqa,old,oldsummary,w,path,nativeqa=load_inputs(head)
    results,metrics,repro=route(d,snap,oldqa,path)
    agg=aggregates(d,results,oldqa,oldsummary)
    log('Scenario A reproduction, hierarchy, age partition and tail QA complete.')
    cell_products(d,results)
    serial=readback_cells(d,results)
    publish(old,w,nativeqa,metrics,repro,agg,serial,head)
if __name__=='__main__':main()

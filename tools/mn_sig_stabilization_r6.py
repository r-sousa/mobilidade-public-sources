#!/usr/bin/env python3
"""R6 targeted stabilization evidence; no regional production and no Google data requests."""
import json, io, pathlib, os, hashlib, subprocess, gc, collections, math
import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
import mn_sig_stabilization_r5 as r5
import mn_sig_stabilization_r4 as r4
import mn_sig_local_links_r3 as r3
import mn_sig_origin_road_audit as r2
from mn_f68_cos2025_refresh import call,gh,sha,js,REPO,BRANCH,RUN,CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-r6';P.mkdir(exist_ok=True)
r4.TARGET='mn-sig-origin-road-audit-r6-20261228'
r4.DEST='statistics/assessments/accessibility-origin-audit/20261228/R6/'
TAG='mn-sig-stabilization-r6-'+RUN
MIRANDA='04060900134'
R4SHA='3724aa8d00d1ddfddf4815f2b71f1edd40423d3026214323fe78dd903c0d2183'
R5SHA='733077fe80b85c0ed2eb889e63f364c28fe84acb5dc0bd6b25920fb42448f69e'
# Independently read official inventories; published coordinates corroborate the registered targets.
SNS='https://www.sns.gov.pt/wp-content/uploads/2023/01/ARS-Norte_Centros-de-Sa%C3%BAde_Dias-Uteis_Hor%C3%A1rios.pdf'
FAC=[
 ('bicsp26-2f41d42a8365f89f741b','UCSP Se, Braganca',41.802927,-6.764563,SNS+'#page=4'),
 ('bicsp26-93c0fc3a683c9a58c903','UCSP Vila Flor',41.3093,-7.1579,SNS+'#page=23'),
 ('bicsp26-17d7188edd0be5ac0442','UCSP Ribeira de Pena',41.5181864,-7.79481925,SNS+'#page=18')]
CORROBORATION=[
 'https://www.ccdr-n.pt/noticia/outros-destaques/mais-de-800-mil-euros-para-obras-estruturantes-em-boticas-miranda-do-douro-e-terras-de-bouro',
 'https://portalautarquico.dgal.gov.pt/pt-PT/-noticias/divulgacoes/noticias/2024/2024-12-26--norte-assinatura-de-contratos-no-ambito-da-cooperacao-tecnica-e-financeira/',
 'https://www.cm-mdouro.pt/cmmirandadouro/uploads/document/file/2972/relatorio_e_contas_2024.pdf#page=26',
 'https://www.cm-mdouro.pt/cmmirandadouro/uploads/document/file/3038/ata_20_2025.pdf#page=10',
 'https://www.ccdr-n.pt/storage/app/media/uploaded-files/CCDR-N%20DSAJAL%20CTF_2021-2025%202026.02.12.pdf#page=38']
oldstatus=r3.status
def diagnostic_status(t):
    # Broaden diagnostic search, never automatic qualification. Preserve hard bar to
    # explicitly restricted or poorly surfaced ways and conditional or barrier access.
    o=oldstatus(t)
    if o in ('RESTRICTED_OR_UNRESOLVED','POOR_SURFACE') or t.get('area')=='yes':return o
    if o.startswith(('A_','B_')):return o
    h=t.get('highway')
    if h=='track' or h in ('residential','unclassified','living_street','tertiary','tertiary_link','secondary','secondary_link','primary','primary_link') or (h=='service' and t.get('service','') not in ('parking_aisle','drive-through','emergency_access')):
        if t.get('surface') in r3.SURF_BAD or t.get('smoothness') in r3.SMOOTH_BAD or t.get('tracktype') in ('grade4','grade5'):return 'POOR_SURFACE'
        if any(t.get(k) for k in ('construction','proposed')):return 'OTHER'
        return 'B_REVIEW_REQUIRED'
    return o

def main():
    assert call('GET','')['private'] is True
    fp=r5.asset(r5.R4TAG,'R4_full_case_QA.json',R4SHA)
    gp=r5.asset('mn-sig-stabilization-r5-52299390704','R5_stabilization_gate.json',R5SHA)
    full=json.loads(fp.read_bytes());gate=json.loads(gp.read_bytes())
    assert gate['R4_full_sha256']==R4SHA and gate['no_control_regression'] and len(gate['control_QA'])==33
    assert gate['baseline_only_all_network_candidate_units']==7 and gate['baseline_only_all_network_candidate_residents']==35
    ledger=gate['cases'];assert len(ledger)==35 and sum(x['population'] for x in ledger)==118
    sel={x['bgri2021']:x for x in full['selected_cases']}
    c=sel[MIRANDA]['proposed'];assert c['tier']=='A_DOCUMENTED_LOCAL' and c['origin']=='COS_WEIGHTED' and not c['review_required'] and not c.get('driveway_terminal_review',False)
    add=[e for e in c['path'] if e['grade']!='BASELINE']
    assert {e['way_id'] for e in add}=={247465412,251322619,251322623,251322626}
    assert all(e['grade']=='A_EXPLICIT_ACCESS_AND_SURFACE' and e['tags'].get('motor_vehicle')=='yes' and e['tags'].get('tracktype')=='grade2' for e in add)
    assert 1800<c['added_local_network_m']<1900 and c['off_network_m']<250
    localqa=gate['selected_cross_network_QA'][MIRANDA]
    assert len(localqa)==33 and all(math.isfinite(v['local_path_minutes_10_20'][str(s)]) for v in localqa.values() for s in (10,20))
    # Fresh readback of registered facility targets; numerical corroboration of official records only.
    raw=r2.raw(r2.BASE_PATH+'facility_snap_QA.csv.gz',r2.BASE)
    assert hashlib.sha256(raw).hexdigest()=='17da1176ad95373dbc40e33523a27b96ce9043c5bcd673fe92daa0e90c2c9f5b'
    f=pd.read_csv(io.BytesIO(raw),compression='gzip',dtype={'id':str})
    facility=[]
    for fid,name,lat,lon,url in FAC:
        ff=f[(f.service=='CSP')&(f.id==fid)&(f.snap_status=='INCLUDED')]
        assert len(ff)==1
        a=ff.iloc[0];assert abs(float(a.lat)-lat)<1e-6 and abs(float(a.lon)-lon)<1e-6
        facility.append(dict(id=fid,facility=name,source=url,official_latitude=lat,official_longitude=lon,registered_latitude=float(a.lat),registered_longitude=float(a.lon),decision='RETAIN_COORDINATES'))
    log=lambda x:print(x,flush=True)
    log('R5 gate, documented local path, 33 sensitivity results and three official facility coordinates verified')
    # Exact same dated graph and OSM extract; no change to global graph.
    w=r5.asset('mn-f18-speed-profiles-v1-50439934757','F18-graph-speed-weights.npz','1f3ee19b19f6350eacff2d6901fab21f197ea49b0a3fc647d6e9a4898cf9e079')
    z=np.load(w);ids=z['osm_node_ids'];n=len(ids)
    G=csr_matrix((z['seconds_A'],z['indices'],z['indptr']),shape=(n,n));assert n==5171924 and G.nnz==10042542 and G.has_sorted_indices
    order=np.argsort(ids);ss=ids[order]
    tf=Transformer.from_crs(4326,3763,always_xy=True);x,y=tf.transform(z['longitude'],z['latitude']);baseline_coords=np.c_[x,y];tree=cKDTree(baseline_coords)
    reach=np.ones(n,bool);dist_csp=None
    for svc in ('CSP','SCHOOLS','EMERGENCY'):
        fs=f[(f.service==svc)&(f.snap_status=='INCLUDED')].groupby('snap_graph_vertex',as_index=False).destination_connector_seconds.min()
        ds=r5.distances(G,fs.snap_graph_vertex.to_numpy(np.int32),np.maximum(fs.destination_connector_seconds.to_numpy(float),1e-6))
        reach &= np.isfinite(ds)
        if svc=='CSP':dist_csp=ds
    del ds;gc.collect()
    source=next(x for x in json.loads(r2.raw(r2.GRAPH_RECEIPT,r2.BASE))['requests'] if x['stage']=='source_subset')
    pbf=P/'portugal-261101.osm.pbf'
    subprocess.run(['curl','-fLsS','--connect-timeout','30','--max-time','900','--retry','2','-o',str(pbf),source['source_url']],check=True)
    assert pbf.stat().st_size==source['source_bytes'] and sha(pbf)==source['source_sha256']==full['exact_OSM_sha256']
    points=[];meta=[]
    for row in ledger:
        bid=row['bgri2021']
        for k,o in full['origin_evidence'][bid].items():
            points.append(o['xy']);meta.append(dict(bgri2021=bid,municipality=row['municipality'],population=row['population'],origin=k,disposition=row['disposition']))
    points=np.array(points)
    r3.status=diagnostic_status
    ways,blocked,wayqa=r3.collect(pbf,points)
    coords,nodeids,baseix,anchors,arcs,arcqa=r3.build_local(ways,blocked,G,ids,reach)
    del ways;gc.collect()
    # Reproduce every documented Miranda edge against exact source, including direction and length.
    index={int(a):i for i,a in enumerate(nodeids)}
    for e in c['path']:
        key=(index[e['from_osm_node']],index[e['to_osm_node']]);a=arcs[key]
        assert a['way_id']==e['way_id'] and a['grade']==e['grade'] and abs(a['length_m']-e['length_m'])<1e-5
    assert ids[c['anchor_baseline_index']]==c['anchor_osm_node']
    for speed in (10,20):
        v=r5.route_local(c,G,ids,order,ss,dist_csp,speed)
        assert abs(v-localqa['CSP|A']['local_path_minutes_10_20'][str(speed)])<1e-7
    log('Miranda exact OSM geometry, direction and free-flow time reproduced')
    # Reroute all 35 cases from all R4 evidence origins, changing only local candidate inclusion.
    # No uncorroborated paths are admitted. Baseline vertex and nearest edge times are shown separately.
    dm,vi,ts=r5.snaps(points,tree,baseline_coords,dist_csp)
    bypoint={(q['bgri2021'],q['origin']):i for i,q in enumerate(meta)}
    tests=[]
    for tier,grades in [('BASELINE_SEGMENTS',{'BASELINE'}),('EXPLICIT_LOCAL',{'BASELINE','A_EXPLICIT_ACCESS_AND_SURFACE'}),('EXPANDED_DIAGNOSTIC',{'BASELINE','A_EXPLICIT_ACCESS_AND_SURFACE','B_REVIEW_REQUIRED'})]:
        res=r3.test_tier(tier,grades,coords,nodeids,baseix,anchors,arcs,points,meta)
        for t in res:
            i=bypoint[t['bgri2021'],t['origin']]
            t['original_vertex_distance_m']=float(dm[i])
            t['original_vertex_CSP_A_hypothetical_minutes']=float(ts[i]/60)
            t['segment_based_CSP_A_diagnostic_minutes']=r5.route_local(t,G,ids,order,ss,dist_csp,20) if t['status']=='CANDIDATE_CONNECTED_WITHIN_1KM' else None
            t['validated_for_production']=False
        tests+=res
        log(tier+' diagnostic paths checked')
    # Case-level readback, retaining all source evidence and separate diagnostic route candidates.
    summary=[]
    for row in ledger:
        bid=row['bgri2021'];rr=[x for x in tests if x['bgri2021']==bid]
        ss0=[{k:v for k,v in x.items() if k!='path'} for x in rr]
        delta=[]
        for origin in sorted({x['origin'] for x in rr}):
            ff={x['tier']:x for x in rr if x['origin']==origin}
            a,b=ff['EXPLICIT_LOCAL'],ff['EXPANDED_DIAGNOSTIC']
            if a['status']!='CANDIDATE_CONNECTED_WITHIN_1KM' and b['status']=='CANDIDATE_CONNECTED_WITHIN_1KM':
                delta.append(dict(origin=origin,new_way_ids=sorted({e['way_id'] for e in b['path'] if e['grade']=='B_REVIEW_REQUIRED'}),review_required=True,added_road_m=b['added_local_network_m'],initial_connector_m=b['off_network_m']))
        summary.append(dict(bgri2021=bid,municipality=row['municipality'],population=row['population'],R5_disposition=row['disposition'],diagnostic_new_connections=delta,tests=ss0))
    admitted=[row for row in ledger if row['disposition'] in ('EXPLICIT_RESIDENTIAL_ORIGIN_CANDIDATE','INCUMBENT_RETAINED') or row['bgri2021']==MIRANDA]
    assert len(admitted)==8 and sum(x['population'] for x in admitted)==46
    residual=[row for row in ledger if row not in admitted];assert len(residual)==27 and sum(x['population'] for x in residual)==72
    report=dict(state='R6_TARGETED_STABILIZATION_CANDIDATE',run_id=RUN,code_commit=CODE,R4_full_sha256=R4SHA,R5_gate_sha256=R5SHA,exact_OSM_sha256=source['source_sha256'],facility_coordinates=facility,miranda=dict(bgri2021=MIRANDA,population=11,official_corroboration=CORROBORATION,decision='QUALIFY_ORIGIN_ONLY_LOCAL_EXTENSION',speed_kmh=20,sensitivity_kmh=10,initial_connector_m=c['off_network_m'],added_road_m=c['added_local_network_m'],exact_path=c['path'],anchor_baseline_index=c['anchor_baseline_index'],anchor_osm_node=c['anchor_osm_node'],qualified_all_33=True,routes={k:dict(minutes=v['local_path_minutes_10_20']['20'],sensitivity_minutes=v['local_path_minutes_10_20']['10']) for k,v in localqa.items()}),R5_control_gate_passed=True,control_regression_reopened=False,admitted_candidate_units=len(admitted),admitted_candidate_residents=sum(x['population'] for x in admitted),residual_units=len(residual),residual_residents=sum(x['population'] for x in residual),residuals=[{k:x[k] for k in ('bgri2021','municipality','population','disposition')} for x in residual],diagnostic_way_counts=wayqa,diagnostic_arc_counts=arcqa,cases=summary,limitations=['Expanded links solely diagnostic; no automatic recovery on unclassified tracks/buildings, COSc or geometry alone.','The initial connector remains geometric; local extension origin-only, cannot be used as a through shortcut.','CSP A diagnostic minutes use model nearest facility, not independent routing benchmark; different origin/segment may select a different destination.','Official rehabilitation corroborates the local corridor; speed is a fixed conservative assumption, not measured.','R6 does not modify production or official facility inventories; point 6 held for readback of this gate.'],point_6='HOLD_UNTIL_R6_READBACK',canonical_product_delta=0)
    out=P/'R6_targeted_gate.json';out.write_bytes(js(report))
    paths=P/'R6_diagnostic_paths.json';paths.write_bytes(js(tests))
    gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG R6 targeted stabilization gate','--notes','Private diagnostic candidate only; no canonical changes.')
    gh('release','upload',TAG,str(out),str(paths),'--repo',REPO)
    v=P/'verify';v.mkdir()
    for path in (out,paths):
        gh('release','download',TAG,'--repo',REPO,'--pattern',path.name,'--dir',str(v));assert sha(v/path.name)==sha(path)
    compact={**report,'cases':[dict(bgri2021=x['bgri2021'],municipality=x['municipality'],population=x['population'],R5_disposition=x['R5_disposition'],diagnostic_new_connections=x['diagnostic_new_connections'],tests=[{k:v for k,v in t.items() if k in ('origin','tier','status','off_network_m','added_local_network_m','original_vertex_distance_m','original_vertex_CSP_A_hypothetical_minutes','segment_based_CSP_A_diagnostic_minutes','review_required')} for t in x['tests']]) for x in summary],'private_release_tag':TAG,'report_sha256':sha(out),'diagnostic_paths_sha256':sha(paths)}
    r4.register({'R6_targeted_gate.json':js(compact)})
    log('R6 private gate committed; projected 27 inhabited residuals / 72 residents; point 6 requires readback')
if __name__=='__main__':main()

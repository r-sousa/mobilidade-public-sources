#!/usr/bin/env python3
"""Internal origin/road QA pilot; no canonical changes or facility recalculation."""
import os, json, zipfile, pathlib, hashlib, subprocess, base64, shutil, io, re, unicodedata, math
from collections import Counter
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from shapely.geometry import box
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from pyproj import Transformer
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import from_bounds, Window
import osmium
from xml.etree import ElementTree
from mn_f68_cos2025_refresh import call, gh, sha, js, REPO, BRANCH, TOKEN, RUN, CODE, DATE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'access-origin-audit';P.mkdir(exist_ok=True)
OUT=P/'out';OUT.mkdir(exist_ok=True)
BASE='74167347983c48c300cc3dacdc6913e9e0ef3099'
F68='statistics/source-sets/F68/manifest.json'
BASE_PATH='statistics/derived/service-accessibility/20261218/bgri2021-n1-v1.0/'
GRAPH_RECEIPT='statistics/assessments/norte-centro-2026-11-22/phase24/receipt.json'
PUBLIC='r-sousa/mobilidade-public-sources'
F67_SHA='3eb49fb9e262e9d6ccb4b493811b7e21e2bbb31b0afe1431851ddd459ad7f171'
TAG='mn-sig-origin-road-audit-'+RUN
THRESHOLDS=(1000,2000,3000)
def log(s):print(s,flush=True)
def raw(path,ref):
    m=call('GET','/contents/'+path+'?ref='+ref)
    b=m if m.get('encoding')=='base64' else call('GET','/git/blobs/'+m['sha'])
    return base64.b64decode(b['content'])
def verified(path,size,digest):
    assert path.stat().st_size==size and sha(path)==digest, str(path)
    return path
def download(repo,tag,name,size,digest):
    q=P/name
    if not q.exists():gh('release','download',tag,'--repo',repo,'--pattern',name,'--dir',str(P))
    return verified(q,size,digest)
def reassemble_release(entry,cosc=False):
    a=entry['archive'] if cosc else entry
    tag=entry['assets'][0]['tag'] if cosc else entry['release_tag']
    parts=a['segments'];q=P/('cosc.zip' if cosc else 'cos.zip')
    with q.open('wb') as w:
        for p in sorted(parts,key=lambda p:p['order']):
            s=download(REPO,tag,p['name'],p.get('size',p.get('bytes')),p['sha256'])
            with s.open('rb') as f:shutil.copyfileobj(f,w,8*1024*1024)
            s.unlink()
            log('verified '+p['name'])
    verified(q,a.get('archive_bytes'),a.get('archive_sha256'))
    return q
def unpack_member(q,suffix):
    with zipfile.ZipFile(q) as z:
        names=[n for n in z.namelist() if n.lower().endswith(suffix)]
        assert len(names)==1,names
        p=P/pathlib.Path(names[0]).name
        with z.open(names[0]) as src,p.open('wb') as dst:shutil.copyfileobj(src,dst,8*1024*1024)
    return p
def graphfile(meta,name):
    q=P/name
    with q.open('wb') as f:
        for i,p in enumerate(meta['parts']):
            b=raw(p['path'],BASE);assert len(b)==p['bytes'] and hashlib.sha256(b).hexdigest()==p['sha256']
            f.write(b);log('verified graph/raw part '+str(i+1))
    return verified(q,meta['bytes'],meta['sha256'])
def baseline():
    parts=[];receipt=json.loads(raw(BASE_PATH+'manifest.json',BASE))
    for a in receipt['assets']:
        path=a['path']
        if not path.startswith('cells/') or not path.endswith('.csv.gz'):continue
        b=raw(BASE_PATH+path,BASE);assert hashlib.sha256(b).hexdigest()==a['sha256']
        parts.append(pd.read_csv(io.BytesIO(b),compression='gzip',dtype={'bgri2021':str,'municipality_code':str}))
    d=pd.concat(parts,ignore_index=True).sort_values('bgri2021').reset_index(drop=True)
    assert len(d)==69338 and d.bgri2021.is_unique and d.population_2021.sum()==3586586
    missing=d.csp_seconds.isna();assert missing.sum()==640 and d.loc[missing,'population_2021'].sum()==1947
    assert (missing==d.schools_seconds.isna()).all() and (missing==d.emergency_seconds.isna()).all()
    assert d.loc[missing,'csp_status'].eq('SNAP_GT_1000M_CANDIDATE_ONLY').all()
    return d,missing.to_numpy()
def origins(d,cospath,bgripath):
    # Reuse the baseline linearization; crosswalk and observed census totals are not altered.
    lin=P/'BGRI-Norte-linear.gpkg'
    subprocess.run(['ogr2ogr','-f','GPKG',str(lin),str(bgripath),'BGRI21_CONT','-where',"NUTS2 = '11'",'-nlt','CONVERT_TO_LINEAR'],check=True)
    g=gpd.read_file(lin,columns=['BGRI2021','N_INDIVIDUOS']).rename(columns={'BGRI2021':'bgri2021'}).sort_values('bgri2021').reset_index(drop=True)
    assert g.crs.to_epsg()==3763 and g.bgri2021.astype(str).tolist()==d.bgri2021.tolist()
    assert np.array_equal(g.N_INDIVIDUOS.to_numpy(),d.population_2021.to_numpy())
    geom=g.geometry.to_numpy();assert shapely.is_valid(geom).all()
    # Read only actual COS residential land use; exclude commercial, school, health, tourism etc.
    c=gpd.read_file(cospath,layer='cos2025v1',columns=['cos25v1_n4_c','cos25v1_n4_l'],
                    where="cos25v1_n4_c LIKE '1.1.%'",bbox=tuple(g.total_bounds))
    assert c.crs.to_epsg()==3763 and len(c)>100
    codes=set(c.cos25v1_n4_c.astype(str))
    assert codes=={'1.1.1.1','1.1.1.2','1.1.2.1','1.1.2.2'},codes
    labels=c[['cos25v1_n4_c','cos25v1_n4_l']].drop_duplicates().to_dict('records')
    cg=c.geometry.to_numpy();bad=~shapely.is_valid(cg);cg[bad]=shapely.make_valid(cg[bad])
    tree=shapely.STRtree(cg);ii,jj=tree.query(geom,predicate='intersects')
    inter=shapely.intersection(geom[ii],cg[jj]);area=shapely.area(inter)
    pos=area>0;ii=ii[pos];jj=jj[pos];inter=inter[pos];area=area[pos]
    # One square metre of COS residential land = one geometric proxy weight (NOT dwelling counts).
    cen=shapely.centroid(inter);cx=shapely.get_x(cen);cy=shapely.get_y(cen)
    n=len(d);mass=np.bincount(ii,weights=area,minlength=n)
    sx=np.bincount(ii,weights=area*cx,minlength=n);sy=np.bincount(ii,weights=area*cy,minlength=n)
    orig=d[['easting_3763_m','northing_3763_m']].to_numpy(dtype=float)
    xy=orig.copy();ok=mass>0;xy[ok]=np.c_[sx[ok]/mass[ok],sy[ok]/mass[ok]]
    # Avoid fictional centroid in the gap between residential patches: project to actual patch.
    order=np.argsort(ii,kind='stable');start=np.searchsorted(ii[order],np.arange(n+1))
    patches={}
    for i in np.flatnonzero(ok):
        patches[i]=shapely.union_all(inter[order[start[i]:start[i+1]]])
        pt=shapely.Point(*xy[i])
        if not shapely.covers(patches[i],pt):
            pt=shapely.shortest_line(patches[i],pt)
            pt=shapely.get_point(pt,0);xy[i]=[pt.x,pt.y]
    cand=shapely.points(xy)
    assert (shapely.distance(geom,cand)<=1e-6).all()
    assert all(shapely.distance(patches[i],cand[i])<=1e-6 for i in patches)
    assert (mass<=shapely.area(geom)*1.00001+0.01).all()
    log('COS native residential intersection complete: '+str(ok.sum()))
    return g,xy,mass,patches,{'residential_codes':labels,'source_features':len(c),'invalid_features_repaired':int(bad.sum()),'subsections_with_residential_land':int(ok.sum()),'fallback_to_original_without_residential_land':int((~ok).sum())}
def normal(s):
    return ''.join(x for x in unicodedata.normalize('NFKD',s.lower()) if not unicodedata.combining(x))
def cosc_code(q):
    with zipfile.ZipFile(q) as z:
        m=[x for x in z.namelist() if x.lower().endswith('.qml')];assert len(m)==1
        root=ElementTree.fromstring(z.read(m[0]))
    rows=[]
    for el in root.iter():
        a=el.attrib
        if 'value' in a and 'label' in a:
            try:rows.append((int(float(a['value'])),a['label']))
            except ValueError:pass
    rows=list(dict.fromkeys(rows))
    codes={c for c,l in rows if re.fullmatch(r'(?:100\s*-\s*)?artificializado',normal(l).strip())}
    # Class 100 is artificialised land, NOT building footprint or dwellings. Verify exact source legend.
    assert codes=={100},(rows,codes)
    return 100,rows
def artificialised_pilot(d,g,patches,base_xy,q,pilot):
    xy=base_xy.copy();counts=np.full(len(d),-1,dtype=np.int32);status=np.full(len(d),'NOT_TESTED',object)
    code,legend=cosc_code(q);tif=unpack_member(q,'.tif')
    with rasterio.open(tif) as src:
        assert src.crs.to_epsg()==3763 and tuple(src.res)==(10,10)
        for i in pilot:
            if i not in patches:status[i]='NO_COS_RESIDENTIAL_PATCH';counts[i]=0;continue
            p=patches[i];w=from_bounds(*p.bounds,transform=src.transform)
            c0=max(0,math.floor(w.col_off));r0=max(0,math.floor(w.row_off))
            c1=min(src.width,math.ceil(w.col_off+w.width));r1=min(src.height,math.ceil(w.row_off+w.height))
            if c1<=c0 or r1<=r0:status[i]='OUTSIDE_RASTER';counts[i]=0;continue
            window=Window(c0,r0,c1-c0,r1-r0);arr=src.read(1,window=window)
            mask=geometry_mask([p],out_shape=arr.shape,transform=src.window_transform(window),invert=True)
            rr,cc=np.where(mask&(arr==code));counts[i]=len(rr)
            if not len(rr):status[i]='NO_ARTIFICIALISED_CELL_IN_RESIDENTIAL_PATCH';continue
            x,y=rasterio.transform.xy(src.window_transform(window),rr,cc,offset='center')
            x=np.asarray(x);y=np.asarray(y)
            # Equal 10m pixel weights approximate artificialised surface within residential land, not buildings, dwellings or floors.
            mx,my=x.mean(),y.mean();j=np.argmin((x-mx)**2+(y-my)**2)
            xy[i]=[x[j],y[j]];status[i]='COS_RESIDENTIAL_X_COSC_ARTIFICIALISED_PROXY'
            assert shapely.distance(p,shapely.Point(*xy[i]))<=1e-6
    return xy,counts,status,{'artificialised_class':code,'verified_style_legend':legend,'pilot_count':len(pilot),'resolved_count':int(np.count_nonzero(counts>0))}
def graph_audit(d,orig,cosxy,bldxy,pilot):
    rr=json.loads(raw(GRAPH_RECEIPT,BASE))['requests']
    q=graphfile(next(x['graph'] for x in rr if x['stage']=='road_access_model'),'base.npz')
    z=np.load(q);n=len(z['longitude']);assert n==5171924
    tf=Transformer.from_crs(4326,3763,always_xy=True)
    x,y=tf.transform(z['longitude'],z['latitude']);coords=np.c_[x,y]
    G=csr_matrix((z['seconds'],z['indices'],z['indptr']),shape=(n,n));assert G.nnz==10042542
    b=raw(BASE_PATH+'facility_snap_QA.csv.gz',BASE)
    F=pd.read_csv(io.BytesIO(b),compression='gzip')
    targets=F[(F.service=='CSP')&(F.snap_status=='INCLUDED')].snap_graph_vertex.to_numpy(dtype=np.int32)
    assert len(targets)==529
    # Reachability uses the exact directed baseline and accepted CSP seed nodes;
    # shortest-path times are deliberately not recomputed as facility products.
    reach=np.isfinite(dijkstra(G.T.tocsr(),indices=targets,min_only=True,directed=True))
    assert reach.sum()==5127377
    alltree=cKDTree(coords);rids=np.flatnonzero(reach);rt=cKDTree(coords[rids])
    v,oi=alltree.query(orig,workers=2);v0,_=rt.query(orig,workers=2)
    assert np.max(np.abs(v0-d.csp_origin_snap_m.to_numpy()))<0.015
    # Reuse original fallback semantics: closest vertex if reachable; otherwise closest reachable.
    base=np.where(reach[oi],v,v0);assert np.max(np.abs(base-d.csp_origin_snap_m.to_numpy()))<0.015
    cv,_=rt.query(cosxy,workers=2)
    bv,_=rt.query(bldxy[pilot],workers=2)
    # Exact closest navigable line segment: do not snap to nonexistent topology or drive backwards.
    # An arc is eligible iff its forward end can reach at least one baseline CSP destination.
    u=np.repeat(np.arange(n,dtype=np.int32),np.diff(G.indptr));v=G.indices
    good=reach[v]&(u!=v)
    key=np.minimum(u[good],v[good]).astype(np.int64)*n+np.maximum(u[good],v[good])
    key=np.unique(key);a=key//n;b=key%n
    del key,u,v,good,G
    line=shapely.linestrings(np.stack([coords[a],coords[b]],axis=1));tree=shapely.STRtree(line)
    def snap(xy):
        ix,dist=tree.query_nearest(shapely.points(xy),all_matches=False,return_distance=True)
        assert len(dist)==len(xy) and len(np.unique(ix[0]))==len(xy)
        ans=np.empty(len(xy));ans[ix[0]]=dist;return ans
    s0=snap(orig[pilot]);s1=snap(cosxy[pilot]);s2=snap(bldxy[pilot])
    assert np.all(s0<=base[pilot]+.02) and np.all(s1<=cv[pilot]+.02) and np.all(s2<=bv+.02)
    return base,cv,bv,s0,s1,s2,{'graph_nodes':n,'reachable_CSP_nodes':int(reach.sum()),'reachable_undirected_segment_geometries':len(line),'baseline_origins_reproduced':len(d),'nearest_vertex_primary_mask_reproduced':True,'scope':'CSP reachability control; no new travel-time product'}
def road_probe(pbf,points):
    # Compare mapped road classes and exclusions around the audit origins; not permission to traverse a track.
    nt=len(points);tree=shapely.STRtree(shapely.points(points))
    T=Transformer.from_crs(4326,3763,always_xy=True)
    classes={'motorway','motorway_link','trunk','trunk_link','primary','primary_link','secondary','secondary_link','tertiary','tertiary_link','unclassified','residential','living_street','service'}
    dd={k:np.full(nt,np.inf) for k in ('baseline_class_allowed','service_subclass_excluded','track_explicit_motor_allowed','track_other','restricted_motor_access','other_highway')}
    counts=Counter()
    class H(osmium.SimpleHandler):
        def way(self,w):
            t=w.tags;h=t.get('highway')
            if not h:return
            mot=t.get('motorcar',t.get('motor_vehicle',t.get('vehicle',t.get('access',''))))
            if mot in ('no','private','agricultural','forestry'):k='restricted_motor_access'
            elif h=='service' and t.get('service') in ('parking_aisle','driveway','drive-through'):k='service_subclass_excluded'
            elif h in classes and t.get('area')!='yes':k='baseline_class_allowed'
            elif h=='track':k='track_explicit_motor_allowed' if mot in ('yes','designated','permissive') else 'track_other'
            else:k='other_highway'
            pts=[(x.location.lon,x.location.lat) for x in w.nodes if x.location.valid()]
            if len(pts)<2:return
            # Cheap regional envelope prefilter, then exact spatial proximity.
            aa=np.asarray(pts)
            if aa[:,0].max()<-9.5 or aa[:,0].min()>-5.8 or aa[:,1].max()<40.5 or aa[:,1].min()>42.4:return
            x,y=T.transform(aa[:,0],aa[:,1]);line=shapely.LineString(np.c_[x,y])
            idx=tree.query(line,predicate='dwithin',distance=3000)
            if not len(idx):return
            ds=shapely.distance(line,tree.geometries[idx])
            dd[k][idx]=np.minimum(dd[k][idx],ds);counts[k]+=1
    H().apply_file(str(pbf),locations=True,idx='flex_mem')
    return {k:np.where(np.isfinite(v),v,np.nan) for k,v in dd.items()},dict(counts)
def summarize(d,pilot_df,missing):
    rows=[]
    pm=pilot_df.baseline_missing.to_numpy(dtype=bool)
    for label,mask in [('excluded_all',pm),('excluded_populated',pm&(pilot_df.population_2021>0)),('controls_populated',~pm)]:
        for col in ['baseline_vertex_m','COS_vertex_m','COSc_vertex_m','baseline_segment_m','COS_segment_m','COSc_segment_m']:
            vals=pilot_df[col].to_numpy()
            for lim in THRESHOLDS:
                good=mask&(vals<=lim)
                rows.append(dict(group=label,method=col,threshold_m=lim,units=int(good.sum()),residents=int(pilot_df.loc[good,'population_2021'].sum()),group_units=int(mask.sum()),group_residents=int(pilot_df.loc[mask,'population_2021'].sum())))
    return pd.DataFrame(rows)
def selftest_legend():
    f=P/'legend-test.zip'
    with zipfile.ZipFile(f,'w') as z:
        z.writestr('style.qml','<qgis><paletteEntry value="100" label="100 - Artificializado"/><paletteEntry value="211" label="211 - Culturas"/></qgis>')
    assert cosc_code(f)[0]==100
    with zipfile.ZipFile(f,'w') as z:
        z.writestr('style.qml','<qgis><paletteEntry value="100" label="100 - Edificado"/></qgis>')
    try:cosc_code(f)
    except AssertionError:pass
    else:raise AssertionError('Unverified artificialised class accepted')
    f.unlink()
def readback_private(files):
    # All empirical results are stored only in the private sink, never Actions artifacts.
    v=P/'verify';v.mkdir(exist_ok=True)
    for f in files:
        gh('release','upload',TAG,str(f),'--repo',REPO)
        gh('release','download',TAG,'--repo',REPO,'--pattern',f.name,'--dir',str(v))
        assert sha(v/f.name)==sha(f)
        (v/f.name).unlink()
def main():
    assert TOKEN and call('GET','')['private'] is True
    selftest_legend()
    log('Start internal audit; NO canonical or facility product updates')
    d,missing=baseline();orig=d[['easting_3763_m','northing_3763_m']].to_numpy(float)
    head=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
    mf=json.loads(raw(F68,head));cos=mf['native_cos2025_original_intake'];cosc=mf['native_cosc2025_original_intake']
    assert cos['archive_sha256']=='220bbdc5a25fa2bf927de37479314eb082a9cffcc2f5a6d644702795493e3f04'
    assert cosc['archive']['archive_sha256']=='601fa92cc8de9d528ef72daf8df10b37379daca81a9b4932ecb5d966a0886274'
    bgri=download(PUBLIC,'mn-f67-bgri21-cont-original-INE-verified-20261031','BGRI21_CONT.zip',246754080,F67_SHA)
    bgri=unpack_member(bgri,'.gpkg')
    czip=reassemble_release(cos);cp=unpack_member(czip,'.gpkg');czip.unlink()
    g,cxy,mass,patches,cosqa=origins(d,cp,bgri)
    # Checkpoint completed source stage to avoid losing verified partial evidence on later failure.
    gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG origin/road audit candidate','--notes','Private staged method QA; check audit_QA.json for final-state evidence. Point 6 held.')
    stage=P/'COS_origins_checkpoint.csv.gz'
    pd.DataFrame({'bgri2021':d.bgri2021,'population_2021':d.population_2021,'baseline_missing':missing,'COS_residential_area_m2':mass,'COS_x':cxy[:,0],'COS_y':cxy[:,1]}).to_csv(stage,index=False,compression='gzip')
    qa=P/'COS_checkpoint_QA.json';qa.write_bytes(js({'state':'COS_STAGE_COMPLETE_FURTHER_QA_PENDING','run_id':RUN,'code_commit':CODE,'F68_manifest_pin':head,'COS_QA':cosqa,'point_6':'HOLD_UNTIL_STABILIZATION','canonical_product_delta':0}))
    readback_private([stage,qa])
    # Every excluded subsection plus a reproducible 2,000 inhabited-control sample.
    rng=np.random.default_rng(20261228);controls=np.flatnonzero(~missing&(d.population_2021.to_numpy()>0))
    pilot=np.sort(np.r_[np.flatnonzero(missing),rng.choice(controls,2000,replace=False)])
    q=reassemble_release(cosc,True);bxy,count,status,coscqa=artificialised_pilot(d,g,patches,cxy,q,pilot)
    log('COSc weighted pilot complete')
    base,cv,bv,s0,s1,s2,graphqa=graph_audit(d,orig,cxy,bxy,pilot)
    allrows=d[['bgri2021','municipality_code','municipality_name','nuts3_2024','population_2021']].copy()
    allrows['baseline_missing']=missing;allrows['COS_residential_area_m2']=mass
    allrows['origin_x']=orig[:,0];allrows['origin_y']=orig[:,1];allrows['COS_x']=cxy[:,0];allrows['COS_y']=cxy[:,1]
    allrows['baseline_vertex_m']=base;allrows['COS_vertex_m']=cv
    p=allrows.iloc[pilot].copy();p['COSc_x']=bxy[pilot,0];p['COSc_y']=bxy[pilot,1];p['COSc_artificialised_pixels']=count[pilot];p['COSc_status']=status[pilot]
    p['COSc_vertex_m']=bv;p['baseline_segment_m']=s0;p['COS_segment_m']=s1;p['COSc_segment_m']=s2
    stage=P/'origin_segment_checkpoint.csv.gz';p.to_csv(stage,index=False,compression='gzip')
    qa=P/'origin_segment_checkpoint_QA.json';qa.write_bytes(js({'state':'CONNECTOR_STAGE_COMPLETE_ROAD_PROBE_PENDING','run_id':RUN,'code_commit':CODE,'COS_QA':cosqa,'COSc_QA':coscqa,'graph_QA':graphqa,'threshold_results':summarize(d,p,missing).to_dict('records'),'point_6':'HOLD_UNTIL_STABILIZATION','canonical_product_delta':0}))
    readback_private([stage,qa]);log('Private connector checkpoint verified')
    # Probe raw dated source, and current OSM if the archived full source is unavailable.
    receipt=json.loads(raw(GRAPH_RECEIPT,BASE))['requests'];source=next(x for x in receipt if x['stage']=='source_subset')
    rawqa={};subset=graphfile(source['filtered'],'baseline-road-subset.pbf')
    affected=np.flatnonzero(missing);pos=np.flatnonzero(p.baseline_missing.to_numpy())
    ds,counts=road_probe(subset,orig[affected]);rawqa['baseline_filtered_subset']={'way_counts_near_affected_origins':counts,'sha256':sha(subset)}
    for k,v in ds.items():p.loc[p.index[pos],'baseline_raw_'+k+'_m']=v
    # No substitute presented as identical to dated source. Probe current data only if the
    # full baseline archive cannot be obtained. No public release or graph promotion.
    q=P/'full-road.osm.pbf'
    for label,url in [('exact_dated',source['source_url']),('current_comparison','https://download.geofabrik.de/europe/portugal-latest.osm.pbf')]:
        try:
            subprocess.run(['curl','-fLsS','--connect-timeout','20','--max-time','420','--retry','1','-o',str(q),url],check=True)
            if label=='exact_dated':verified(q,source['source_bytes'],source['source_sha256'])
            ds,counts=road_probe(q,orig[affected]);rawqa['full_road_probe']={'state':'PASS','temporal_relation':label,'url':url,'bytes':q.stat().st_size,'sha256':sha(q),'way_counts_near_affected_origins':counts}
            for k,v in ds.items():p.loc[p.index[pos],'full_raw_'+k+'_m']=v
            break
        except Exception as e:
            rawqa.setdefault('attempts',[]).append({'temporal_relation':label,'state':'UNAVAILABLE_OR_FAILED','error_type':type(e).__name__});q.unlink(missing_ok=True)
    rawqa.setdefault('full_road_probe',{'state':'UNAVAILABLE','note':'No full source verified; filtered subset only. Do not assign absence to OSM.'})
    # Explicit distinction between evidence of excluded mapped ways and physical access.
    allrows.to_csv(OUT/'COS_origins_all_bgri.csv.gz',index=False,compression='gzip')
    p.to_csv(OUT/'origin_road_pilot.csv.gz',index=False,compression='gzip')
    summ=summarize(d,p,missing);summ.to_csv(OUT/'threshold_summary.csv',index=False)
    m=p[p.baseline_missing].groupby(['municipality_code','municipality_name'],dropna=False).agg(units=('bgri2021','count'),residents=('population_2021','sum')).reset_index()
    m.to_csv(OUT/'affected_municipalities.csv',index=False)
    # Report fallback counts separately; never assert improved coverage equals a validated route.
    report={'state':'CANDIDATE_AUDIT_NOT_STABILIZED','run_id':RUN,'code_commit':CODE,'pinned_baseline':BASE,'F68_manifest_pin':head,'missing_units':int(missing.sum()),'missing_residents':int(d.loc[missing,'population_2021'].sum()),'missing_inhabited_units':int((missing&(d.population_2021>0)).sum()),'COS_QA':cosqa,'COSc_QA':coscqa,'graph_QA':graphqa,'raw_road_probe':rawqa,'threshold_results':summ.to_dict('records'),'population_redistribution':False,'canonical_product_delta':0,'point_6':'HOLD_UNTIL_STABILIZATION','limitations':['COS is land use, not dwelling coordinates. COSc class 100 Artificializado includes artificialised surfaces, not a building footprint, dwelling, or population count.','2025 settlement morphology applied to 2021 census weights; no change to census counts.','Segment snap tests connector feasibility only, not lawful connecting path, continuous edge routing, barrier avoidance or validated facility times.','Full OSM comparison may be a newer vintage; candidate excluded ways need access/topology review.','No automatic expansion of the car graph, threshold change, or facility recomputation.']}
    (OUT/'audit_QA.json').write_bytes(js(report))
    # Preserve private evidence only; no source registry, published dataset or canonical production changes.
    zipf=P/'MN-SIG-ORIGIN-ROAD-AUDIT.zip'
    with zipfile.ZipFile(zipf,'w',zipfile.ZIP_DEFLATED) as z:
        for f in sorted(OUT.iterdir()):z.write(f,f.name)
    readback_private([zipf,OUT/'audit_QA.json'])
    # Public workflow logs only include aggregate execution state, not exact origin/road records.
    log('Private audit bundle verified; tag '+TAG+'; point 6 held')
if __name__=='__main__':main()

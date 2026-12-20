#!/usr/bin/env python3
"""Internal derivative. Native stop IDs, 2025 GHSL DEGURBA and F68 COS2025 independent.
No external producer requests; private release and append-only private manifest.
"""
import base64,csv,datetime,gzip,hashlib,io,json,math,os,pathlib,subprocess,time,zipfile
from collections import Counter,defaultdict
import numpy as np
import rasterio, shapely, mapbox_vector_tile
from shapely.geometry import Point,shape,box
from shapely.ops import transform
from shapely.strtree import STRtree
from pyproj import Transformer
R='r-sousa/EU-transp-weekly'; BR='mobilidade-norte-recovery-20260919'
PIN='37f0021e36c3539ef1271732c0090c5fbc1e2026'
RUN=os.environ['GITHUB_RUN_ID']; BASE='statistics/derived/gtfs-stop-territory'
OUT=pathlib.Path('stop-territory'); OUT.mkdir(exist_ok=True)
WORK=pathlib.Path('inputs');WORK.mkdir(exist_ok=True)
def gh(*a):return subprocess.check_output(['gh',*a])
def digest(b):return hashlib.sha256(b).hexdigest()
def getblob(h,sha=None):
    b=base64.b64decode(gh('api',f'repos/{R}/git/blobs/{h}','--jq','.content'))
    if sha:assert digest(b)==sha,(h,'hash')
    return b
def get(path,pin=PIN):
    return base64.b64decode(gh('api',f'repos/{R}/contents/{path}?ref={pin}','--jq','.content'))
def writejson(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def rows(b,compressed=True):
    return list(csv.DictReader(io.StringIO((gzip.decompress(b) if compressed else b).decode('utf-8-sig'))))
def dump(p,v):
    fields=list(dict.fromkeys(k for r in v for k in r))
    op=gzip.open if p.suffix=='.gz' else open
    with op(p,'wt',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fields);w.writeheader();w.writerows(v)
def release(tag,pattern,out):
    gh('release','download',tag,'--repo',R,'--pattern',pattern,'--output',str(out))
def seconds(t):
    try:h,m,s=map(int,t.split(':'));return h*3600+m*60+s
    except (ValueError,AttributeError):return None
SRC='statistics/derived/public-transport-supply'
man=json.loads(get(SRC+'/manifest.json')); idx=json.loads(get(man['source_lineage']))
d={i['local']:i for i in idx['source_inputs']}
def input_(name):
    a=d[name];p=WORK/name;p.parent.mkdir(parents=True,exist_ok=True)
    if not p.exists():
        # git SHA is whole reconstructed file; multipart requires pinned paths.
        if len(a['repo_paths'])==1:b=getblob(a['git_sha'],a['sha256'])
        else:b=b''.join(get(path,idx['parent_commit']) for path in a['repo_paths'])
        assert digest(b)==a['sha256'],name;p.write_bytes(b)
    return p.read_bytes()
# Restore every preserved GTFS archive; source-native registry IDs remain separate.
prior=[]
for a in man['assets']:
    if 'stop-inventory-gtfs-' in a['path']:prior+=rows(getblob(a['git_blob_sha'],a['sha256']))
priorref={(r['feed'],r['stop_id']):r for r in prior}
assert len(priorref)==len(prior)
A1='statistics/recovery-20260920/G09/20261216-gtfs-coverage-audit/archive-index.json'
A2='statistics/recovery-20260920/G09/20261216-normalization-accessibility-pilot/archive-index.json'
archives=json.loads(get(A1))['archives']|json.loads(get(A2))['new_original_archives']
days=['2026-12-15','2026-12-16','2026-12-12','2026-12-13','2026-12-19','2026-12-20']
events=defaultdict(list);scope={};inv=[];edition_qa={};reference_days={};ref={}
feedid={r['feed']:r['source_set_id'] for r in prior}
def restore(feed):
    a=archives[feed]; pp=sorted(a['parts'],key=lambda x:x['offset'])
    b=b''.join(getblob(x['git_blob_sha']) for x in pp)
    assert len(b)==a['bytes'] and digest(b)==a['sha256'],feed
    return b,a['sha256']
def ziter(z,n):
    # Source GTFS may use nested archive members; a single unambiguous exact basename only.
    names=[s for s in z.namelist() if s.rsplit('/',1)[-1].lower()==n+'.txt']
    if not names:return
    assert len(names)==1,(n,names)
    with z.open(names[0]) as p:
        yield from csv.DictReader(io.TextIOWrapper(p,encoding='utf-8-sig',newline=''))
def gtable(z,n):return list(ziter(z,n))
def active_dates(cal,exc,trips,info):
    dayids={};cov={}
    for date in days:
        ds=date.replace('-','');dw=datetime.date.fromisoformat(date).strftime('%A').lower()
        covered=any(r['start_date']<=ds<=r['end_date'] for r in cal) or any(r['date']==ds for r in exc)
        if info and any((v.get('feed_start_date') and ds<v['feed_start_date']) or (v.get('feed_end_date') and ds>v['feed_end_date']) for v in info):covered=False
        active={r['service_id'] for r in cal if r['start_date']<=ds<=r['end_date'] and r[dw]=='1'}
        for r in exc:
            if r['date']==ds:
                if r['exception_type']=='1':active.add(r['service_id'])
                elif r['exception_type']=='2':active.discard(r['service_id'])
        ids={r['trip_id'] for r in trips if r['service_id'] in active}
        cov[date]=bool(covered and ids);dayids[date]=ids if cov[date] else set()
    return dayids,cov
def process(feed,cal,exc,trips,ev,stops,routes,hash_,info=None,freq=()):
    # Retain exact registry stop IDs of boarding platforms; no stations/entrances merged.
    ids={r['stop_id']:r for r in stops if str(r.get('location_type','') or '0')=='0'}
    assert len(ids)==sum(str(r.get('location_type','') or '0')=='0' for r in stops),feed
    route_map={r['route_id']:r for r in routes}
    if feed=='CP':
        trips=[r for r in trips if str(route_map.get(r['route_id'],{}).get('route_type')) in {'2',*map(str,range(100,118))}]
    broken_routes=sum(r['route_id'] not in route_map for r in trips)
    trips=[r for r in trips if r['route_id'] in route_map]
    eligible={r['trip_id'] for r in trips}
    dayids,cov=active_dates(cal,exc,trips,info or [])
    freqids={r['trip_id'] for r in freq}
    for date in days:
        if freqids & dayids[date]:
            cov[date]=False;dayids[date]=set();scope[feed,date]='NV_ACTIVE_FREQUENCY_TEMPLATES_NOT_EXPANDED'
        else:scope[feed,date]='VERIFIED_FULL_EDITION_DATE' if cov[date] else 'NV_NO_ACTIVE_TEMPLATE_OR_COVERAGE'
    inverse=defaultdict(list)
    for date,tt in dayids.items():
        for t in tt:inverse[t].append(date)
    bad=Counter();matched=Counter();ever=set()
    for r in ev:
        tid=r['trip_id'];sid=r['stop_id']
        if tid not in eligible:bad['noneligible_or_orphan_trip_event']+=1;continue
        if sid not in ids:bad['absent_or_nonboarding_stop_event']+=1;continue
        if str(r.get('pickup_type','') or '0')!='0':continue
        sec=seconds(r.get('departure_time',''))
        if sec is None:bad['missing_departure_time']+=1;continue
        ever.add(sid)
        for date in inverse.get(tid,[]):
            events[feed,sid,date].append(sec);matched[date]+=1
    # Incomplete source integrity scoped to known valid matched subset, no completeness claim.
    for date in days:
        if cov[date] and not matched[date]:
            scope[feed,date]='NV_NO_MATCHED_REGULAR_DEPARTURES';cov[date]=False
        elif cov[date] and (broken_routes or bad['absent_or_nonboarding_stop_event'] or bad['missing_departure_time'] or feed in ('UNIR','UNIR_UT3')):
            scope[feed,date]='VERIFIED_MATCHED_SUBSET_DATE'
    if cov[days[0]]:reference_days[feed]=days[0]
    elif cov[days[1]]:reference_days[feed]=days[1]
    else:reference_days[feed]=''
    for sid,z in ids.items():
        # A CP stop only enters rail statistics if the preserved rail trip templates actually serve it.
        old=priorref.get((feed,sid),{})
        r=dict(source_set_id=feedid[feed],feed=feed,stop_id=sid,stop_name=z.get('stop_name',''),longitude=z.get('stop_lon',''),latitude=z.get('stop_lat',''),native_location_type=z.get('location_type',''),parent_station=z.get('parent_station',''),source_archive_sha256=hash_,registry_evidence='REGULAR_BOARDING_TEMPLATE' if sid in ever else 'REGISTRY_NO_REGULAR_BOARDING_TEMPLATE',prior_G16_reference=int(bool(old)),reference_day=reference_days[feed])
        inv.append(r);ref[feed,sid]=r
    edition_qa[feed]=dict(native_stop_registry=len(stops),boarding_platforms=len(ids),boarding_template_stops=len(ever),native_reference_day=reference_days[feed],source_archive_sha256=hash_,missing_route_templates=broken_routes,excluded_event_counts=dict(bad),matched_regular_events_by_date=dict(matched))
    print('Restored',feed,edition_qa[feed],flush=True)
for feed in sorted(feedid):
    if feed=='Metro_Porto':
        b=input_('g09/refresh/metro-current.zip');hash_=digest(b)
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            process(feed,gtable(z,'calendar'),gtable(z,'calendar_dates'),gtable(z,'trips'),ziter(z,'stop_times'),gtable(z,'stops'),gtable(z,'routes'),hash_,gtable(z,'feed_info'),gtable(z,'frequencies'))
    elif feed=='Tamega_Sousa':
        names=('calendar','calendar_dates','trips','stop_times','stops','routes','feed_info')
        # F219 road-only native-normalized partition preserves original calendar/stop_times; not raw mixed-mode feed.
        bb={n:input_('g09/f219/road-'+n+'.csv.gz') for n in names}
        hash_=digest(''.join(digest(bb[n]) for n in names).encode())
        process(feed,*[rows(bb[n]) for n in names[:6]],hash_,rows(bb['feed_info']))
    else:
        b,hash_=restore(feed)
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            process(feed,gtable(z,'calendar'),gtable(z,'calendar_dates'),gtable(z,'trips'),ziter(z,'stop_times'),gtable(z,'stops'),gtable(z,'routes'),hash_,gtable(z,'feed_info'),gtable(z,'frequencies'))
assert len(ref)==len(inv)
print('Full stop registries',len(inv),'Prior G16',len(prior),'Reference days',reference_days,flush=True)
# Exact native F66 CAOP municipal geometry, 2025 edition, using the validated 86 municipality crosswalk.
municip=json.loads(pathlib.Path(__file__).with_name('mn_carta_norte_municipalities.json').read_text())
muns={str(m['municipality_code']):m for m in municip};assert len(muns)==86
caop=WORK/'f66-features.geojson';release('mn-src-f66-739d9b5aa830c8e6d9d8','features.geojson',caop)
assert digest(caop.read_bytes())=='892c5d7ea10d5d488c21223f74e6b98377d52ae4c6255baca21673e6b0064d38'
g=json.loads(caop.read_bytes());mge=[];codes=[]
for f in g['features']:
    c=str(f['properties']['dico']).zfill(4)
    if c in muns:mge.append(shapely.make_valid(shape(f['geometry'])));codes.append(c)
assert len(set(codes))==86,len(set(codes))
tree=STRtree(mge)
t3763=Transformer.from_crs(4326,3763,always_xy=True);tweb=Transformer.from_crs(3763,3857,always_xy=True);tnative=Transformer.from_crs(3857,3763,always_xy=True)
raster=WORK/'degurba.tif';raster.write_bytes(getblob('f041bbba43bc1edab7ccc8627f58accad7e5d4f9','164c18ea71d8f5308c10658a2b0b4e7759653d444960aa012c2049abed37189e'))
classes={30:'urban',23:'urban',22:'urban',21:'periurban',13:'rural',12:'rural',11:'rural',10:'water'}
points={}; bytile=defaultdict(list); half=20037508.342789244;ts=2*half/2048
def tile(x,y):return math.floor((x+half)/ts),math.floor((half-y)/ts)
def tilebounds(x,y):
    xmin=-half+x*ts;ymax=half-y*ts;return xmin,ymax
with rasterio.open(raster) as ds:
    tr=Transformer.from_crs(4326,ds.crs,always_xy=True); arr=ds.read(1);assert ds.shape==(161,230)
    for r in inv:
        r.update(gtfs_snapshot='2026-12-16',degurba_epoch=2025,degurba_edition='GHSL-WUP-R2025A-modelled',cos_edition='COS2025v1-S2-DGT-OGC-MVT-Z11',cos_buffer_m=300)
        k=(r['feed'],r['stop_id']); r['regular_departures_reference_day']=len(events[k[0],k[1],r['reference_day']]) if r['reference_day'] else 0
        try:
            lon,lat=float(r['longitude']),float(r['latitude'])
            assert math.isfinite(lon) and math.isfinite(lat) and -180<=lon<=180 and -90<=lat<=90
        except (ValueError,TypeError,AssertionError):
            r['territory_status']='MISSING_OR_INVALID_COORDINATE';continue
        a=Point(lon,lat); hit=tree.query(a,predicate='covered_by')
        if not len(hit):
            r['territory_status']='OUTSIDE_PT11_CAOP2025';continue
        if len(hit)!=1:
            r['territory_status']='BOUNDARY_AMBIGUOUS';continue
        c=codes[int(hit[0])]; r['municipality_code']=c;r['nuts3_code']=muns[c].get('nuts3_code','')
        x,y=tr.transform(lon,lat);i,j=ds.index(x,y)
        if not (0<=i<ds.height and 0<=j<ds.width):r['territory_status']='OUTSIDE_GRID';continue
        v=int(arr[i,j]);r['degurba_native_code']=v;r['degurba_cell_row']=i;r['degurba_cell_col']=j
        r['territorial_class']=classes.get(v,'missing')
        r['territory_status']='OK' if v in classes and v!=10 else 'WATER_OR_NODATA'
        # Duplicated coordinates across feeds reuse geometry but IDs remain independent.
        q=(lon,lat)
        if q in points:points[q]['rows'].append(r);continue
        p=Point(*t3763.transform(lon,lat)); buf=p.buffer(300,quad_segs=12)
        # Project actual buffer exterior to determine all relevant tile cores.
        wb=transform(tweb.transform,buf); x0,y0,x1,y1=wb.bounds; a,b0=tile(x0,y1); b1,b=tile(x1,y0)
        points[q]=dict(p=p,buf=buf,rows=[r],n1=defaultdict(float),n4=defaultdict(float),pt=set(),labels={},tile_missing=False)
        for tx in range(a,b1+1):
            for ty in range(b0,b+1):bytile[tx,ty].append(q)
print('Geography',dict(Counter(r['territory_status'] for r in inv)),'unique points',len(points),'tiles',len(bytile),flush=True)
receipt=json.loads(get('statistics/source-sets/F68/editions/COS2025v1-S2/ogc-mvt-z11/acquisition-receipt.json'))
assert receipt['state']=='PASS_PRIVATE_ANALYTICAL_MVT_REPRESENTATION' and receipt['edition']=='COS2025v1-S2'
records={(r['x'],r['y']):r for r in receipt['tile_records']};needed=set(bytile);processed=set()
# Receipt packets are stored in the same order as tile records, 30 per packet.
for ip,packet in enumerate(receipt['packets']):
    chunk=receipt['tile_records'][ip*30:ip*30+packet['tiles']]
    use={(r['x'],r['y']) for r in chunk}&needed
    if not use:continue
    dest=WORK/packet['name'];release('mn-f68-cos2025-ogc-mvt-z11-v1',packet['name'],dest)
    assert digest(dest.read_bytes())==packet['sha256']
    with zipfile.ZipFile(dest) as z:
        for tx,ty in sorted(use):
            rec=records[tx,ty]; bb=z.read(rec['member']);assert digest(bb)==rec['sha256']
            processed.add((tx,ty))
            if not bb:continue
            layer=mapbox_vector_tile.decode(bb,default_options={'y_coord_down':True}).get('cos2025v1',{})
            extent=layer.get('extent',4096); xmin,ymax=tilebounds(tx,ty)
            core=box(0,0,extent,extent)
            geom=[];props=[]
            for f in layer.get('features',[]):
                if not f.get('geometry') or f['geometry']['type'] not in ('Polygon','MultiPolygon'):continue
                a=shapely.make_valid(shape(f['geometry'])).intersection(core)
                if a.is_empty or a.area==0:continue
                def project(x,y,z=None):return tnative.transform(xmin+ts*np.asarray(x)/extent,ymax-ts*np.asarray(y)/extent)
                a=shapely.make_valid(transform(project,a))
                if a.is_empty or a.area==0:continue
                geom.append(a);props.append(f['properties'])
            if not geom:continue
            st=STRtree(geom);ga=np.asarray(geom,dtype=object)
            for q in bytile[tx,ty]:
                o=points[q]; buf=o['buf'];ix=st.query(buf,predicate='intersects')
                if not len(ix):continue
                areas=shapely.area(shapely.intersection(ga[ix],buf))
                for ind,area in zip(ix,areas):
                    if area<=0:continue
                    p=props[int(ind)];n1=str(p['cos25v1_n1_c']);n4=str(p['cos25v1_n4_c'])
                    o['n1'][n1]+=float(area);o['n4'][n4]+=float(area);o['labels'][n1]=str(p['cos25v1_n1_l'])
                for ind in st.query(o['p'],predicate='covered_by'):
                    p=props[int(ind)];o['pt'].add((str(p['cos25v1_n1_c']),str(p['cos25v1_n4_c']),str(p['cos25v1_n4_l'])))
    dest.unlink();print('COS packet',ip+1,'tiles processed',len(processed),'of',len(needed),flush=True)
for xy,qs in bytile.items():
    if xy not in processed:
        for q in qs:points[q]['tile_missing']=True
for q,o in points.items():
    area=o['buf'].area;n1=o['n1'];n4=o['n4'];ratio=sum(n1.values())/area
    # Coastal/border buffers may have incomplete land coverage; do not normalize by covered area alone.
    status='MISSING_TILE' if o['tile_missing'] else 'OVERLAP_REVIEW' if ratio>1.02 else 'PARTIAL_COVERAGE' if ratio<.98 else 'OK'
    artificial=sum(v for c,v in n1.items() if 'artificial' in o['labels'][c].casefold())/area
    for r in o['rows']:
        r.update(cos_status=status,cos_buffer_coverage_ratio=round(ratio,5),cos_artificial_share_buffer=round(artificial,5) if ratio>0 else '',cos_n1_share_buffer=json.dumps({c:round(v/area,5) for c,v in sorted(n1.items())}),cos_n4_share_buffer=json.dumps({c:round(v/area,5) for c,v in sorted(n4.items())}),cos_n1_dominant=max(n1,key=n1.get) if n1 else '',cos_n1_dominant_label=o['labels'][max(n1,key=n1.get)] if n1 else '',cos_point_status='OK' if len(o['pt'])==1 else 'AMBIGUOUS' if o['pt'] else 'NO_POLYGON')
        if len(o['pt'])==1:r['cos_point_n1'],r['cos_point_n4'],r['cos_point_n4_label']=next(iter(o['pt']))
# Fixed cohort: regular weekday boarding events in PT11; rows with invalid geography retained separately.
cohort=[r for r in inv if r['territory_status']=='OK' and r['regular_departures_reference_day']>0]
groups=defaultdict(list);detail=[]
for r in cohort:
    k=(r['feed'],r['stop_id'])
    for date in days:
        st=scope[k[0],date]; v=events[k[0],k[1],date] if st.startswith('VERIFIED') else None
        e={'feed':k[0],'source_set_id':r['source_set_id'],'stop_id':k[1],'territorial_class':r['territorial_class'],'degurba_native_code':r['degurba_native_code'],'date':date,'reference_day':r['reference_day'],'weekday_label':'SCHOOL_TERM_WEEKDAY' if date==days[0] else 'HOLIDAY_PERIOD_WEEKDAY' if date==days[1] else 'SCHOOL_TERM_SATURDAY' if date==days[2] else 'SCHOOL_TERM_SUNDAY' if date==days[3] else 'HOLIDAY_PERIOD_SATURDAY' if date==days[4] else 'HOLIDAY_PERIOD_SUNDAY','coverage':st}
        if v is not None:
            inside=sorted(set(x for x in v if 25200<=x<=75600));edges=[25200]+inside+[75600]
            e.update(departures=len(v),departures_07_21=sum(25200<=x<=75600 for x in v),max_gap_minutes=max(b-a for a,b in zip(edges,edges[1:]))/60,no_departure_07_21=int(not inside))
        detail.append(e);groups[k[0],r['territorial_class'],date].append(e)
agg=[]
for (feed,cls,date),rr in sorted(groups.items()):
    valid=[r for r in rr if r['coverage'].startswith('VERIFIED')]
    a=dict(feed=feed,territorial_class=cls,date=date,reference_day=reference_days[feed],reference_stop_count=len(rr),valid_stop_count=len(valid),coverage=rr[0]['coverage'])
    if len(valid)==len(rr):
        g=[r['max_gap_minutes'] for r in valid];n=len(valid);total=sum(r['departures'] for r in valid)
        a.update(regular_departures=total,departures_per_reference_stop=total/n,gap_p50_min=float(np.percentile(g,50)),gap_p90_min=float(np.percentile(g,90)),share_gap_ge_120=sum(x>=120 for x in g)/n,share_gap_ge_240=sum(x>=240 for x in g)/n,share_no_departures_07_21=sum(r['no_departure_07_21'] for r in valid)/n)
    agg.append(a)
for a in agg:
    if 'regular_departures' not in a:continue
    refa=next(v for v in agg if v['feed']==a['feed'] and v['territorial_class']==a['territorial_class'] and v['date']==reference_days[a['feed']])
    if refa.get('regular_departures'):a['retention_vs_reference_weekday']=a['regular_departures']/refa['regular_departures']
dump(OUT/'stop-territory.csv.gz',inv);dump(OUT/'stop-day-cohort.csv.gz',detail);dump(OUT/'system-class-day.csv',agg)
s={'product_id':'MN-PT-STOP-TERRITORY','state':'INTERNAL_CANDIDATE_COMPUTED','run_id':RUN,'code_commit':os.environ['GITHUB_SHA'],'source_pin':PIN,'inventory_rows':len(inv),'reference_cohort':len(cohort),'territory_status':dict(Counter(r['territory_status'] for r in inv)),'cos_status':dict(Counter(r.get('cos_status','NOT_APPLICABLE') for r in inv)),'by_feed_class':[{ 'feed':f,'class':c,'stop_refs':n} for (f,c),n in sorted(Counter((r['feed'],r.get('territorial_class','UNCLASSIFIED')) for r in inv).items())],'feed_day_coverage':{f'{k[0]} {k[1]}':v for k,v in scope.items()},'cos_tiles_needed':len(needed),'cos_tiles_processed':len(processed),'unique_coordinate_buffers':len(points),'edition_qa':edition_qa,'reference_days':reference_days,'source_sets':['F68','F66',*sorted({r['source_set_id'] for r in inv})],'geography':'DGT F66 CAOP native 2025 municipality geometry; GHSL WUP R2025A native 1km modelled 2025; COS2025v1 S2 MVT z11 300m circular buffer EPSG3763','guards':['Native boarding-platform registry, source-edition scoped; comparison cohort active on 15 Dec school-term date, or fallback 16 Dec explicitly flagged; no physical deduplication','2026-12-16 is school holiday-period weekday, not school-term benchmark','Same preserved edition calendar comparisons for 12/13 and 19/20 December; genuinely missing coverage NV, never zero','CP rail route types only; UNIR partitions not additive; no STCP timepoint comparison','COS artificial share is land-use context, not point-based settlement typology; MVT quantized, not original GPKG','No public dissemination; internal analytical candidate']}
writejson(OUT/'summary.json',s);print(json.dumps(s,ensure_ascii=False),flush=True)
assert len(inv)==len(ref) and cohort and len(processed)==len(needed)
tag='mn-pt-stop-territory-'+RUN;bundle=OUT/'MN-PT-STOP-TERRITORY.zip'
with zipfile.ZipFile(bundle,'w',compression=zipfile.ZIP_DEFLATED) as z:
    for p in sorted(OUT.iterdir()):
        if p!=bundle:z.write(p,p.name)
gh('release','create',tag,str(bundle),str(OUT/'summary.json'),'--repo',R,'--target',BR,'--prerelease','--title','MN PT stop territorial classification — full-edition calendar candidate','--notes','Private derivative: native full GTFS registry and fixed weekday cohort across school and interruption dates; GHSL DEGURBA 2025 and COS2025 buffer; no public dissemination.')
# Read back exact private release.
check=WORK/'readback.zip';release(tag,bundle.name,check);assert digest(check.read_bytes())==digest(bundle.read_bytes())
manifest={**s,'release_tag':tag,'release_url':f'https://github.com/{R}/releases/tag/{tag}','assets':[{'name':bundle.name,'sha256':digest(bundle.read_bytes()),'bytes':bundle.stat().st_size},{'name':'summary.json','sha256':digest((OUT/'summary.json').read_bytes())}],'publication_authorized':False}
p=BASE+'/'+RUN+'/manifest.json'
gh('api','--method','PUT',f'repos/{R}/contents/{p}','-f','message=Register internal candidate GTFS stop territorial derivative','-f','branch='+BR,'-f','content='+base64.b64encode(json.dumps(manifest,ensure_ascii=False,indent=2).encode()).decode())
print('REGISTERED',p,tag,flush=True)

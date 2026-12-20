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
inv=[]
for a in man['assets']:
    if 'stop-inventory-gtfs-' in a['path']:inv+=rows(getblob(a['git_blob_sha'],a['sha256']))
assert len({(r['feed'],r['stop_id']) for r in inv})==len(inv)
ref={(r['feed'],r['stop_id']):r for r in inv}
print('G16 scope stop refs',len(inv),flush=True)
days=['2026-12-16','2026-12-19','2026-12-20']
events=defaultdict(list); scope={}
# Selected weekday normalized records; no unverified weekend inference.
for feed in sorted({r['feed'] for r in inv}-{'Metro_Porto','Tamega_Sousa'}):
    t={r['trip_id']:r for r in rows(input_(f'g16/in/{feed}-trips.csv.gz'))}
    for r in rows(input_(f'g16/in/{feed}-events.csv.gz')):
        k=(feed,r['stop_id'])
        if k not in ref:continue
        if feed=='CP' and str(t[r['trip_id']]['route_type']) not in {'2',*map(str,range(100,118))}:continue
        if r['pickup_type'] not in ('','0'):continue
        events[feed,r['stop_id'],days[0]].append(int(r['departure_s_service_day']))
    scope[feed,days[0]]='VERIFIED_SELECTED_DATE'
    for date in days[1:]:scope[feed,date]='NV_NO_STOP_LEVEL_EVENTS_RESTORED'
def ztable(z,n):
    try:return rows(z.read(n+'.txt'),False)
    except KeyError:return []
def full(feed,cal,exc,trips,ev,feedinfo=None):
    if not cal and not exc:
        for date in days:scope[feed,date]='NV_NO_CALENDAR'
        return
    for date in days:
        ds=date.replace('-','');dw=datetime.date.fromisoformat(date).strftime('%A').lower()
        covered=any(r['start_date']<=ds<=r['end_date'] for r in cal) or any(r['date']==ds for r in exc)
        active={r['service_id'] for r in cal if r['start_date']<=ds<=r['end_date'] and r[dw]=='1'}
        for r in exc:
            if r['date']==ds:
                if r['exception_type']=='1':active.add(r['service_id'])
                elif r['exception_type']=='2':active.discard(r['service_id'])
        ids={r['trip_id'] for r in trips if r['service_id'] in active}
        # Active trip templates and bounded valid dates demonstrate date coverage.
        if not covered or not ids:
            scope[feed,date]='NV_NO_ACTIVE_TEMPLATE_OR_COVERAGE';continue
        scope[feed,date]='VERIFIED_FULL_EDITION_DATE'
        for r in ev:
            if r['trip_id'] not in ids or r['pickup_type'] not in ('','0'):continue
            k=(feed,r['stop_id']);sec=seconds(r['departure_time'])
            if k in ref and sec is not None:events[feed,r['stop_id'],date].append(sec)
with zipfile.ZipFile(io.BytesIO(input_('g09/refresh/metro-current.zip'))) as z:
    assert not ztable(z,'frequencies')
    full('Metro_Porto',*[ztable(z,k) for k in ('calendar','calendar_dates','trips','stop_times')])
full('Tamega_Sousa',*[rows(input_('g09/f219/road-'+k+'.csv.gz')) for k in ('calendar','calendar_dates','trips','stop_times')])
print('Stop-level day evidence', {f'{k[0]} {k[1]}':v for k,v in scope.items()},flush=True)
# Preserve G16 fixed inventory; geography from exact F207 GISCO with known scale limitation.
municip=json.loads(pathlib.Path(__file__).with_name('mn_carta_norte_municipalities.json').read_text())
muns={str(m['municipality_code']):m for m in municip};assert len(muns)==86
b=get('statistics/recovery-20260920/mn-intake/CP32-P008/gisco/LAU_RG_01M_2024_3035_PT.geojson.gz','94978e62c8ab604b0210ffd1e82f11ab7f478b7b')
assert digest(b)=='c74ddefc467a3b356efcf96602661098991596d8008c2db600bb3e1757dbe473'
g=json.loads(gzip.decompress(b)); mge=[];codes=[]
for f in g['features']:
    c=str(f['properties']['GISCO_ID'])[3:7]
    if c in muns:mge.append(shapely.make_valid(shape(f['geometry'])));codes.append(c)
assert len(set(codes))==86,len(set(codes))
tree=STRtree(mge);t3035=Transformer.from_crs(4326,3035,always_xy=True)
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
        k=(r['feed'],r['stop_id']); r['regular_departures_reference_day']=len(events[k[0],k[1],days[0]])
        try:
            lon,lat=float(r['longitude']),float(r['latitude'])
            assert math.isfinite(lon) and math.isfinite(lat) and -180<=lon<=180 and -90<=lat<=90
        except (ValueError,TypeError,AssertionError):
            r['territory_status']='MISSING_OR_INVALID_COORDINATE';continue
        a=Point(*t3035.transform(lon,lat)); hit=tree.query(a,predicate='covered_by')
        if not len(hit):
            r['territory_status']='OUTSIDE_PT11_OR_EDGE_1M';continue
        if len(hit)!=1:
            r['territory_status']='BOUNDARY_AMBIGUOUS';continue
        c=codes[int(hit[0])]; r['municipality_code']=c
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
        e={'feed':k[0],'source_set_id':r['source_set_id'],'stop_id':k[1],'territorial_class':r['territorial_class'],'degurba_native_code':r['degurba_native_code'],'date':date,'weekday_label':'HOLIDAY_PERIOD_WEEKDAY' if date==days[0] else 'SATURDAY' if date==days[1] else 'SUNDAY','coverage':st}
        if v is not None:
            inside=sorted(set(x for x in v if 25200<=x<=75600));edges=[25200]+inside+[75600]
            e.update(departures=len(v),departures_07_21=sum(25200<=x<=75600 for x in v),max_gap_minutes=max(b-a for a,b in zip(edges,edges[1:]))/60,no_departure_07_21=int(not inside))
        detail.append(e);groups[k[0],r['territorial_class'],date].append(e)
agg=[]
for (feed,cls,date),rr in sorted(groups.items()):
    valid=[r for r in rr if r['coverage'].startswith('VERIFIED')]
    a=dict(feed=feed,territorial_class=cls,date=date,reference_stop_count=len(rr),valid_stop_count=len(valid),coverage=rr[0]['coverage'])
    if len(valid)==len(rr):
        g=[r['max_gap_minutes'] for r in valid];n=len(valid);total=sum(r['departures'] for r in valid)
        a.update(regular_departures=total,departures_per_reference_stop=total/n,gap_p50_min=float(np.percentile(g,50)),gap_p90_min=float(np.percentile(g,90)),share_gap_ge_120=sum(x>=120 for x in g)/n,share_gap_ge_240=sum(x>=240 for x in g)/n,share_no_departures_07_21=sum(r['no_departure_07_21'] for r in valid)/n)
    agg.append(a)
for a in agg:
    if 'regular_departures' not in a:continue
    refa=next(v for v in agg if v['feed']==a['feed'] and v['territorial_class']==a['territorial_class'] and v['date']==days[0])
    if refa.get('regular_departures'):a['retention_vs_reference_weekday']=a['regular_departures']/refa['regular_departures']
dump(OUT/'stop-territory.csv.gz',inv);dump(OUT/'stop-day-cohort.csv.gz',detail);dump(OUT/'system-class-day.csv',agg)
s={'product_id':'MN-PT-STOP-TERRITORY','state':'INTERNAL_CANDIDATE_COMPUTED','run_id':RUN,'code_commit':os.environ['GITHUB_SHA'],'source_pin':PIN,'inventory_rows':len(inv),'reference_cohort':len(cohort),'territory_status':dict(Counter(r['territory_status'] for r in inv)),'cos_status':dict(Counter(r.get('cos_status','NOT_APPLICABLE') for r in inv)),'by_feed_class':[{ 'feed':f,'class':c,'stop_refs':n} for (f,c),n in sorted(Counter((r['feed'],r.get('territorial_class','UNCLASSIFIED')) for r in inv).items())],'feed_day_coverage':{f'{k[0]} {k[1]}':v for k,v in scope.items()},'cos_tiles_needed':len(needed),'cos_tiles_processed':len(processed),'unique_coordinate_buffers':len(points),'source_sets':['F68','F207',*sorted({r['source_set_id'] for r in inv})],'geography':'GISCO LAU 2024 1:1M PT11 municipalities; edge uncertainty; GHSL WUP R2025A native 1km modelled 2025; COS2025v1 S2 MVT z11 300m circular buffer EPSG3763','guards':['G16 stop inventory of selected day, not entire stops.txt registry; no physical deduplication','2026-12-16 is school holiday-period weekday, not school-term benchmark','Weekend computed only for restored full-date editions; other rows NV, never zero','CP rail route types only; UNIR partitions not additive; no STCP timepoint comparison','COS artificial share is land-use context, not point-based settlement typology; MVT quantized, not original GPKG','No public dissemination; internal analytical candidate']}
writejson(OUT/'summary.json',s);print(json.dumps(s,ensure_ascii=False),flush=True)
assert len(inv)==len(ref) and cohort and len(processed)==len(needed)
tag='mn-pt-stop-territory-'+RUN;bundle=OUT/'MN-PT-STOP-TERRITORY.zip'
with zipfile.ZipFile(bundle,'w',compression=zipfile.ZIP_DEFLATED) as z:
    for p in sorted(OUT.iterdir()):
        if p!=bundle:z.write(p,p.name)
gh('release','create',tag,str(bundle),str(OUT/'summary.json'),'--repo',R,'--target',BR,'--prerelease','--title','MN PT stop territorial classification — internal candidate','--notes','Private derivative: native GTFS reference inventory; GHSL DEGURBA 2025 and COS2025 buffer; fixed weekday stop cohort. Partial calendar evidence; no public dissemination.')
# Read back exact private release.
check=WORK/'readback.zip';release(tag,bundle.name,check);assert digest(check.read_bytes())==digest(bundle.read_bytes())
manifest={**s,'release_tag':tag,'release_url':f'https://github.com/{R}/releases/tag/{tag}','assets':[{'name':bundle.name,'sha256':digest(bundle.read_bytes()),'bytes':bundle.stat().st_size},{'name':'summary.json','sha256':digest((OUT/'summary.json').read_bytes())}],'publication_authorized':False}
p=BASE+'/'+RUN+'/manifest.json'
gh('api','--method','PUT',f'repos/{R}/contents/{p}','-f','message=Register internal candidate GTFS stop territorial derivative','-f','branch='+BR,'-f','content='+base64.b64encode(json.dumps(manifest,ensure_ascii=False,indent=2).encode()).decode())
print('REGISTERED',p,tag,flush=True)

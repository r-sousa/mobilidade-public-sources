#!/usr/bin/env python3
"""DGT COS2025 MVT analytical representation only; preserve in private release."""
import os, math, time, json, hashlib, pathlib, urllib.request, urllib.parse, urllib.error, zipfile, shutil
import mapbox_vector_tile
from shapely.geometry import shape, Point
from shapely.ops import transform, unary_union
from shapely import make_valid
from pyproj import Transformer
from mn_f68_cos2025_refresh import call, gh, sha, js, contents, DATE, REPO, BRANCH, TOKEN, RUN, CODE
BASE='https://ogcapi.dgterritorio.gov.pt/collections/cos2025v1'
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'f68-cos2025-mvt';P.mkdir(exist_ok=True)
Z=11
TAG='mn-f68-cos2025-ogc-mvt-z11-v1'
ROOT='statistics/source-sets/F68/editions/COS2025v1-S2/ogc-mvt-z11'
CRS='http://www.opengis.net/def/crs/EPSG/0/3763'
half=20037508.342789244
t_wgs=Transformer.from_crs(4326,3857,always_xy=True)
t_native=Transformer.from_crs(3857,3763,always_xy=True)
t_back=Transformer.from_crs(3763,4326,always_xy=True)
last=0
def request(url,accept='application/json',limit=100_000_000):
    global last
    for attempt in range(4):
        time.sleep(max(0,(5 if not attempt else 20*attempt)-(time.monotonic()-last)))
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers={'Accept':accept,'User-Agent':'Mobilidade Norte F68 analytical source acquisition'}),timeout=90) as r:
                body=r.read(limit+1);assert len(body)<=limit, 'response size limit'
                return body,r.status,dict(r.headers)
        except (urllib.error.HTTPError,urllib.error.URLError,TimeoutError) as e:
            code=getattr(e,'code',None)
            if code is not None and code not in (429,500,502,503,504):raise
            print('Source retry',attempt+1,code or type(e).__name__,flush=True)
            if attempt==3:raise
        finally:last=time.monotonic()
def tile_xy(x,y,z):
    s=2*half/(2**z);return math.floor((x+half)/s),math.floor((half-y)/s)
def bounds(x,y,z):
    s=2*half/(2**z);return -half+x*s,half-y*s,s
def get_tile(z,x,y):
    url=BASE+f'/tiles/WebMercatorQuad/{z}/{y}/{x}?f=mvt'
    b,status,h=request(url,'application/vnd.mapbox-vector-tile, application/x-protobuf, */*',35_000_000)
    if status==204:
        assert not b
        return b,[],status
    assert status==200 and ('mapbox-vector-tile' in h.get('Content-Type','').lower() or 'protobuf' in h.get('Content-Type','').lower()),(status,h.get('Content-Type'))
    if not b:return b,[],status
    d=mapbox_vector_tile.decode(b,default_options={'y_coord_down':True})
    assert not(set(d)-{'cos2025v1'}),list(d)
    f=d.get('cos2025v1',{}).get('features',[])
    required={'id','ogc_fid','area_ha',*[f'cos25v1_n{i}_{s}' for i in range(1,5) for s in ('c','l')]}
    assert all(required<=set(o.get('properties',{})) for o in f),'missing source fields'
    e=d.get('cos2025v1',{}).get('extent',4096)
    return b,[(o,e) for o in f],status
def geometries(rows,z,x,y):
    xmin,ymax,s=bounds(x,y,z)
    for o,e in rows:
        def coord(x,y,z=None):return t_native.transform(xmin+s*x/e,ymax-s*y/e)
        if o.get('geometry') and o['geometry']['type'] in ('Polygon','MultiPolygon'):
            yield transform(coord,shape(o['geometry'])),o['properties']
def profile(rows,window):
    from collections import defaultdict
    n1=defaultdict(float);n4=defaultdict(float);a=[]
    for g,p in rows:
        if not g.is_valid:g=make_valid(g)
        i=g.intersection(window)
        if i.is_empty or i.area==0:continue
        assert p.get('cos25v1_n1_c') is not None and p.get('cos25v1_n4_c') is not None
        a.append(i);n1[str(p['cos25v1_n1_c'])]+=i.area/window.area;n4[str(p['cos25v1_n4_c'])]+=i.area/window.area
    return {'coverage':unary_union(a).area/window.area if a else 0,'total':sum(n1.values()),'n1':dict(n1),'n4':dict(n4)}
def tv(a,b,k):return sum(abs(a[k].get(j,0)-b[k].get(j,0)) for j in set(a[k])|set(b[k]))/2
def gate():
    cases=[('Porto',-8.61,41.15),('Braga',-8.42,41.55),('Famalicao',-8.52,41.41),('Guimaraes',-8.29,41.44),('Matosinhos',-8.69,41.20),('Vila_Real',-7.74,41.30),('Rural_Transmontano',-7.35,41.72),('Douro',-7.78,41.16)]
    out=[]
    for name,lon,lat in cases:
        try:
            fx,fy=t_wgs.transform(lon,lat);x14,y14=tile_xy(fx,fy,14);xmin,ymax,s=bounds(x14,y14,14)
            mx,my=xmin+s/2,ymax-s/2;window=Point(*t_native.transform(mx,my)).buffer(300,quad_segs=32)
            bb=t_back.transform_bounds(*window.bounds,densify_pts=21)
            q=urllib.parse.urlencode({'f':'json','limit':100,'bbox':','.join(map(str,bb)),'crs':CRS})
            b,_,h=request(BASE+'/items?'+q);assert CRS in h.get('Content-Crs',''),'reference CRS mismatch'
            d=json.loads(b);f=d['features'];assert d.get('numberMatched')==len(f)>0,'incomplete reference page'
            ref=profile(((shape(o['geometry']),o['properties']) for o in f),window);assert ref['coverage']>=.98,'reference coverage below 98%'
            x,y=tile_xy(mx,my,Z);_,rows,_=get_tile(Z,x,y);p=profile(geometries(rows,Z,x,y),window)
            row={'site':name,'reference_count':len(f),'tile_count':len(rows),'reference_coverage':ref['coverage'],'tile_coverage':p['coverage'],'tile_overlap_sum':p['total'],'n1_tv':tv(ref,p,'n1'),'n4_tv':tv(ref,p,'n4')}
            row['pass']=abs(p['coverage']-ref['coverage'])<=.01 and abs(p['total']-1)<=.02 and row['n1_tv']<=.01 and row['n4_tv']<=.02
            out.append(row);print('QA',json.dumps(row),flush=True)
        except Exception as e:
            out.append({'site':name,'inconclusive':str(e)[:160]});print('QA inconclusive',name,str(e)[:160],flush=True)
    valid=[r for r in out if 'pass' in r]
    assert len(valid)>=4 and all(r['pass'] for r in valid) and any(r['site']=='Porto' for r in valid) and any(r['site']=='Rural_Transmontano' for r in valid), 'insufficient or failing zoom-11 fidelity tests; no bulk acquisition'
    return out
def private_release():
    assert TOKEN and call('GET','')['private'] is True
    try:rel=call('GET','/releases/tags/'+TAG)
    except urllib.error.HTTPError as ex:
        if ex.code!=404:raise
        gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','F68 COS2025 official MVT z11 — analytical source staging','--notes','Private release; official DGT COS2025 MVT representation. Incomplete until final receipt. Not original GeoPackage, not canonical observations, not public dissemination.')
        rel=call('GET','/releases/tags/'+TAG)
    return rel
def download(name,dest):
    dest.mkdir(exist_ok=True)
    gh('release','download',TAG,'--repo',REPO,'--pattern',name,'--dir',str(dest),'--clobber')
    return dest/name
def upload_verified(path):
    gh('release','upload',TAG,str(path),'--repo',REPO)
    q=download(path.name,P/'verify');assert sha(q)==sha(path) and q.stat().st_size==path.stat().st_size;q.unlink()
def read_packet(p,expected):
    with zipfile.ZipFile(p) as z:
        assert z.testzip() is None
        j=json.loads(z.read('packet.json'));assert j['edition']=='COS2025v1-S2' and j['zoom']==Z
        assert [(a['x'],a['y']) for a in j['tiles']]==expected
        for a in j['tiles']:
            b=z.read(a['member']);assert len(b)==a['bytes'] and hashlib.sha256(b).hexdigest()==a['sha256']
        return j
def packet(expected,path):
    records=[]
    with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for x,y in expected:
            b,rows,status=get_tile(Z,x,y)
            member=f'{Z}/{x}/{y}.mvt';z.writestr(member,b)
            records.append({'x':x,'y':y,'status':status,'member':member,'bytes':len(b),'sha256':hashlib.sha256(b).hexdigest(),'fragments':len(rows)})
            print('TILE',x,y,len(rows),len(b),flush=True)
        z.writestr('packet.json',js({'edition':'COS2025v1-S2','zoom':Z,'crs':'EPSG:3857','tiles':records}))
    return read_packet(path,expected)
def register(receipt):
    head=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
    m,_=contents('statistics/source-sets/F68/manifest.json',head)
    ed=m.setdefault('editions',{}).setdefault('COS2025v1-S2',{})
    ed.setdefault('representations',{})['DGT-OGC-MVT-Z11']={'state':'ANALYTICAL_SOURCE_REPRESENTATION_PRIVATE_PRESERVED','receipt':ROOT+'/acquisition-receipt.json','release_url':receipt['release_url'],'coverage':'mainland source extent, all intersecting tiles including empty tiles','source_geometry':'tile-clipped and quantized EPSG:3857; not native original archive','consumer_projection':'EPSG:3763','reference_year':2025,'source_url':BASE}
    m['analytical_current_edition']='COS2025v1-S2'
    m['analytical_current_representation']='DGT-OGC-MVT-Z11'
    m['project_reuse']['analytical_lookup_path']=ROOT+'/acquisition-receipt.json'
    m['project_reuse']['analytical_edition']='COS2025v1-S2'
    files={'statistics/source-sets/F68/manifest.json':js(m),ROOT+'/acquisition-receipt.json':js(receipt)}
    for path in ['statistics/source-sets/index.json','statistics/catalogue-current.json']:
        o,_=contents(path,head)
        o['f68_cos2025_analytical_representation']={'source_set_id':'F68','edition':'COS2025v1-S2','representation':'DGT-OGC-MVT-Z11','receipt':ROOT+'/acquisition-receipt.json','release_tag':TAG,'original_archive_replaced':False,'canonical_spatial_feature_delta':0,'canonical_statistical_observation_delta':0,'publication_authorized':False}
        files[path]=js(o)
    import base64
    elems=[]
    for path,b in files.items():
        h=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
        sh=call('POST','/git/blobs',{'content':base64.b64encode(b).decode(),'encoding':'base64'})['sha'];assert sh==h
        elems.append(dict(path=path,mode='100644',type='blob',sha=sh))
    tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+head)['tree']['sha'],'tree':elems})['sha']
    c=call('POST','/git/commits',{'message':'F68: preserve official COS2025 MVT analytical edition; keep native archive separate','tree':tree,'parents':[head]})['sha']
    assert call('GET','/git/ref/heads/'+BRANCH)['object']['sha']==head,'branch advanced; private verified release retained'
    call('PATCH','/git/refs/heads/'+BRANCH,{'sha':c,'force':False})
    assert call('GET','/git/ref/heads/'+BRANCH)['object']['sha']==c
    return c
def main():
    assert TOKEN and call('GET','')['private']
    meta=json.loads(request(BASE+'?f=json',limit=1_000_000)[0])
    assert meta['id']=='cos2025v1' and CRS in meta['crs']
    bbox=meta['extent']['spatial']['bbox'][0]
    assert len(bbox)==4 and -10<bbox[0]<-9 and 36<bbox[1]<38 and -7<bbox[2]<-5 and 41<bbox[3]<43
    QA=gate()
    x0,y0=tile_xy(*t_wgs.transform(bbox[0],bbox[3]),Z)
    x1,y1=tile_xy(*t_wgs.transform(bbox[2],bbox[1]),Z)
    # Row-major north-to-south; whole official mainland bounding extent. Empty source responses explicitly stored.
    planned=[(x,y) for y in range(y0,y1+1) for x in range(x0,x1+1)]
    assert 500<len(planned)<1200
    rel=private_release();existing={a['name']:a for a in rel['assets']}
    packets=[];tiles=[]
    B=30
    for i in range(0,len(planned),B):
        expected=planned[i:i+B];p=P/f'F68-COS2025-z{Z}-packet-{i//B+1:03}.zip'
        if p.name in existing:
            p=download(p.name,P/'resume');j=read_packet(p,expected)
        else:
            j=packet(expected,p);upload_verified(p)
        packets.append({'name':p.name,'bytes':p.stat().st_size,'sha256':sha(p),'tiles':len(expected),'readback':'PASS'})
        tiles+=j['tiles'];p.unlink()
        print('CHECKPOINT',len(tiles),'/',len(planned),'source fragments',sum(t['fragments'] for t in tiles),flush=True)
    assert [(a['x'],a['y']) for a in tiles]==planned
    assert sum(a['fragments'] for a in tiles)>1_000_000
    receipt={'state':'PASS_PRIVATE_ANALYTICAL_MVT_REPRESENTATION','source_set_id':'F68','edition':'COS2025v1-S2','representation':'DGT-OGC-MVT-Z11','official_collection':BASE,'reference_year':2025,'tile_crs':'EPSG:3857','output_analysis_crs':'EPSG:3763','bbox':bbox,'zoom':Z,'tiles_expected':len(planned),'tiles_received':len(tiles),'nonempty_tiles':sum(a['fragments']>0 for a in tiles),'polygon_fragments_not_distinct_native_polygons':sum(a['fragments'] for a in tiles),'qa':QA,'packets':packets,'tile_records':tiles,'release_url':rel['html_url'],'run_id':RUN,'code_commit':CODE,'completed_at':DATE(),'original_gpkg_replaced':False,'canonical_spatial_feature_delta':0,'canonical_statistical_observation_delta':0,'publication_authorized':False,'limitations':'Tile geometries quantized/clipped; adjacent fragments must be clipped to exact non-overlapping tile footprints before area statistics. Source area_ha is original polygon area, not tile fragment; never sum it across tiles. Original ID retained. No 2023 data combined.'}
    p=P/'F68-COS2025-z11-completion-receipt.json';p.write_bytes(js(receipt))
    if p.name not in existing:upload_verified(p)
    else:
        q=download(p.name,P/'resume');old=json.loads(q.read_text());assert old['packets']==receipt['packets'] and old['tile_records']==receipt['tile_records'];receipt=old;q.unlink()
    c=register(receipt)
    print('F68_ANALYTICAL_REGISTERED',c,len(tiles),flush=True)
if __name__=='__main__':main()

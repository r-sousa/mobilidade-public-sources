#!/usr/bin/env python3
"""F18 three-profile derivation. Private input and output; no public data assets."""
import os, json, base64, hashlib, math, zipfile, pathlib, gc, urllib.error, csv, io, re
from array import array
from collections import Counter
import numpy as np
import osmium
from pyproj import Transformer
import shapely
from shapely.geometry import shape, box
import rasterio
from rasterio.features import rasterize
from affine import Affine
import mapbox_vector_tile
from numba import njit, prange
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from mn_f68_cos2025_refresh import call, gh, sha, js, contents, DATE, REPO, BRANCH, TOKEN, RUN, CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'f18-speed';P.mkdir(exist_ok=True)
METHOD='583bbc1ba370cd4f264abf91e42a4c8c1d3daa25'
COS='31e8c33b82cbe4d47ccee6e6c65ed128592f8108'
ROOT='statistics/derived/road-speed-profiles/v1.0'
METHOD_PATH='statistics/derived/road-speed-profiles/methodology-v1.0/scenario-config.json'
COS_PATH='statistics/source-sets/F68/editions/COS2025v1-S2/ogc-mvt-z11/acquisition-receipt.json'
COS_TAG='mn-f68-cos2025-ogc-mvt-z11-v1'
TAG='mn-f18-speed-profiles-v1-'+RUN
HALF=20037508.342789244
R_CODES={'1.2.1.2','1.2.2.1','1.3.1.1','1.3.1.2','1.3.2.1'}
I_CODES={'1.2.1.1','1.5.2.1','1.5.2.2','1.5.3.1','1.5.3.2'}
CATEGORIES=['unmapped','R','I','other_land','road','water']
CONTEXT=['unknown','rural','periurban','urban']
def log(s):print(s,flush=True)
def raw(path,ref):
    m=call('GET','/contents/'+path+'?ref='+ref)
    b=m if m.get('encoding')=='base64' else call('GET','/git/blobs/'+m['sha'])
    return base64.b64decode(b['content'])
def reassemble(meta,path):
    with open(path,'wb') as f:
        for i,p in enumerate(meta['parts']):
            b=raw(p['path'],METHOD)
            assert len(b)==p['bytes'] and hashlib.sha256(b).hexdigest()==p['sha256']
            f.write(b);log('Verified source part %d/%d'%(i+1,len(meta['parts'])))
    assert path.stat().st_size==meta['bytes'] and sha(path)==meta['sha256']
def reconstruct(pbf,cfg):
    speeds=cfg['baseline']['class_defaults_kmh']; names=list(speeds); ids={h:i for i,h in enumerate(names)}
    nodes={};nodeids=array('q');lon=array('d');lat=array('d');src=array('I');dst=array('I');sec=array('f')
    wayid=array('q');meters=array('f');seg=array('I');direction=array('b');classes=array('B');speed=array('f');provenance=array('B')
    barriers=set()
    def allowed(t):
        return t.get('motorcar',t.get('motor_vehicle',t.get('vehicle',t.get('access','')))) not in ('no','private','agricultural','forestry')
    def ix(n):
        k=n.ref
        if k not in nodes:
            nodes[k]=len(nodeids);nodeids.append(k);lon.append(n.location.lon);lat.append(n.location.lat)
        return nodes[k]
    def speed_tag(s):
        if not s:return None
        s=s.strip().lower()
        if s.endswith(' mph'):
            try:return float(s[:-4])*1.609344
            except:return None
        try:
            v=float(s);return v if 5<=v<=150 else None
        except:return None
    class Handler(osmium.SimpleHandler):
        def node(self,n):
            if n.tags.get('barrier') and not allowed(n.tags):barriers.add(n.id)
        def way(self,w):
            t=w.tags;h=t.get('highway')
            if h not in speeds or not allowed(t):return
            if h=='service' and t.get('service') in ('parking_aisle','driveway','drive-through'):return
            if t.get('area')=='yes':return
            o=t.get('oneway:motorcar',t.get('oneway',''))
            if o=='-1':forward,back=False,True
            elif o in ('yes','1','true') or (o not in ('no','0','false') and (h=='motorway' or t.get('junction') in ('roundabout','circular'))):forward,back=True,False
            else:forward,back=True,True
            base=speeds[h];general=speed_tag(t.get('maxspeed',''))
            ftag=speed_tag(t.get('maxspeed:forward',''));btag=speed_tag(t.get('maxspeed:backward',''))
            sf=min(base,ftag or general or base);sb=min(base,btag or general or base)
            wn=list(w.nodes)
            for k,(a,b) in enumerate(zip(wn,wn[1:])):
                if not a.location.valid() or not b.location.valid() or a.ref==b.ref or a.ref in barriers or b.ref in barriers:continue
                dx=(b.location.lon-a.location.lon)*111195*math.cos(math.radians((a.location.lat+b.location.lat)/2))
                dy=(b.location.lat-a.location.lat)*111195
                length=math.hypot(dx,dy)
                if length<.001:continue
                i,j=ix(a),ix(b)
                for ok,u,v,sgn,s,tag in [(forward,i,j,1,sf,ftag),(back,j,i,-1,sb,btag)]:
                    if not ok:continue
                    src.append(u);dst.append(v);sec.append(length*3.6/s);wayid.append(w.id);meters.append(length);seg.append(k);direction.append(sgn);classes.append(ids[h]);speed.append(s);provenance.append(2 if tag else 1 if general else 0)
    Handler().apply_file(str(pbf),locations=True,idx='flex_mem')
    del nodes;gc.collect()
    arr=lambda a,d:np.frombuffer(a,dtype=d)
    return dict(u=arr(src,'uint32'),v=arr(dst,'uint32'),seconds_A=arr(sec,'float32'),way_id=arr(wayid,'int64'),segment_index=arr(seg,'uint32'),direction=arr(direction,'int8'),length_m=arr(meters,'float32'),class_id=arr(classes,'uint8'),baseline_speed_kmh=arr(speed,'float32'),speed_provenance=arr(provenance,'uint8'),osm_node_ids=arr(nodeids,'int64'),longitude=arr(lon,'float64'),latitude=arr(lat,'float64')),names
def category(p):
    c=str(p['cos25v1_n4_c']); n=str(p['cos25v1_n1_c'])
    assert re.fullmatch(r'[1-9](\.\d+){3}',c) and c.split('.')[0]==n,(c,n)
    if n=='9':return 5
    if c=='1.5.1.1':return 4
    if c.startswith('1.1.') or c in R_CODES:return 1
    if c in I_CODES:return 2
    return 3
def raster(cos,xmin,ymax,nx,ny):
    H,W=ny*10,nx*10
    mm=np.memmap(P/'landuse-10m.u8',mode='w+',dtype='uint8',shape=(H,W))
    t=Transformer.from_crs(3857,3763,always_xy=True)
    records={(a['x'],a['y']):a for a in cos['tile_records']}
    seen=set();crosswalk={};fragments=Counter();conflicts=0;used=0;bad=0;emptygeom=0
    ext=(xmin,ymax-H*10,xmin+W*10,ymax)
    for i,packet in enumerate(cos['packets']):
        q=P/packet['name'];gh('release','download',COS_TAG,'--repo',REPO,'--pattern',q.name,'--dir',str(P))
        assert q.stat().st_size==packet['bytes'] and sha(q)==packet['sha256']
        with zipfile.ZipFile(q) as z:
            p=json.loads(z.read('packet.json'));assert p['edition']=='COS2025v1-S2' and p['zoom']==11
            for rec in p['tiles']:
                tx,ty=rec['x'],rec['y'];key=(tx,ty);assert key not in seen and rec==records[key];seen.add(key)
                b=z.read(rec['member']);assert len(b)==rec['bytes'] and hashlib.sha256(b).hexdigest()==rec['sha256']
                if not b or not rec['fragments']:continue
                s=2*HALF/2048;mx=-HALF+tx*s;my=HALF-ty*s
                bx=t.transform_bounds(mx,my-s,mx+s,my,densify_pts=21)
                if bx[2]<ext[0] or bx[0]>ext[2] or bx[3]<ext[1] or bx[1]>ext[3]:continue
                d=mapbox_vector_tile.decode(b,default_options={'y_coord_down':True})['cos2025v1'];e=d['extent'];rows=d['features'];assert len(rows)==rec['fragments']
                gg=[];cc=[]
                for f in rows:
                    prop=f['properties']; c=category(prop);code=str(prop['cos25v1_n4_c']);label=str(prop['cos25v1_n4_l'])
                    assert code not in crosswalk or crosswalk[code]==[label,CATEGORIES[c]],(code,label)
                    crosswalk[code]=[label,CATEGORIES[c]];fragments[code]+=1
                    if not f.get('geometry'):emptygeom+=1;continue
                    g=shape(f['geometry'])
                    gg.append(g);cc.append(c)
                if not gg:continue
                g=np.array(gg,dtype=object);valid=shapely.is_valid(g);bad+=int((~valid).sum());g[~valid]=shapely.make_valid(g[~valid])
                g=shapely.intersection(g,box(0,0,e,e))
                g=shapely.transform(g,lambda x,y:t.transform(mx+s*x/e,my-s*y/e),interleaved=False)
                # Retain polygonal components only. Rasterize each tile in local window.
                shapes=[]
                for geom,c in zip(g,cc):
                    if geom.is_empty:continue
                    if geom.geom_type in ('Polygon','MultiPolygon'):shapes.append((geom,c))
                    elif geom.geom_type=='GeometryCollection':
                        shapes.extend((a,c) for a in geom.geoms if a.geom_type in ('Polygon','MultiPolygon'))
                if not shapes:continue
                col0=max(0,math.floor((bx[0]-xmin)/10)-2);col1=min(W,math.ceil((bx[2]-xmin)/10)+2)
                row0=max(0,math.floor((ymax-bx[3])/10)-2);row1=min(H,math.ceil((ymax-bx[1])/10)+2)
                if col1<=col0 or row1<=row0:continue
                tile=rasterize(shapes,out_shape=(row1-row0,col1-col0),transform=Affine(10,0,xmin+col0*10,0,-10,ymax-row0*10),fill=0,dtype='uint8')
                dest=mm[row0:row1,col0:col1];m=tile!=0;conflicts+=int(np.count_nonzero(m&(dest!=0)&(dest!=tile)))
                dest[m]=tile[m];used+=1
        q.unlink();log('COS packet %d/%d verified; %d nonempty intersecting tiles rasterized'%(i+1,len(cos['packets']),used))
    assert seen==set(records) and used>100
    mm.flush()
    return mm,{'observed_n4_crosswalk':crosswalk,'fragments_by_n4':dict(fragments),'tiles_used':used,'invalid_tile_geometries_repaired':bad,'empty_geometry_fragments':emptygeom,'raster_cross_tile_conflicting_pixel_writes':conflicts,'raster_cell_m':10,'raster_shape':[H,W]}
@njit(parallel=True)
def circles(prefix,lo,hi,r0,r1,first,ny,nx,dx0,dx1):
    out=np.zeros((5,r1-r0,nx),np.uint16)
    for j in prange((r1-r0)*nx):
        r=r0+j//nx;c=j%nx;cx=c*10+5
        for d in range(60):
            y=r*10+5+d-30-first
            if y<0 or y>=prefix.shape[1]:continue
            a=max(0,cx+dx0[d]);b=min(prefix.shape[2]-1,cx+dx1[d])
            if b<=a:continue
            for k in range(5):out[k,r-r0,c]+=prefix[k,y,b]-prefix[k,y,a]
    return out
def context(mm,nx,ny,xmin,ymax):
    dx0=[];dx1=[]
    for dy in range(-30,30):
        xs=[dx for dx in range(-30,30) if (dx+.5)**2+(dy+.5)**2<=900]
        dx0.append(min(xs));dx1.append(max(xs)+1)
    total=sum(b-a for a,b in zip(dx0,dx1))
    counts=np.empty((5,ny,nx),dtype=np.uint16)
    for a in range(0,ny,32):
        b=min(ny,a+32);first=max(0,a*10+5-30);last=min(ny*10,(b-1)*10+5+30)
        sub=mm[first:last];prefix=np.empty((5,last-first,nx*10+1),np.uint16 if nx*10<65536 else np.uint32);prefix[:,:,0]=0
        for k in range(5):np.cumsum(sub==k+1,axis=1,dtype=prefix.dtype,out=prefix[k,:,1:])
        counts[:,a:b,:]=circles(prefix,0,0,a,b,first,ny,nx,np.array(dx0),np.array(dx1))
        if a%320==0:log('100m context lattice rows %d/%d'%(b,ny))
    assert counts.sum(axis=0).max()<=total
    mapped=counts.sum(axis=0,dtype=np.uint16);valid=counts[:3].sum(axis=0,dtype=np.uint16)
    good=(mapped>=.9*total)&(valid>=.5*total)
    urban=good&(counts[0]>=.40*valid);peri=good&~urban&((counts[0]>=.15*valid)|((counts[0]+counts[1])>=.25*valid))
    ctx=np.zeros((ny,nx),np.uint8);ctx[good]=1;ctx[peri]=2;ctx[urban]=3
    activity=good&(counts[1]>=.20*valid)
    # Independent brute-force verification of the optimized circle sums.
    rng=np.random.default_rng(42);ncheck=256
    for _ in range(ncheck):
        r=int(rng.integers(3,ny-3));c=int(rng.integers(3,nx-3));a=np.zeros(5,int)
        for d in range(60):
            vals=mm[r*10+5+d-30,c*10+5+dx0[d]:c*10+5+dx1[d]]
            a+=np.bincount(vals,minlength=6)[1:6]
        assert np.array_equal(a,counts[:,r,c]),'circle arithmetic mismatch'
    np.savez_compressed(P/'F18-COS2025-context-100m.npz',counts=counts,context=ctx,activity_generator=activity,xmin=xmin,ymax=ymax,cell_m=100,raster_cell_m=10,radius_m=300,circle_pixels=total,category_names=np.array(CATEGORIES[1:]),context_names=np.array(CONTEXT))
    return ctx,{'lattice_shape':[ny,nx],'circle_pixels':total,'brute_force_samples':ncheck,'cell_counts':dict(zip(CONTEXT,map(int,np.bincount(ctx.ravel(),minlength=4)))),'coverage_rule':'mapped >=90% of circle; valid terrestrial non-road >=50% of circle'}
@njit
def fraction(x0,y0,x1,y1,ctx):
    # coordinates in 100m lattice units, y increases downward; exact parametric straight-edge split
    dx=x1-x0;dy=y1-y0;c=int(math.floor(x0));r=int(math.floor(y0))
    sx=1 if dx>0 else -1;sy=1 if dy>0 else -1
    tx=((c+1 if dx>0 else c)-x0)/dx if dx!=0 else math.inf
    ty=((r+1 if dy>0 else r)-y0)/dy if dy!=0 else math.inf
    stepx=1/abs(dx) if dx!=0 else math.inf;stepy=1/abs(dy) if dy!=0 else math.inf
    f=np.zeros(4,np.float64);t=0.
    while t<1:
        end=min(1.,tx,ty);length=max(0.,end-t)
        k=ctx[r,c] if 0<=r<ctx.shape[0] and 0<=c<ctx.shape[1] else 0
        f[k]+=length
        if end>=1:break
        if tx<=end:c+=sx;tx+=stepx
        if ty<=end:r+=sy;ty+=stepy
        t=end
    return f
@njit(parallel=True)
def weight(u,v,cl,a,x,y,ctx,fb,fc):
    n=len(u);b=np.empty(n,np.float32);c=np.empty(n,np.float32);frac=np.empty((n,4),np.float32)
    for i in prange(n):
        f=fraction(x[u[i]],y[u[i]],x[v[i]],y[v[i]],ctx)
        tb=0.;tc=0.
        for k in range(4):
            frac[i,k]=f[k];tb+=f[k]/fb[cl[i],k];tc+=f[k]/fc[cl[i],k]
        b[i]=a[i]*tb;c[i]=a[i]*tc
    return b,c,frac
def selftest():
    test=np.array([[1,2,3],[1,2,3]],np.uint8)
    for xa,xb in [(0.5,2.5),(2.5,.5)]:
        assert np.allclose(fraction(xa,.5,xb,.5,test),[0,.25,.5,.25])
    assert np.allclose(fraction(1.,.5,0.,.5,test),[0,1,0,0])
    assert np.allclose(fraction(-1.,.5,.5,.5,test),[2/3,1/3,0,0])
    assert np.allclose(fraction(.5,.5,.5,.5,test),[0,1,0,0])
def register(receipt):
    for attempt in range(4):
        head=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
        m,_=contents('statistics/source-sets/F18/manifest.json',head)
        pointer={'methodology_id':'MN-F18-SPEED-PROFILES','version':'1.0.0-modelled','status':'PROVISIONAL_MODELLED_WEIGHTS_NOT_CALIBRATED','receipt':ROOT+'/receipt.json','release_tag':TAG,'release_url':receipt['release_url'],'baseline_graph_sha256':receipt['baseline_graph_sha256'],'cos_edition':'COS2025v1-S2','cos_representation':'DGT-OGC-MVT-Z11','source_identity_unchanged':True,'canonical_observation_delta':0,'publication_authorized':False}
        m['project_reuse']['road_speed_profiles']=pointer
        m['project_reuse']['road_speed_profiles_methodology']['status']='EXECUTED_PROVISIONAL_WEIGHTS_NOT_CALIBRATED'
        files={'statistics/source-sets/F18/manifest.json':m,ROOT+'/receipt.json':receipt}
        for path in ['statistics/source-sets/index.json','statistics/catalogue-current.json']:
            obj,_=contents(path,head);obj['f18_road_speed_profiles']=pointer;files[path]=obj
        tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+head)['tree']['sha'],'tree':[{'path':p,'mode':'100644','type':'blob','content':js(o).decode()} for p,o in files.items()]})['sha']
        commit=call('POST','/git/commits',{'message':'F18: register verified private three-scenario modelled weights','tree':tree,'parents':[head]})['sha']
        try:call('PATCH','/git/refs/heads/'+BRANCH,{'sha':commit,'force':False})
        except urllib.error.HTTPError as ex:
            if ex.code not in (409,422):raise
            continue
        assert contents(ROOT+'/receipt.json',commit)[0]['run_id']==RUN
        return commit
    raise RuntimeError('Private metadata branch contention; verified assets retained')
def publish(files,receipt):
    gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','F18 three-scenario private modelled weights','--notes','Private provisional model outputs. No observed traffic calibration or public publication. See verified receipt.')
    rel=call('GET','/releases/tags/'+TAG)
    records=[]
    verify=P/'verify';verify.mkdir(exist_ok=True)
    for f in files:
        assert f.stat().st_size<1900000000
        gh('release','upload',TAG,str(f),'--repo',REPO)
        gh('release','download',TAG,'--repo',REPO,'--pattern',f.name,'--dir',str(verify))
        q=verify/f.name;assert q.stat().st_size==f.stat().st_size and sha(q)==sha(f);q.unlink()
        records.append({'name':f.name,'bytes':f.stat().st_size,'sha256':sha(f),'readback':'PASS'})
    receipt.update(assets=records,release_url=rel['html_url'],completed_at=DATE())
    f=P/'F18-speed-profiles-receipt.json';f.write_bytes(js(receipt))
    gh('release','upload',TAG,str(f),'--repo',REPO)
    gh('release','download',TAG,'--repo',REPO,'--pattern',f.name,'--dir',str(verify))
    assert sha(verify/f.name)==sha(f)
    return register(receipt)
def main():
    assert TOKEN and call('GET','')['private'] is True
    selftest();cfg=json.loads(raw(METHOD_PATH,METHOD));cos=json.loads(raw(COS_PATH,COS))
    assert cos['state']=='PASS_PRIVATE_ANALYTICAL_MVT_REPRESENTATION' and cos['edition']=='COS2025v1-S2' and cos['tiles_received']==cos['tiles_expected']==840
    assert len(cos['qa'])==8 and all(x['pass'] for x in cos['qa'])
    rr=json.loads(raw(cfg['baseline']['receipt_path'],METHOD))['requests']
    rb=next(x['filtered'] for x in rr if x['stage']=='source_subset');gb=next(x['graph'] for x in rr if x['stage']=='road_access_model')
    assert rb['sha256']==cfg['baseline']['raw_subset_sha256'] and gb['sha256']==cfg['baseline']['graph_sha256']
    pbf=P/'base.osm.pbf';base=P/'base.npz';reassemble(rb,pbf);reassemble(gb,base)
    data,names=reconstruct(pbf,cfg);pbf.unlink()
    u,v,a=data['u'],data['v'],data['seconds_A'];N=len(data['osm_node_ids'])
    assert N==cfg['baseline']['nodes'] and len(u)==cfg['baseline']['native_arcs']
    order=np.lexsort((a,v,u));uo=u[order];vo=v[order]
    keep=np.ones(len(u),bool);keep[1:]=(uo[1:]!=uo[:-1])|(vo[1:]!=vo[:-1]);starts=np.flatnonzero(keep);chosenA=order[starts]
    G=csr_matrix((a[chosenA],(u[chosenA],v[chosenA])),shape=(N,N),dtype=np.float32);assert G.nnz==cfg['baseline']['directed_arcs']
    with np.load(base) as old:
        for field in ('osm_node_ids','longitude','latitude'):assert np.array_equal(data[field],old[field]),field
        for field,arr in [('indptr',G.indptr),('indices',G.indices),('seconds',G.data)]:assert np.array_equal(arr,old[field]),field
    del uo,vo,keep;gc.collect();log('F18 original topology, node IDs, coordinates and Scenario A seconds: exact array identity PASS')
    trans=Transformer.from_crs(4326,3763,always_xy=True);xx,yy=trans.transform(data['longitude'],data['latitude'])
    xmin=math.floor((xx.min()-1000)/100)*100;ymax=math.ceil((yy.max()+1000)/100)*100
    nx=math.ceil((xx.max()+1000-xmin)/100);ny=math.ceil((ymax-yy.min()+1000)/100)
    assert nx*ny<20_000_000
    mm,rqa=raster(cos,xmin,ymax,nx,ny)
    ctx,cqa=context(mm,nx,ny,xmin,ymax);del mm;(P/'landuse-10m.u8').unlink()
    f=cfg['provisional_relative_speed_factors_B_C'];groups=cfg['road_class_groups']
    factors=np.array([[f[groups[h]][k] for k in ('periurban','rural','periurban','urban')] for h in names])
    assert np.all((0<factors[:,:,1])&(factors[:,:,1]<=factors[:,:,0])&(factors[:,:,0]<=1))
    b,c,frac=weight(u,v,data['class_id'],a,(xx-xmin)/100,(ymax-yy)/100,ctx,factors[:,:,0],factors[:,:,1])
    assert np.allclose(frac.sum(axis=1),1,atol=1e-6) and np.all(frac>=0)
    assert np.all(np.isfinite(a)&np.isfinite(b)&np.isfinite(c)&(a>0)&(a<=b)&(b<=c))
    b0=np.minimum.reduceat(b[order],starts);c0=np.minimum.reduceat(c[order],starts)
    chosenB=chosenA.copy();chosenC=chosenA.copy()
    ends=np.r_[starts[1:],len(order)]
    for k in np.flatnonzero(ends-starts>1):
        cand=order[starts[k]:ends[k]];chosenB[k]=cand[np.argmin(b[cand])];chosenC[k]=cand[np.argmin(c[cand])]
    assert np.array_equal(b[chosenB],b0) and np.array_equal(c[chosenC],c0)
    assert np.all((G.data<=b0)&(b0<=c0))
    # Network independent end-to-end monotonicity sample: same reachable nodes and no topology modifications.
    hubs=list(csv.DictReader(io.StringIO(raw('statistics/assessments/norte-centro-2026-11-22/phase24/F18-city-hubs.csv',METHOD).decode())))
    routeqa=[]
    for hub in [hubs[0],hubs[len(hubs)//2]]:
        k=int(hub['graph_index']);dist=[]
        for w in (G.data,b0,c0):
            mat=csr_matrix((w,G.indices,G.indptr),shape=G.shape);dist.append(dijkstra(mat,directed=True,indices=k))
        good=np.isfinite(dist[0]);assert np.array_equal(good,np.isfinite(dist[1])) and np.array_equal(good,np.isfinite(dist[2]))
        assert np.all(dist[0][good]<=dist[1][good]+1e-5) and np.all(dist[1][good]<=dist[2][good]+1e-5)
        routeqa.append({'origin':hub['name'],'reachable_nodes':int(good.sum()),'monotonicity':'PASS'})
    log('Scenario weights and route monotonicity PASS')
    lm=data['length_m'];km=(frac.astype(np.float64)*lm[:,None]).sum(axis=0)/1000
    stats=[]
    for i,name in enumerate(names):
        m=data['class_id']==i
        stats.append({'class':name,'native_arcs':int(m.sum()),'directed_km':float(lm[m].sum(dtype=np.float64)/1000),'median_effective_kmh':{p:float(np.median(lm[m]*3.6/w[m])) for p,w in [('A',a),('B',b),('C',c)]}})
    native=P/'F18-native-arc-ledger.npz';aligned=P/'F18-graph-speed-weights.npz'
    np.savez_compressed(native,**{k:z for k,z in data.items() if k not in ('osm_node_ids','longitude','latitude')},seconds_B=b,seconds_C=c,context_length_fractions=frac,class_names=np.array(names),context_names=np.array(CONTEXT),speed_provenance_names=np.array(['class_default','general_maxspeed_cap','directional_maxspeed_cap']))
    np.savez_compressed(aligned,indptr=G.indptr,indices=G.indices,seconds_A=G.data,seconds_B=b0,seconds_C=c0,osm_node_ids=data['osm_node_ids'],longitude=data['longitude'],latitude=data['latitude'],native_index_A=chosenA,native_index_B=chosenB,native_index_C=chosenC)
    rec={'state':'PASS_NETWORK_WEIGHTS_PROVISIONAL_NOT_CALIBRATED','run_id':RUN,'public_code_commit':CODE,'methodology_commit':METHOD,'cos_receipt_commit':COS,'cos_receipt':COS_PATH,'cos_edition':'COS2025v1-S2','baseline_graph_sha256':gb['sha256'],'raw_subset_sha256':rb['sha256'],'node_count':N,'native_arc_count':len(u),'directed_arc_count':G.nnz,'baseline_exact_array_identity':True,'weight_monotonicity':'PASS','route_qa':routeqa,'duplicate_native_arcs':len(u)-G.nnz,'context_directed_km':dict(zip(CONTEXT,map(float,km))),'unknown_directed_km_share':float(km[0]/km.sum()),'class_statistics':stats,'raster_qa':rqa,'context_qa':cqa,'cos_crosswalk_choice':'R = residential, retail/services, tourist buildings, education/health/cultural equipment; I = industry/logistics, major port/shipyard/airport/aerodrome surfaces. All other mapped terrestrial classes retained in denominator; road and N1 water excluded. DGT 2026 COS series 2 technical specification; COS2025 codes/labels retained.','missing_context_fallback':'periurban factors, explicitly recorded as unknown; includes outside official mainland coverage','profiles':cfg['profiles'],'factors':f,'scope':'Full preserved F18 Norte/Centro graph; not a new OSM edition or official road inventory. Directed km count both directions.','limitations':['COS2025 z11 MVT analytical polygons are quantized and tile-clipped; not native GPKG.','B/C are provisional factors, not observed traffic or calibrated forecasts.','Primary 300m radius only; threshold/radius sensitivity and BGRI A reproduction are separate follow-on QA, not yet performed.','No explicit intersection delay, turns, incidents, grade, tolls or border delay added.'],'canonical_observation_delta':0,'publication_authorized':False}
    commit=publish([native,aligned,P/'F18-COS2025-context-100m.npz'],rec);log('PRIVATE_REGISTERED '+commit)
if __name__=='__main__':main()

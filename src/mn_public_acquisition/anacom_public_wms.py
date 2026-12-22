"""Acquire public ANACOM WMS coverage portrayals for the Norte analysis envelope.
Only catalogue-advertised WMS operations. No hidden services, source feature query,
per-address sampling, network infrastructure, or conversion of colors to observations."""
import os,sys,io,json,re,hashlib,base64,zipfile,math
from urllib.parse import urlparse,urlunparse,parse_qsl,urlencode
from defusedxml import ElementTree as ET
from PIL import Image
from pyproj import CRS,Transformer
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,get_json,failure,write_asset,receipt
from mn_public_acquisition.digital_preintake_batch import API,REPO,req,headers
import requests,time

SLUGS={'fixed':'cobertura-da-rede-fixa-de-comunicacoes-eletronicas','mobile':'cobertura-da-rede-movel-de-comunicacoes-eletronicas','satellite':'cobertura-de-servicos-de-acesso-a-internet-por-satelite'}
ENV=(-9.1,40.5,-6.0,42.3)
BRANCH='mn-preintake-digital-20261221'
def local(e):return e.tag.rsplit('}',1)[-1]
def children(e,k):return [x for x in e if local(x)==k]
def val(e,k):return next((x.text.strip() for x in children(e,k) if x.text and x.text.strip()),None)
def anacom_url(u):
    p=urlparse(u)
    return p.scheme=='https' and (p.hostname=='anacom.pt' or (p.hostname or '').endswith('.anacom.pt')) and not p.username and not p.password
def endpoint(u):
    p=urlparse(u);q={k:v for k,v in parse_qsl(p.query) if k.lower() not in ('service','version','request')}
    return urlunparse(p._replace(query=urlencode(q),fragment=''))
def operation(root,name):
    elems=[e for e in root.iter() if local(e)==name]
    for e in elems:
        for x in e.iter():
            if local(x)=='OnlineResource':
                u=next((v for k,v in x.attrib.items() if k.rsplit('}',1)[-1]=='href'),None)
                if u and anacom_url(u):return endpoint(u)
    return None
def leaves(e,anc=(),crss=(),styles=()):
    title=val(e,'Title') or ''
    name=val(e,'Name')
    sub=children(e,'Layer')
    cs=tuple(dict.fromkeys([*crss,*[s for x in list(children(e,'CRS'))+list(children(e,'SRS')) for s in (x.text or '').split()]]))
    st=list(styles)
    for x in children(e,'Style'):
        nm=val(x,'Name')
        if nm:st.append({'name':nm,'title':val(x,'Title')})
    path=(*anc,title)
    if sub:
        for x in sub:yield from leaves(x,path,cs,tuple(st))
    elif name:
        yield {'name':name,'title':title,'hierarchy':list(path),'crss':list(cs),'styles':st,'queryable':e.attrib.get('queryable','inherited'),'min_scale':val(e,'MinScaleDenominator'),'max_scale':val(e,'MaxScaleDenominator')}
def bbox(crs):
    if crs=='EPSG:4326' or crs=='CRS:84':
        return ENV,1190,900
    t=Transformer.from_crs('EPSG:4326',crs,always_xy=True)
    b=t.transform_bounds(*ENV,densify_pts=21)
    # 250 m nominal portrayal grid, no claim of native data resolution.
    w=max(1,min(1600,math.ceil((b[2]-b[0])/250)))
    h=max(1,min(1600,math.ceil((b[3]-b[1])/250)))
    return b,w,h
def acquire(w,kind):
    slug=SLUGS[kind];url='https://dados.gov.pt/api/1/datasets/'+slug+'/'
    info={'producer':'ANACOM','product_key':'dados.gov.pt::'+slug,'kind':kind,'state':'HOLD','geography':'Norte-related broad envelope; not clipped to NUTS administrative polygon','extent_epsg4326':ENV,'representation':'Public WMS map portrayal only; NOT native vector/raster coverage, no quantitative aggregation, no color decoding. No network sites, address-level records or subscriber data.','snapshot_retrieval_date':'2026-12-22','publisher_current_edition':'2026Q3 per 14 Dec 2026 announcement; exact per-layer edition not independently proven','layers':[]}
    assets=[]
    try:
        meta,_=get_json(url,max_bytes=6_000_000)
        info['catalogue_id']=meta.get('id');info['catalogue_license']=meta.get('license');info['catalogue_modified']=meta.get('last_modified')
        rs=[r for r in meta.get('resources',[]) if anacom_url(str(r.get('url',''))) and ('wms' in str(r.get('format','')).lower() or 'wms' in r.get('url','').lower())]
        if not rs:raise RuntimeError('catalogue_wms_resource_not_advertised')
        archive=w/('anacom-'+kind+'__norte-wms-portrayals.zip');n=0;maprecords=[]
        with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
            for i,r in enumerate(rs[:3]):
                u=endpoint(r['url'])
                b,bu,_=public_get(u,{'SERVICE':'WMS','REQUEST':'GetCapabilities'},max_bytes=5_000_000)
                root=ET.fromstring(b)
                if 'capabilities' not in local(root).lower():raise RuntimeError('not_wms_capabilities')
                version=root.attrib.get('version','1.3.0');gm=operation(root,'GetMap')
                if not gm:raise RuntimeError('getmap_not_advertised')
                cap=next(e for e in root.iter() if local(e)=='Capability')
                top=children(cap,'Layer')
                cand=[a for x in top for a in leaves(x)]
                # Exclude physical assets and base maps. Only catalogued public coverage products.
                cand=[a for a in cand if not re.search(r'esta[cç][aã]o|antena|torre|backhaul|infraestrutur|ponto de rede|site|basemap|limite administrativo|localidades', ' '.join(a['hierarchy']),re.I)]
                info.setdefault('source_resources',[]).append({'resource_id':r.get('id'),'resource_url':r['url'],'capabilities_url':bu,'capabilities_sha256':hashlib.sha256(b).hexdigest(),'getmap':gm,'version':version,'leaf_layers':cand})
                z.writestr(f'resource-{i}__capabilities.xml',b)
                for a in cand[:18]:
                    rec={'resource_id':r.get('id'),'layer':a,'version':version}
                    try:
                        crs=next((c for c in ('EPSG:3763','EPSG:3857','CRS:84','EPSG:4326') if c in a['crss']),None)
                        if not crs:raise RuntimeError('no_supported_public_crs')
                        box,width,height=bbox(crs);coords=box
                        if version.startswith('1.3') and crs=='EPSG:4326':coords=(box[1],box[0],box[3],box[2])
                        params={'SERVICE':'WMS','VERSION':version,'REQUEST':'GetMap','LAYERS':a['name'],'STYLES':'','FORMAT':'image/png','TRANSPARENT':'TRUE','WIDTH':width,'HEIGHT':height,'BBOX':','.join(str(round(x,8)) for x in coords),('CRS' if version.startswith('1.3') else 'SRS'):crs}
                        raw,ru,ct=public_get(gm,params,max_bytes=12_000_000)
                        if not raw.startswith(b'\x89PNG\r\n\x1a\n'):raise RuntimeError('non_png_wms_response')
                        im=Image.open(io.BytesIO(raw)).convert('RGBA')
                        if im.size!=(width,height):raise RuntimeError('wms_dimension_mismatch')
                        hist=im.getcolors(maxcolors=width*height) or []
                        nontransparent=sum(k for k,c in hist if c[3]>0)
                        distinct_nontransparent=sum(c[3]>0 for k,c in hist)
                        prefix=f'{kind}-{i}-{n:02d}'
                        # Worldfile affine is a portrayal georeference, not source geometry.
                        dx=(box[2]-box[0])/width;dy=(box[3]-box[1])/height
                        pgw='\n'.join(str(x) for x in (dx,0,0,-dy,box[0]+dx/2,box[3]-dy/2))+'\n'
                        z.writestr(prefix+'.png',raw);z.writestr(prefix+'.pgw',pgw)
                        z.writestr(prefix+'.prj',CRS.from_user_input('EPSG:4326' if crs=='CRS:84' else crs).to_wkt())
                        rec.update({'state':'PORTRAYAL_VALIDATED' if nontransparent and (distinct_nontransparent>1 or nontransparent<width*height) else 'PORTRAYAL_UNIFORM_OR_EMPTY_REVIEW','png':prefix+'.png','width':width,'height':height,'crs':crs,'bbox_xy':box,'pixel_size_xy':[dx,dy],'nontransparent_pixel_count_render_only':nontransparent,'distinct_render_colors_not_classes':distinct_nontransparent,'getmap_url':ru,'png_sha256':hashlib.sha256(raw).hexdigest(),'png_bytes':len(raw)})
                        n+=1
                    except Exception as e:rec.update({'state':'HOLD_LAYER_PORTRAYAL','error':failure(e)})
                    maprecords.append(rec);time.sleep(.4)
            info['layers']=maprecords;info['preserved_maps']=n;info['validated_nonuniform_maps']=sum(q['state']=='PORTRAYAL_VALIDATED' for q in maprecords)
            info['state']='ACQUIRED_VALIDATED' if info['validated_nonuniform_maps'] else 'HOLD_NO_NONUNIFORM_PORTRAYAL'
            z.writestr('provenance.json',json.dumps(info,ensure_ascii=False,indent=2))
        if n:assets.append(write_asset(w,archive.name,archive.read_bytes(),url,'ZIP','georeferenced_public_wms_portrayal_reference_only',info))
    except Exception as e:info.update({'state':'HOLD','error':failure(e)})
    assets.append(receipt(w,'anacom-'+kind+'-wms',info,url))
    return assets,info

def stage(tag):
    token=os.environ.get('MN_PRIVATE_SINK_TOKEN','')
    if not token or req('GET',f'{API}/repos/{REPO}',token).json().get('private') is not True:raise RuntimeError('private_sink_unavailable')
    rel=req('GET',f'{API}/repos/{REPO}/releases/tags/{tag}',token).json()
    aa=req('GET',f'{API}/repos/{REPO}/releases/{rel["id"]}/assets?per_page=100',token).json()
    a=next(x for x in aa if x['name']=='batch-manifest.json')
    raw=req('GET',f'{API}/repos/{REPO}/releases/assets/{a["id"]}',token,headers={'Accept':'application/octet-stream'}).content
    m=json.loads(raw)
    if m['tag']!=tag or m['state']!='PRIVATE_ASSETS_READBACK_PASS' or any(not x['readback_sha256_verified'] for x in m['assets']):raise RuntimeError('manifest_identity_mismatch')
    if a.get('digest') and a['digest']!='sha256:'+hashlib.sha256(raw).hexdigest():raise RuntimeError('manifest_digest_mismatch')
    path='statistics/assessments/digital-preintake-20261221/receipts/'+tag+'.json'
    url=f'{API}/repos/{REPO}/contents/{path}'
    for attempt in range(3):
        g=requests.get(url,params={'ref':BRANCH},headers=headers(token),timeout=90)
        if g.status_code==200:
            if base64.b64decode(g.json()['content'])!=raw:raise RuntimeError('immutable_conflict')
            break
        if g.status_code!=404:raise RuntimeError('stage_read_failed')
        p=requests.put(url,headers=headers(token),json={'message':'Preserve named ANACOM WMS portrayal manifest','branch':BRANCH,'content':base64.b64encode(raw).decode()},timeout=90)
        if p.status_code in (200,201):break
        if p.status_code!=409:raise RuntimeError('stage_write_failed_'+str(p.status_code))
        time.sleep(2+attempt)
    if base64.b64decode(req('GET',url,token,params={'ref':BRANCH}).json()['content'])!=raw:raise RuntimeError('stage_readback_mismatch')
    print('WMS_PRIVATE_MANIFEST_READBACK_PASS '+tag,flush=True)
if __name__=='__main__':
    kind=sys.argv[1]
    result={}
    def f(w):
        a,i=acquire(w,kind)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-anacom-wms-'+kind+'-'+sig[:20]
        return a,i
    preserve('anacom-wms-'+kind,f)
    stage(result['tag'])

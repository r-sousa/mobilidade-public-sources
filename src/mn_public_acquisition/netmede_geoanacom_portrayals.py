"""Recover only producer-displayed class bands from GEO.ANACOM NET.mede public map.
Do not request the non-exposed renderer field or individual measurements.
Two independent render resolutions; deterministic multiple interior samples; preserve actual
public map renderings and renderer metadata. Unmatched, ambiguous, or conflicting = null.
"""
import csv, hashlib, io, json, random, re
from collections import Counter
from urllib.parse import urlparse
from PIL import Image
from shapely.geometry import Polygon, Point
from shapely.ops import unary_union
from mn_public_acquisition.digital_resistance_recovery import get_json, public_get, write_asset, receipt, failure
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.anacom_public_wms import stage
ROOT='https://geo.anacom.pt/server/rest/services/publico/EstatisticasMercado_Pub/MapServer'
IDS=[100,101,102,103,105,106,107,108]
BBOX=(-9.65,36.75,-6.00,42.28)
SIZES=[(1400,2200),(1800,2800)]
def js(x):return (json.dumps(x,ensure_ascii=False,indent=2)+'\n').encode()
def poly(rings):
    g=Polygon()
    for ring in rings:
        if len(ring)<4:continue
        p=Polygon(ring).buffer(0)
        if p.is_empty:continue
        g=g.symmetric_difference(p)
    if g.geom_type=='MultiPolygon':g=max(g.geoms,key=lambda z:z.area)
    if not g.is_valid:g=g.buffer(0)
    return g
def points(g,oid):
    interior=g.buffer(-.002)
    if interior.is_empty:interior=g
    r=interior.representative_point();pts=[r]
    bounds=interior.bounds
    if not bounds:return pts
    rand=random.Random(oid); tries=0
    while len(pts)<11 and tries<500:
        tries+=1
        p=Point(rand.uniform(bounds[0],bounds[2]),rand.uniform(bounds[1],bounds[3]))
        if interior.contains(p):pts.append(p)
    return pts
def match(img,ex,pts,colors):
    w,h=img.size
    found=[]
    for p in pts:
        x=int((p.x-ex['xmin'])/(ex['xmax']-ex['xmin'])*w)
        y=int((ex['ymax']-p.y)/(ex['ymax']-ex['ymin'])*h)
        if 1<=x<w-1 and 1<=y<h-1:
            win=[img.getpixel((x+a,y+b)) for a in [-1,0,1] for b in [-1,0,1]]
            sig=[colors.get(z) for z in win]
            if sig[0] and len(set(sig))==1:found.append(sig[0])
    c=Counter(found);return (next(iter(c)) if len(c)==1 and sum(c.values())>=3 else None),dict(c)
def export_image(work,i,sz,a):
    w,h=sz;params={'f':'json','bbox':','.join(map(str,BBOX)),'bboxSR':4326,'imageSR':4326,'size':f'{w},{h}','format':'png32','transparent':'true','layers':f'show:{i}','dpi':96}
    em,u=get_json(ROOT+'/export',params,max_bytes=3000000)
    href=em.get('href','');ex=em.get('extent')
    if urlparse(href).scheme!='https' or urlparse(href).hostname!='geo.anacom.pt':raise RuntimeError('export_href_not_same_official_host')
    b,bu,_=public_get(href,max_bytes=30000000)
    im=Image.open(io.BytesIO(b)).convert('RGBA')
    if im.size!=(em.get('width'),em.get('height')) or not ex:raise RuntimeError('export_extent_or_size_mismatch')
    if (ex.get('spatialReference') or {}).get('wkid')!=4326:raise RuntimeError('unexpected_export_spatial_reference')
    name=f'NETmede__{i}__mainland-render-{w}x{h}.png'
    a.append(write_asset(work,name,b,u,'PNG','producer_public_map_portrayal',{'layer_id':i,'extent':ex,'width':im.width,'height':im.height}))
    a.append(write_asset(work,name+'.json',js({'export_request':u,'returned_extent':ex,'size':im.size}),u,'JSON','producer_public_map_portrayal_metadata',{'layer_id':i}))
    return im,ex
def acquire(work):
    a=[];info={'producer':'ANACOM','source_url':ROOT,'scope':'Portugal continental; use only published class colours and public aggregate municipal polygons. No exact speed estimates or individual tests.','layers':[]}
    for i in IDS:
        meta={'layer_id':i,'state':'NO_PUBLIC_CLASSES_ACQUIRED'};src=ROOT+'/'+str(i)
        try:
            j,u=get_json(src,{'f':'json'},max_bytes=4000000);renderer=j.get('drawingInfo',{}).get('renderer',{})
            meta['layer_name']=j.get('name');meta['renderer_class_labels']=[x.get('label') for x in renderer.get('classBreakInfos',[])];meta['renderer_field_not_requested']=renderer.get('field')
            if j.get('geometryType')!='esriGeometryPolygon' or renderer.get('type')!='classBreaks':raise RuntimeError('unsupported_renderer_or_nonaggregate_geometry')
            classes={}
            for x in renderer['classBreakInfos']:
                col=tuple(x.get('symbol',{}).get('color',[]));lab=x.get('label')
                if len(col)!=4 or not lab or col in classes:raise RuntimeError('invalid_legend_color')
                classes[col]=lab
            if len(classes)<2:raise RuntimeError('not_classified')
            a.append(write_asset(work,f'NETmede__{i}__public-renderer.json',js({'source_layer':i,'name':j.get('name'),'renderer':renderer,'copyrightText':j.get('copyrightText')}),u,'JSON','producer_public_map_renderer',{'labels':list(classes.values())}))
            feats,fu=get_json(src+'/query',{'f':'json','where':'1=1','geometry':','.join(map(str,BBOX)),'geometryType':'esriGeometryEnvelope','inSR':4326,'spatialRel':'esriSpatialRelIntersects','returnGeometry':'true','outSR':4326,'outFields':'objectid,concelho,data','maxAllowableOffset':0.00005},max_bytes=60000000)
            fs=feats.get('features',[])
            if feats.get('exceededTransferLimit') or len(fs)<250 or len(fs)>278:raise RuntimeError('unexpected_mainland_polygon_count_'+str(len(fs)))
            rasters=[export_image(work,i,s,a) for s in SIZES]
            rows=[]
            for feat in fs:
                at=feat.get('attributes',{});g=poly(feat.get('geometry',{}).get('rings',[]))
                if g.is_empty:continue
                pts=points(g,at['objectid'])
                matches=[match(im,ex,pts,classes) for im,ex in rasters]
                good=matches[0][0] and matches[0][0]==matches[1][0]
                rows.append({'layer_id':i,'metric':j.get('name'),'municipality_source_label':at['concelho'],'objectid':at['objectid'],'source_period':at['data'],'producer_display_band':matches[0][0] if good else '', 'status':'TWO_RENDER_CONCORDANT' if good else 'UNRESOLVED','sample_1':json.dumps(matches[0][1],ensure_ascii=False),'sample_2':json.dumps(matches[1][1],ensure_ascii=False)})
            if len({r['objectid'] for r in rows})!=len(rows):raise RuntimeError('duplicate_oid')
            good=[r for r in rows if r['status']=='TWO_RENDER_CONCORDANT'];buf=io.StringIO();w=csv.DictWriter(buf,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
            a.append(write_asset(work,f'NETmede__{i}__mainland-displayed-bands.csv',buf.getvalue().encode(),src,'CSV','producer_portrayal_class_transcription_two_render_verified',{'rows':len(rows),'class_values':len(good),'unresolved':len(rows)-len(good),'periods':sorted({str(r['source_period']) for r in rows}),'classes':dict(Counter(r['producer_display_band'] for r in good))}))
            meta.update({'state':'ACQUIRED_PUBLIC_CLASS_VALUES' if good else 'NO_CONCORDANT_VALUES','rows':len(rows),'class_values':len(good),'unresolved':len(rows)-len(good),'periods':sorted({str(r['source_period']) for r in rows}),'classes':dict(Counter(r['producer_display_band'] for r in good)),'sample_norte':[r for r in good if r['municipality_source_label'] in ['Porto','Braga','Bragança','Vila Real','Viana do Castelo','Ribeira de Pena','Mirandela','Sernancelhe']]})
        except Exception as e:meta['error']=failure(e)
        info['layers'].append(meta)
    info['class_values']=sum(x.get('class_values',0) for x in info['layers']);info['rows']=sum(x.get('rows',0) for x in info['layers']);info['state']='ACQUIRED_PUBLIC_CLASS_VALUES' if info['class_values'] else 'NO_PUBLIC_CLASS_VALUES_ACQUIRED';info['qualification']='Class-band transcriptions from the actual public map, not source-native numeric measurements. Unresolved cells are empty. No inference of exact values or representative population statistics.'
    a.append(receipt(work,'netmede-geoanacom-portrayals',info,ROOT));return a,info
if __name__=='__main__':
    result={}
    def f(work):
        a,i=acquire(work)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-netmede-geoanacom-portrayals-'+sig[:20]
        return a,i
    preserve('netmede-geoanacom-portrayals',f);stage(result['tag'])

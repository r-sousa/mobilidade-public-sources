"""Public coverage map classification on two projected portrayal grids, and full satellite footprint correction."""
import io,json,hashlib,sys,base64,gzip,math,datetime,subprocess,tempfile
import numpy as np
from PIL import Image
from shapely.geometry import Polygon,box,mapping
from shapely.ops import transform
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from urllib.parse import urlparse
from mn_public_acquisition.anacom_territorial_recovery import *
from mn_public_acquisition.anacom_territorial_next import REPORTS,reportwork
import pdfplumber
BOX=(-9.15,40.5,-6.0,42.30)
def fullpoly(rings):
    g=Polygon()
    for ring in rings:
        if len(ring)<4:continue
        p=Polygon(ring).buffer(0)
        if not p.is_empty:g=g.symmetric_difference(p)
    return g if g.is_valid else g.buffer(0)
def satellite(work):
    a=[];src=COV+'/116';m,u=get_json(src,{'f':'json'},max_bytes=4000000)
    fields=['vel_dl_sat','vel_ul_sat','vel_pc_dl_sat','vel_pc_ul_sat','data','operador_txt']
    fs,oid,n=query_all(src,m,fields,bbox_params(BOX),True,100)
    out=[];clip=box(*BOX);multi=0
    for f in fs:
        g=fullpoly(f.get('geometry',{}).get('rings',[]))
        if g.is_empty:continue
        if g.geom_type=='MultiPolygon':multi+=1
        g=g.intersection(clip)
        if g.is_empty:continue
        out.append({'type':'Feature','properties':f['attributes'],'geometry':mapping(g)})
    info={'producer':'ANACOM','source_url':src,'scope':'Bounded Norte-related envelope with all polygon components retained; clipping and 0.00005 degree maximum allowable offset, not precise infrastructure topology. Reported speed attributes, not measured speed.','query_count':n,'geometry_features':len(out),'multipart_source_features':multi,'operators':sorted(set(str(f['properties'].get('operador_txt')) for f in out)),'source_dates':sorted(set(str(f['properties'].get('data')) for f in out)),'state':'ACQUIRED_PUBLIC_COMPLETE_BOUNDED_FOOTPRINTS' if len(out)==n else 'PARTIAL'}
    a.append(write_asset(work,'coverage-satellite__full-multipart-norte-envelope.geojson.gz',gzip.compress(js({'type':'FeatureCollection','features':out}),mtime=0),src,'GeoJSON.GZIP','producer_coverage_footprint_geometry_full_multipart_bounded',info))
    a.append(write_asset(work,'coverage-satellite__metadata.json',js(layer_info(m)),u,'JSON','producer_coverage_layer_metadata',{}))
    a.append(receipt(work,'anacom-satellite-full-multipart',info,src));return a,info
def covergrid(work):
    a=[];info={'producer':'ANACOM','source_url':COV,'scope':'Public map portrayal only; projected EPSG:3763 areas of visible legend classes, not native raster values, household availability or 5G infrastructure locations. Transparent and unmatched pixels explicitly retained.','layers':[]}
    leg,u=get_json(COV+'/legend',{'f':'json'},max_bytes=30000000);legs={l['layerId']:l for l in leg.get('layers',[])}
    src=ROOT+'/101';m,u=get_json(src,{'f':'json'},max_bytes=4000000);fs,oid,n=query_all(src,m,['concelho'],bbox_params(BOX),True,400)
    trans=Transformer.from_crs(4326,3763,always_xy=True).transform;clip=box(*BOX);municipal=[]
    for f in fs:
        g=fullpoly(f.get('geometry',{}).get('rings',[]));label=f['attributes'].get('concelho')
        if not g.is_empty and label and clip.covers(g):municipal.append((label,transform(trans,g)))
    if not municipal:raise RuntimeError('no_wholly_enclosed_municipalities')
    b=transform(trans,clip).bounds;x0,y0,x1,y1=b
    # Export square cells with consistent georeferencing: fixed nominal 100/200 m.
    for lid,op,tech in [(8,'All fixed networks','Fibre'),(4,'All fixed networks','DOCSIS 3.1'),(5,'All fixed networks','DOCSIS 3.0'),(6,'All fixed networks','ADSL')]:
        src=COV+'/'+str(lid);r={'layer_id':lid,'operator':op,'technology':tech}
        try:
            lmeta,_=get_json(src,{'f':'json'},max_bytes=4000000);entry=legs.get(lid,{})
            palette={}
            # A single-symbol, public polygon layer may have an intentionally empty
            # legend label. Its own exact producer layer name is the published class.
            one=entry.get('legend',[])
            declared=lmeta.get('name','')
            fallback=(len(one)==1 and declared and lmeta.get('geometryType')=='esriGeometryPolygon' and lmeta.get('drawingInfo',{}).get('renderer',{}).get('type')=='simple')
            if fallback:r['single_symbol_layer_name_verified']=declared
            r['renderer']=lmeta.get('drawingInfo',{}).get('renderer',{})
            try:
                v,_=get_json(src+'/query',{'f':'json','where':'1=1','outFields':'data,tecnologia','returnDistinctValues':'true','returnGeometry':'false'},max_bytes=3000000)
                r['source_date_technology_distinct_attributes']=[x.get('attributes',{}) for x in v.get('features',[])] if not v.get('exceededTransferLimit') else []
            except Exception as e:r['date_query_error']=failure(e)
            for e in one:
                label=e.get('label','').strip() or (declared if fallback else '')
                if not e.get('imageData') or not label:continue
                sw=Image.open(io.BytesIO(base64.b64decode(e['imageData']))).convert('RGBA')
                hist=Counter(c[:3] for c in sw.getdata() if c[3]>=128)
                if hist:palette[hist.most_common(1)[0][0]]=label
            r['legend_palette']=[{'rgb':k,'label':v} for k,v in palette.items()];r['source_fields']=clean_fields(lmeta)
            a.append(write_asset(work,f'coverage-grid__{lid}__legend.json',js({'layer':entry,'source_fields':clean_fields(lmeta)}),COV+'/legend','JSON','producer_public_legend_and_source_date',{}))
            if not palette:raise RuntimeError('no_labelled_official_palette')
            renders=[]
            for res in (200,100):
                left=math.floor(x0/res)*res;bottom=math.floor(y0/res)*res;right=math.ceil(x1/res)*res;top=math.ceil(y1/res)*res;w=round((right-left)/res);h=round((top-bottom)/res)
                em,eu=get_json(COV+'/export',{'f':'json','bbox':','.join(map(str,(left,bottom,right,top))),'bboxSR':3763,'imageSR':3763,'size':f'{w},{h}','format':'png32','transparent':'true','layers':f'show:{lid}','dpi':96},max_bytes=4000000)
                href=em.get('href','');ex=em.get('extent') or {}
                if urlparse(href).scheme!='https' or urlparse(href).hostname!='geo.anacom.pt':raise RuntimeError('unexpected_export_host')
                wk=ex.get('spatialReference') or {}
                if 3763 not in (wk.get('wkid'),wk.get('latestWkid')):raise RuntimeError('unexpected_crs')
                b2,_,_=public_get(href,max_bytes=45000000);im=Image.open(io.BytesIO(b2)).convert('RGBA')
                if im.size!=(em.get('width'),em.get('height')):raise RuntimeError('image_size_mismatch')
                arr=np.array(im);flat=arr.reshape(-1,4);cols,counts=np.unique(flat,axis=0,return_counts=True)
                hist={tuple(int(c) for c in k):int(v) for k,v in zip(cols,counts)}
                rend=(arr,ex,hist);renders.append(rend)
                a.append(write_asset(work,f'coverage-grid__{lid}__nominal-{res}m.png',b2,eu,'PNG','producer_public_projected_map_portrayal',{'extent':ex,'width':im.width,'height':im.height,'nominal_pixel_m':res}))
            # RGB encoder shifts at most 5 per channel; stable high-frequency palette
            # in both images, uniquely nearest official label, no unlabeled inference.
            seen=[{col[:3] for col,num in hh.items() if col[3]>=128 and num>=100} for arr,ex,hh in renders]
            common=seen[0]&seen[1];cal={}
            for rgb in common:
                ds=sorted((max(abs(a-b) for a,b in zip(rgb,k)),v) for k,v in palette.items())
                if ds and ds[0][0]<=5 and (len(ds)==1 or ds[1][0]>ds[0][0]+5):cal[rgb]=ds[0][1]
            r['calibrated_palette']=[{'rgb':k,'label':v} for k,v in cal.items()]
            if not cal:raise RuntimeError('no_concordant_public_render_palette')
            byres=[]
            labels=sorted(set(cal.values()))
            for arr,ex,hh in renders:
                h,w=arr.shape[:2];tr=from_bounds(ex['xmin'],ex['ymin'],ex['xmax'],ex['ymax'],w,h)
                masks=rasterize([(g,i+1) for i,(name,g) in enumerate(municipal)],out_shape=(h,w),transform=tr,fill=0,dtype='uint16')
                rgb=(arr[:,:,0].astype(np.uint32)<<16)|(arr[:,:,1].astype(np.uint32)<<8)|arr[:,:,2].astype(np.uint32)
                cls=np.zeros((h,w),np.uint8)
                for col,label in cal.items():cls[(rgb==((col[0]<<16)|(col[1]<<8)|col[2]))&(arr[:,:,3]>=128)]=labels.index(label)+1
                cls[(arr[:,:,3]==0)]=len(labels)+1;total=np.bincount(masks.ravel(),minlength=len(municipal)+1)
                entries={}
                for j,label in enumerate(labels+['TRANSPARENT_UNCLASSIFIED','OTHER_UNCLASSIFIED'],1):
                    condition=(cls==j) if label!='OTHER_UNCLASSIFIED' else (cls==0)
                    count=np.bincount(masks[condition],minlength=len(municipal)+1)
                    for i,(name,g) in enumerate(municipal,1):
                        if total[i]:entries[(name,label)]={'pixels':int(count[i]),'total_pixels':int(total[i]),'share_pct':float(100*count[i]/total[i])}
                byres.append(entries)
            rows=[]
            for key,lo in byres[0].items():
                hi=byres[1].get(key)
                if not hi:continue
                name,label=key;diff=abs(hi['share_pct']-lo['share_pct'])
                rows.append({'layer_id':lid,'operator':op,'technology':tech,'municipality_source_label':name,'legend_class':label,'share_pct_nominal_100m':hi['share_pct'],'share_pct_nominal_200m':lo['share_pct'],'difference_pp':diff,'pixels_100m':hi['pixels'],'municipal_pixels_100m':hi['total_pixels'],'status':'TWO_RESOLUTION_CONCORDANT' if diff<=2 else 'RESOLUTION_SENSITIVE'})
            good=sum(x['status']=='TWO_RESOLUTION_CONCORDANT' and x['legend_class'] not in ['TRANSPARENT_UNCLASSIFIED','OTHER_UNCLASSIFIED'] for x in rows)
            r.update({'rows':len(rows),'class_rows_concordant':good,'municipalities':len(set(x['municipality_source_label'] for x in rows)),'state':'ACQUIRED_PORTRAYAL_CLASS_AREA_SHARES' if good else 'NO_CONCORDANT_SHARES'})
            a.append(writecsv(work,f'coverage-grid__{lid}__municipal-portrayal-shares.csv',rows,src,'derived_visible_map_class_area_shares_two_resolutions_not_native_raster',r.copy()))
        except Exception as e:r['error']=failure(e)
        info['layers'].append(r)
    info['state']='ACQUIRED_PUBLIC_PORTRAYAL_AREA_SHARES' if any(r.get('class_rows_concordant') for r in info['layers']) else 'NO_VERIFIED_CLASS_AREA_SHARES';a.append(receipt(work,'anacom-projected-fixed-coverage-grid',info,COV));return a,info
def chart(work):
    a=[];r=next(x for x in REPORTS if x['id']=='F306');tok=os.environ['MN_PRIVATE_SINK_TOKEN'];b=req('GET',f'{API}/repos/{REPO}/releases/assets/{r["asset_id"]}',tok,headers={'Accept':'application/octet-stream'}).content
    assert hashlib.sha256(b).hexdigest()==r['sha256'];info={'producer':'ANACOM','source_url':r['url'],'source_pdf_sha256':r['sha256'],'figures':[]}
    with pdfplumber.open(io.BytesIO(b)) as pdf:
        for page,fig in [(35,18),(36,19)]:
            p=pdf.pages[page-1];ww=p.extract_words();start=None
            for i,w in enumerate(ww[:-1]):
                if w['text']=='Figura' and ww[i+1]['text']==str(fig):start=w['top'];break
            if start is None:continue
            end=next((x['top'] for x in ww if x['top']>start+45 and x['text'].startswith('Fonte')),p.height-40)
            crop=p.crop((0,max(0,start),p.width,min(p.height,end)));im=crop.to_image(resolution=400).original
            with tempfile.NamedTemporaryFile(suffix='.png') as tf:
                im.save(tf.name);v=subprocess.run(['tesseract',tf.name,'stdout','--psm','11','tsv'],capture_output=True,text=True,timeout=60)
            lines=list(csv.DictReader(io.StringIO(v.stdout),delimiter='\t'));num=[]
            for x in lines:
                t=x['text'].strip()
                if re.fullmatch(r'\d{1,2}(?:[,.]\d+)?%?',t):
                    num.append({'text':t,'x':round((int(x['left'])+int(x['width'])/2)/im.width,4),'y':round((int(x['top'])+int(x['height'])/2)/im.height,4),'confidence':x['conf']})
            info['figures'].append({'pdf_page':page,'figure':fig,'candidate_numeric_labels':num,'crop_bounds':[0,start,p.width,end],'state':'OCR_CANDIDATES_ONLY'})
    info['state']='PRIMARY_PDF_CROPPED_CHART_LABEL_EVIDENCE';a.append(receipt(work,'anacom-consumer-chart-labels',info,r['url']));return a,info
if __name__=='__main__':
    mode=sys.argv[1];fun={'grid':covergrid,'satellite':satellite,'chart':chart}[mode];batch='anacom-fixed-portrayal-grid-'+mode;result={}
    def f(work):
        a,i=fun(work)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-'+batch+'-'+sig[:20]
        return a,i
    preserve(batch,f);stage(result['tag'])

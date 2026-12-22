"""Targeted ANACOM territorial recovery. Public aggregate and controlled-study services only.
NET.mede: diagnose exact producer images preserved previously; recover only verified portrayal labels.
Controlled QoS: public professional ANACOM tests, aggregate by public municipality; no raw point or subscriber data saved.
Coverage: metadata plus public operator coverage polygons when declared aggregate coverage footprints, not networks or address data.
"""
import base64,csv,hashlib,io,json,math,os,re,statistics,sys,unicodedata,datetime
from collections import Counter,defaultdict
from PIL import Image
from shapely.geometry import Polygon,Point
from shapely.strtree import STRtree
from mn_public_acquisition.digital_resistance_recovery import get_json,public_get,write_asset,receipt,failure
from mn_public_acquisition.digital_preintake_batch import API,REPO,req
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.anacom_public_wms import stage
from mn_public_acquisition.netmede_geoanacom_portrayals import ROOT,IDS,BBOX,SIZES,poly,points
PUB='https://geo.anacom.pt/server/rest/services/publico'
MON=PUB+'/MonitorizacaoFiscalizacaoEspetro_Pub/MapServer'
COV=PUB+'/CoberturaQoS_Pub/MapServer'
OLD='mn-preintake-digital-resistance-netmede-geoanacom-portrayals-d952bc4ea07f6d4182ea'
LEG='mn-preintake-digital-resistance-netmede-geoanacom-652f984523b2a41a4560'
def js(o):return (json.dumps(o,ensure_ascii=False,indent=2)+'\n').encode()
def norm(s):return ''.join(c for c in unicodedata.normalize('NFKD',str(s).lower()) if not unicodedata.combining(c))
def oldrelease(tag):
    token=os.environ['MN_PRIVATE_SINK_TOKEN'];r=req('GET',f'{API}/repos/{REPO}/releases/tags/{tag}',token).json()
    aa=req('GET',f'{API}/repos/{REPO}/releases/{r["id"]}/assets?per_page=100',token).json()
    m=next(x for x in aa if x['name']=='batch-manifest.json');raw=req('GET',f'{API}/repos/{REPO}/releases/assets/{m["id"]}',token,headers={'Accept':'application/octet-stream'}).content
    obj=json.loads(raw);assert obj['tag']==tag and obj['state']=='PRIVATE_ASSETS_READBACK_PASS'
    by={x['asset_name']:x for x in obj['assets']}
    def read(name):
        x=by[name];b=req('GET',f'{API}/repos/{REPO}/releases/assets/{x["asset_id"]}',token,headers={'Accept':'application/octet-stream'}).content
        if len(b)!=x['bytes'] or hashlib.sha256(b).hexdigest()!=x['sha256']:raise RuntimeError('old_readback_mismatch')
        return b
    return read,by
def histogram(im):
    return [{'rgba':list(c),'pixels':n} for c,n in Counter(im.getdata()).most_common(15)]
def sample(im,ex,pts,colors):
    w,h=im.size;matched=[];seen=Counter()
    for p in pts:
        x=int((p.x-ex['xmin'])/(ex['xmax']-ex['xmin'])*w);y=int((ex['ymax']-p.y)/(ex['ymax']-ex['ymin'])*h)
        if x<1 or y<1 or x>=w-1 or y>=h-1:continue
        px=[im.getpixel((x+dx,y+dy)) for dx in [-1,0,1] for dy in [-1,0,1]]
        rgb=Counter(c[:3] for c in px if c[3]>0);seen.update(px)
        if not rgb:continue
        color,n=rgb.most_common(1)[0]
        if n>=8 and color in colors:matched.append(colors[color])
    vals=Counter(matched);return (next(iter(vals)) if len(vals)==1 and sum(vals.values())>=3 else None),dict(vals),[{'rgba':list(c),'n':n} for c,n in seen.most_common(5)]
def netmede(work):
    a=[];info={'producer':'ANACOM','source_url':ROOT,'scope':'Same exact prior public map PNGs, readback by SHA256; Calibrated map-render palette: mutually unique nearest official renderer AND legend RGB, max per-channel difference 5, common high-frequency RGB in both independently sized map renders, no ambiguous assignments. No hidden metric attribute requests.','layers':[]}
    read,by=oldrelease(OLD);lread,lby=oldrelease(LEG)
    legname=next(k for k in lby if 'public-legend.json' in k);legend=json.loads(lread(legname));legs={x['layerId']:x['legend'] for x in legend}
    for i in IDS:
        meta={'layer_id':i,'state':'NO_PUBLIC_CLASS_VALUES_ACQUIRED'};src=ROOT+'/'+str(i)
        try:
            render=json.loads(read(f'NETmede__{i}__public-renderer.json'));renderer=render['renderer']
            expected={tuple(e['symbol']['color'][:3]):e['label'].strip() for e in renderer['classBreakInfos']}
            swatches={};conflicts=[]
            for e in legs.get(i,[]):
                if not e.get('imageData'):continue
                sw=Image.open(io.BytesIO(base64.b64decode(e['imageData']))).convert('RGBA')
                hist=Counter(c[:3] for c in sw.getdata() if c[3]>0);label=e['label'].strip()
                if not hist:continue
                rgb=hist.most_common(1)[0][0];swatches[rgb]=label
                if rgb in expected and expected[rgb]!=label:conflicts.append({'rgb':rgb,'renderer':expected[rgb],'legend':label})
            colors={k:v for k,v in expected.items() if not any(tuple(x['rgb'])==k for x in conflicts)}
            # Legend swatch is independent official portrayal symbol. Accept a color only
            # when the producer renderer agrees with it or it is not an occupied renderer RGB.
            for k,v in swatches.items():
                if k not in expected and v in expected.values():colors[k]=v
            meta.update({'renderer_colors':[{'rgb':k,'label':v} for k,v in expected.items()],'legend_swatch_colors':[{'rgb':k,'label':v} for k,v in swatches.items()],'conflicts':conflicts,'accepted_colors':[{'rgb':k,'label':v} for k,v in colors.items()]})
            rasters=[]
            for w,h in SIZES:
                name=f'NETmede__{i}__mainland-render-{w}x{h}.png';im=Image.open(io.BytesIO(read(name))).convert('RGBA');ex=by[name]['profile']['extent']
                hi=Counter(im.getdata());matched=sum(n for col,n in hi.items() if col[:3] in colors and col[3]>0)
                rasters.append((im,ex))
                meta.setdefault('render_profiles',[]).append({'name':name,'sha256':by[name]['sha256'],'dominant':histogram(im),'exact_legend_rgb_nonzero_alpha_pixels':matched,'total_pixels':im.width*im.height})
            # ArcGIS PNG encoder has stable 1-5 channel shifts. Calibrate only dominant
            # opaque/semi-opaque RGB occurring in both resolutions, independently matched
            # against both official palettes. Large colour separation avoids ambiguity.
            def close_match(rgb,palette):
                ds=sorted((max(abs(a-b) for a,b in zip(rgb,k)),v,k) for k,v in palette.items())
                if ds and ds[0][0]<=5 and (len(ds)==1 or ds[1][0]>ds[0][0]+10):return ds[0]
                return None
            pal=[]
            for im,ex in rasters:
                hist=Counter(c for c in im.getdata() if c[3]>=150);pal.append({k[:3] for k,n in hist.items() if n>=1000})
            common=pal[0]&pal[1];colors={};cal=[]
            if not conflicts:
                for c in sorted(common):
                    e=close_match(c,expected);l=close_match(c,swatches)
                    if e and l and e[1]==l[1]:
                        colors[c]=e[1];cal.append({'render_rgb':c,'label':e[1],'renderer_rgb':e[2],'swatch_rgb':l[2],'max_channel_error_renderer':e[0],'max_channel_error_legend':l[0]})
            if len(set(colors.values()))!=len(colors):raise RuntimeError('nonunique_palette_calibration')
            meta['calibrated_render_palette']=cal
            feats,fu=get_json(src+'/query',{'f':'json','where':'1=1','geometry':','.join(map(str,BBOX)),'geometryType':'esriGeometryEnvelope','inSR':4326,'spatialRel':'esriSpatialRelIntersects','returnGeometry':'true','outSR':4326,'outFields':'objectid,concelho,data','maxAllowableOffset':0.00005},max_bytes=60000000)
            fs=feats.get('features',[])
            if feats.get('exceededTransferLimit') or len(fs)<250 or len(fs)>278:raise RuntimeError('unexpected_mainland_polygon_count')
            if any(f['attributes'].get('data')!='2T2025' for f in fs):raise RuntimeError('source_date_changed_no_cross_vintage_join')
            rows=[];samplediag=[]
            for feat in fs:
                at=feat['attributes'];g=poly(feat['geometry']['rings'])
                if g.is_empty:continue
                pts=points(g,at['objectid'])
                matches=[sample(im,ex,pts,colors) for im,ex in rasters]
                good=matches[0][0] and matches[0][0]==matches[1][0]
                rows.append({'layer_id':i,'metric':render['name'],'municipality_source_label':at['concelho'],'objectid':at['objectid'],'source_period':at['data'],'producer_display_band':matches[0][0] if good else '', 'status':'TWO_RENDER_CONCORDANT' if good else 'UNRESOLVED','sample_1':json.dumps(matches[0][1],ensure_ascii=False),'sample_2':json.dumps(matches[1][1],ensure_ascii=False)})
                if at['concelho'] in ('Porto','Braga','Bragança','Vila Real','Viana do Castelo','Mirandela'):
                    samplediag.append({'municipality':at['concelho'],'sample_colors':[m[2] for m in matches],'band':matches[0][0] if good else None})
            if len({r['objectid'] for r in rows})!=len(rows):raise RuntimeError('duplicate_oid')
            good=[r for r in rows if r['status']=='TWO_RENDER_CONCORDANT'];buf=io.StringIO();w=csv.DictWriter(buf,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
            a.append(write_asset(work,f'NETmede__{i}__recovered-display-bands.csv',buf.getvalue().encode(),src,'CSV','producer_portrayal_range_transcription_two_render_verified',{'rows':len(rows),'class_values':len(good),'unresolved':len(rows)-len(good),'classes':dict(Counter(r['producer_display_band'] for r in good)),'source_period':'2T2025'}))
            meta.update({'state':'ACQUIRED_PUBLIC_CLASS_VALUES' if good else 'NO_CONCORDANT_VALUES','rows':len(rows),'class_values':len(good),'unresolved':len(rows)-len(good),'classes':dict(Counter(r['producer_display_band'] for r in good)),'sample_norte':samplediag})
            # Public feature popup is documented by layer metadata; only one sample, and no
            # disabled or nonexposed raw fields queried. Preserve a safe status, not raw popup.
            if i==101:
                try:
                    p=next(x for x in rows if x['municipality_source_label']=='Porto')
                    pop,_=get_json(src+'/'+str(p['objectid'])+'/htmlPopup',{'f':'json'},max_bytes=2000000)
                    html=pop.get('content') or pop.get('html') or ''
                    meta['public_popup_probe']={'response_keys':list(pop),'has_html':bool(html),'contains_mbps':bool(re.search(r'Mbps',str(html),re.I))}
                except Exception as e:meta['public_popup_probe']={'error':failure(e)}
        except Exception as e:meta['error']=failure(e)
        info['layers'].append(meta)
    info['class_values']=sum(x.get('class_values',0) for x in info['layers']);info['rows']=sum(x.get('rows',0) for x in info['layers']);info['state']='ACQUIRED_PUBLIC_CLASS_VALUES' if info['class_values'] else 'NO_PUBLIC_CLASS_VALUES_ACQUIRED'
    info['qualification']='Only published ranges, not exact measured speeds or counts. Calibrated by stable dual-render palette and mutually unique nearest official legend and renderer; no inferred exact values.'
    a.append(receipt(work,'netmede-verified-portrayal-diagnostics',info,ROOT));return a,info

def writecsv(work,name,rows,url,role,profile):
    if not rows:return None
    cols=list(dict.fromkeys(k for r in rows for k in r));o=io.StringIO();w=csv.DictWriter(o,fieldnames=cols);w.writeheader();w.writerows(rows)
    return write_asset(work,name,o.getvalue().encode(),url,'CSV',role,profile)
def clean_fields(meta):
    return [{'name':x['name'],'alias':x.get('alias'),'type':x.get('type'),'domain':x.get('domain')} for x in meta.get('fields',[])]
def layer_info(meta):
    return {k:meta.get(k) for k in ('id','name','description','geometryType','capabilities','maxRecordCount','objectIdField','displayField','fields','timeInfo','htmlPopupType','drawingInfo','copyrightText','extent')}
def isprivate(name):
    return bool(re.search(r'(^|[^a-z])(ip|mac|imei|imsi|uuid|guid|globalid|user|userid|msisdn|morada|address|telefone|phone|device|sessionid|subscriber|assinante|cellid|cell_id|siteid|antena|station|latitude|longitude)([^a-z]|$)',norm(name)))
def query_all(src,meta,fields,params,geom=False,cap=60000):
    u=src+'/query';q={'f':'json','where':'1=1',**params}
    cnt,_=get_json(u,{**q,'returnCountOnly':'true'},max_bytes=1000000);n=cnt.get('count')
    if not isinstance(n,int) or n<1 or n>cap:raise RuntimeError('count_outside_bounded_scope_'+str(n))
    ids,_=get_json(u,{**q,'returnIdsOnly':'true'},max_bytes=5000000);oids=ids.get('objectIds') or [];oid=ids.get('objectIdFieldName')
    if len(set(oids))!=n or not oid:raise RuntimeError('count_id_mismatch')
    out=[];fields=list(dict.fromkeys([oid,*fields]));size=min(500,meta.get('maxRecordCount') or 500)
    for k in range(0,n,size):
        pp=oids[k:k+size]
        j,_=get_json(u,{'f':'json','objectIds':','.join(map(str,pp)),'outFields':','.join(fields),'returnGeometry':'true' if geom else 'false',**({'outSR':4326,'maxAllowableOffset':0.00005} if geom else {})},max_bytes=30000000)
        fs=j.get('features',[])
        if j.get('exceededTransferLimit') or len(fs)!=len(pp) or {f['attributes'].get(oid) for f in fs}!=set(pp):raise RuntimeError('page_id_mismatch')
        out.extend(fs)
    return out,oid,n
def bbox_params(box):return {'geometry':','.join(map(str,box)),'geometryType':'esriGeometryEnvelope','inSR':4326,'spatialRel':'esriSpatialRelIntersects'}
def public_qos(work):
    a=[];info={'producer':'ANACOM','source_url':MON,'scope':'Public professional controlled-study measurements (not user NET.mede voluntary tests); retain only municipal aggregate results; no individual point coordinates, device identifiers or topology. Norte-related envelope with actual municipality attribution.','layers':[]}
    bbox=(-9.15,40.5,-6.0,42.30);params=bbox_params(bbox);service,url=get_json(MON,{'f':'json'},max_bytes=6000000)
    by={x['id']:x for x in service.get('layers',[])};info['public_group']=by.get(46)
    if 'Medições ANACOM' not in by.get(46,{}).get('name',''):raise RuntimeError('controlled_source_identity_not_verified')
    a.append(write_asset(work,'qos__public-controlled-layer-catalogue.json',js({'root':MON,'group':by[46],'layers':[by.get(x) for x in (50,60,51,47,48,56,55)]}),url,'JSON','producer_public_controlled_service_metadata',{}))
    polygons=[];names=[];reportrows=[]
    try:
        src=MON+'/50';m,u=get_json(src,{'f':'json'},max_bytes=4000000);info['municipal_layer_fields']=clean_fields(m);a.append(write_asset(work,'qos__municipal-layer-metadata.json',js(layer_info(m)),u,'JSON','producer_public_municipal_study_metadata',{}))
        fields=[f['name'] for f in m.get('fields',[]) if not isprivate(f['name']+' '+str(f.get('alias'))) and (re.search(r'concelh|municip|dico|nut[s]?|data|ano|period|estudo|relatorio|(^|_)url($|_)|link|descricao|designac',norm(f['name']+' '+str(f.get('alias')))) and f.get('type') not in ('esriFieldTypeGeometry','esriFieldTypeBlob','esriFieldTypeRaster'))]
        geonames=[x for x in fields if re.search(r'concelh|municip',norm(x))]
        fs,oid,n=query_all(src,m,fields,params,True,500)
        for f in fs:
            at=f['attributes'];name=next((str(at[x]) for x in geonames if at.get(x)),None)
            if not name:continue
            g=poly(f.get('geometry',{}).get('rings',[]))
            if g.is_empty:continue
            polygons.append(g);names.append(name);reportrows.append({**at,'municipality_label':name})
        if reportrows:
            a.append(writecsv(work,'qos__municipal-study-inventory.csv',reportrows,src,'producer_public_municipal_study_inventory_not_test_results',{'rows':len(reportrows),'distinct_municipal_labels':len(set(names))}))
        info['municipal_study_inventory']={'query_count':n,'rows':len(reportrows),'municipality_labels':sorted(set(names))}
    except Exception as e:info['municipal_inventory_error']=failure(e)
    tree=STRtree(polygons) if polygons else None
    for layer,op,kind in [(60,'MEO','voice'),(51,'NOS','voice'),(47,'Vodafone','voice'),(48,'MEO','data'),(56,'NOS','data'),(55,'Vodafone','data')]:
        src=MON+'/'+str(layer);r={'layer_id':layer,'operator':op,'service':kind,'state':'NO_PUBLIC_MEASURE_VALUES'}
        try:
            m,u=get_json(src,{'f':'json'},max_bytes=4000000);f=clean_fields(m);r['metadata_fields']=f;r['renderer_field']=m.get('drawingInfo',{}).get('renderer',{}).get('field1') or m.get('drawingInfo',{}).get('renderer',{}).get('field');r['description']=m.get('description')
            a.append(write_asset(work,f'qos__{layer}__layer-metadata.json',js(layer_info(m)),u,'JSON','producer_public_controlled_layer_metadata',{'layer_id':layer}))
            if m.get('geometryType')!='esriGeometryPoint':raise RuntimeError('expected_published_controlled_point_layer')
            eligible=[x for x in f if not isprivate(x['name']+' '+str(x.get('alias'))) and x['type'] not in ('esriFieldTypeGeometry','esriFieldTypeGUID','esriFieldTypeGlobalID','esriFieldTypeOID','esriFieldTypeBlob','esriFieldTypeRaster')]
            geo=[x['name'] for x in eligible if re.search(r'concelh|municip',norm(x['name']+' '+str(x.get('alias'))))]
            period=[x['name'] for x in eligible if x['type']=='esriFieldTypeDate' or re.search(r'(^data$|^ano$|^date$|periodo|trimestre|campanha|estudo|tecnologia|technology)',norm(x['name']+' '+str(x.get('alias'))))]
            measures=[x for x in eligible if re.search(r'download|upload|latenc|delay|jitter|velocidade|debito|throughput|sucesso|resultad|qualidade|estado|status|duracao|acessibil|retenc|chamada|^dl$|^ul$',norm(x['name']+' '+str(x.get('alias')))) and x['name'] not in geo+period]
            r['public_metric_fields']=measures;r['municipal_fields']=geo;r['period_fields']=period
            # Publicly exposed renderer fields also count only if actually present in field list
            # and represent a measurement/result (not geometry, date or private identifier).
            if r['renderer_field'] and any(x['name']==r['renderer_field'] for x in eligible) and r['renderer_field'] not in geo+period and not any(x['name']==r['renderer_field'] for x in measures):
                x=next(x for x in eligible if x['name']==r['renderer_field'])
                if re.search(r'valor|value|class|result|categoria|medic|sucesso|resultado',norm(x['name']+' '+str(x.get('alias')))):measures.append(x)
            if not measures:continue
            if not geo and not tree:raise RuntimeError('municipal_attribution_not_available')
            fs,oid,n=query_all(src,m,[*geo,*period,*[x['name'] for x in measures]],params,not bool(geo),60000)
            groups=defaultdict(list);missing_geo=0
            for feat in fs:
                at=feat['attributes'];name=next((str(at[k]) for k in geo if at.get(k)),None)
                if not name and tree and feat.get('geometry'):
                    g=feat['geometry'];p=Point(g['x'],g['y']);ix=[int(k) for k in tree.query(p,predicate='within')]
                    if len(ix)==1:name=names[ix[0]]
                if not name:missing_geo+=1;continue
                def period_value(k):
                    v=at.get(k)
                    if next(x['type'] for x in eligible if x['name']==k)=='esriFieldTypeDate':
                        try:return str(datetime.datetime.fromtimestamp(float(v)/1000,datetime.timezone.utc).year) if v is not None else 'UNKNOWN_YEAR'
                        except (ValueError,TypeError,OverflowError,OSError):return 'UNKNOWN_YEAR'
                    return str(v) if v is not None and v!='' else 'UNSPECIFIED'
                pb=tuple(period_value(k) for k in period)
                for mf in measures:
                    v=at.get(mf['name'])
                    if v is not None and v!='':groups[(name,pb,mf['name'])].append(v)
            rows=[]
            for (name,pb,field),vals in sorted(groups.items()):
                alias=next(x.get('alias') for x in measures if x['name']==field)
                base={'layer_id':layer,'operator':op,'controlled_service':kind,'municipality_source_label':name,'period_fields':json.dumps({(k+'_utc_year' if next(x['type'] for x in eligible if x['name']==k)=='esriFieldTypeDate' else k):v for k,v in zip(period,pb)},ensure_ascii=False),'metric_source_field':field,'metric_source_alias':alias,'n_valid':len(vals)}
                mf=next(x for x in measures if x['name']==field);domain=mf.get('domain') or {}
                if domain.get('type')=='codedValue':
                    code_names={str(x['code']):x['name'] for x in domain.get('codedValues',[])}
                    for val,count in sorted(Counter(str(v) for v in vals).items()):
                        rows.append({**base,'aggregation':'category_count','source_category':val,'category_label':code_names.get(val,'UNMAPPED_SOURCE_CODE'),'category_count':count})
                elif all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in vals):
                    rows.append({**base,'aggregation':'count_mean_median_min_max_source_unit','mean':statistics.fmean(vals),'median':statistics.median(vals),'min':min(vals),'max':max(vals)})
                else:
                    for val,count in Counter(str(v) for v in vals).items():
                        if len(val)<=120:rows.append({**base,'aggregation':'category_count','source_category':val,'category_count':count})
            if rows:
                a.append(writecsv(work,f'qos__{layer}__municipal-measurement-aggregates.csv',rows,src,'derived_from_public_ANACOM_controlled_measurements_municipal_aggregates',{'rows':len(rows),'source_records':n,'unmatched_municipal_records':missing_geo,'municipalities':len(set(x['municipality_source_label'] for x in rows)),'fields':[x['name'] for x in measures]}))
            r.update({'state':'ACQUIRED_CONTROLLED_QOS_MUNICIPAL_AGGREGATES' if rows else 'NO_ATTRIBUTABLE_MEASUREMENTS','source_records':n,'unmatched_municipal_records':missing_geo,'rows':len(rows),'municipalities':len(set(x['municipality_source_label'] for x in rows)),'sample_aggregates':rows[:6],'municipality_labels':sorted(set(x['municipality_source_label'] for x in rows)),'period_groups':sorted(set(x['period_fields'] for x in rows)),'source_measure_fields':sorted(set(x['metric_source_field'] for x in rows))})
        except Exception as e:r['error']=failure(e)
        info['layers'].append(r)
    info['municipal_aggregate_rows']=sum(x.get('rows',0) for x in info['layers']);info['state']='ACQUIRED_CONTROLLED_QOS_MUNICIPAL_AGGREGATES' if info['municipal_aggregate_rows'] else ('ACQUIRED_MUNICIPAL_STUDY_INVENTORY_ONLY' if reportrows else 'NO_CONTROLLED_QOS_DATA')
    info['qualification']='Only controlled-study samples; no extrapolation to population or broadband coverage. Source alias/unit retained; coded domains represented by category counts, not means; timestamp converted to UTC calendar year, campaign and published technology retained. No inferred date or extrapolation.'
    a.append(receipt(work,'anacom-controlled-qos-territorial',info,MON));return a,info

def coverage(work):
    a=[];info={'producer':'ANACOM','source_url':PUB,'scope':'Public source directory and coverage/QoS service coverage footprint/raster descriptors only; no building points, addresses, individual telemetry or detailed network topology.','services':[]}
    d,u=get_json(PUB,{'f':'json'},max_bytes=4000000);services=[x for x in d.get('services',[]) if x.get('name') in ['publico/CoberturaQoS_Pub','publico/Rede_Fixa','publico/Rede_Móvel','publico/Satelite','publico/Coberturas_Disponiveis']]
    a.append(write_asset(work,'coverage__public-source-directory-selected.json',js(services),u,'JSON','producer_public_service_directory',{'services':len(services)}))
    for ss in services:
        root='https://geo.anacom.pt/server/rest/services/'+ss['name']+'/'+ss['type'];rec={'service':ss['name'],'source_url':root,'state':'PUBLIC_SERVICE_METADATA_ONLY','layers':[]}
        try:
            j,su=get_json(root,{'f':'json'},max_bytes=8000000)
            ls=j.get('layers',[]);rec['layer_catalogue']=ls;rec['tables']=[{'id':x['id'],'name':x.get('name')} for x in j.get('tables',[])];rec['capabilities']=j.get('capabilities')
            a.append(write_asset(work,'coverage__'+norm(ss['name']).replace('/','-')+'__service.json',js({'source_url':root,'layers':ls,'tables':rec['tables'],'capabilities':rec['capabilities'],'mapName':j.get('mapName'),'copyrightText':j.get('copyrightText')}),su,'JSON','producer_public_coverage_service_metadata',{'layers':len(ls)}))
            for x in ls:
                if x.get('subLayerIds') or x.get('geometryType')=='esriGeometryPoint':continue
                if re.search(r'esta[cç][aã]o|antena|torre|infraestrutur|ponto de rede|site|edific|morada|limite administrativo',x.get('name',''),re.I):continue
                if len(rec['layers'])>=20:break
                src=root+'/'+str(x['id'])
                try:
                    meta,mu=get_json(src,{'f':'json'},max_bytes=4000000);r={'id':x['id'],'name':x['name'],'type':meta.get('type'),'geometry':meta.get('geometryType'),'capabilities':meta.get('capabilities'),'fields':clean_fields(meta)}
                    a.append(write_asset(work,'coverage__'+norm(ss['name']).replace('/','-')+'__'+str(x['id'])+'.json',js(layer_info(meta)),mu,'JSON','producer_public_coverage_layer_metadata',{'layer_id':x['id']}))
                    if meta.get('geometryType')=='esriGeometryPolygon' and 'Query' in str(meta.get('capabilities')) and re.search(r'cobertura|rede|satelit|[2345]g|lte|gsm|umts|fibra|ftth',norm(x.get('name',''))):
                        # Count only first. No point-level or topology extraction.
                        v,_=get_json(src+'/query',{'f':'json','where':'1=1',**bbox_params((-9.15,40.5,-6.0,42.30)),'returnCountOnly':'true'},max_bytes=1000000);r['norte_envelope_public_polygon_count']=v.get('count')
                    rec['layers'].append(r)
                except Exception as e:rec['layers'].append({'id':x['id'],'name':x['name'],'error':failure(e)})
        except Exception as e:rec['error']=failure(e)
        info['services'].append(rec)
    info['state']='PUBLIC_COVERAGE_SOURCE_CANDIDATES_VERIFIED';a.append(receipt(work,'anacom-coverage-published-service-candidates',info,PUB));return a,info

if __name__=='__main__':
    mode=sys.argv[1];fun={'netmede':netmede,'qos':public_qos,'coverage':coverage}[mode];batch='anacom-territorial-calibrated-'+mode;result={}
    def f(work):
        a,i=fun(work)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-'+batch+'-'+sig[:20]
        return a,i
    preserve(batch,f);stage(result['tag'])

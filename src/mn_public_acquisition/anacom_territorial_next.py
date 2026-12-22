"""Public coverage polygon extraction and private original report evidence inspection."""
import os,io,json,hashlib,sys,re,gzip,subprocess,tempfile
from collections import Counter
import pdfplumber
from shapely.geometry import mapping,box
from shapely.ops import unary_union,transform
from pyproj import Transformer
from mn_public_acquisition.anacom_territorial_recovery import *
REPORTS=json.loads("[{\"id\":\"F300\",\"title\":\"ANACOM STAT — Desenvolvimento do 5G em Portugal\",\"asset_id\":918854800,\"sha256\":\"233d1580686c4b51eae9eb0aaed02491501bbb2b05bb92070897e7c2efac1cd9\",\"url\":\"https://stat.anacom.pt/_api/cr8db_stat_staticreports(6b32f2f8-a2b9-f011-bbd2-7ced8d2ea891)/cr8db_filept/$value\",\"pages\":30},{\"id\":\"F301\",\"title\":\"ANACOM STAT — Serviço de acesso à Internet em local fixo — relatório e visual Power BI\",\"asset_id\":918855036,\"sha256\":\"252a344a9b2f611ea3dae1e688c6a8d220737ad93a267276ed2cb914f1866cd8\",\"url\":\"https://stat.anacom.pt/_api/cr8db_stat_staticreports(cc2bd9a9-2786-ef11-ac21-002248a2e6c8)/cr8db_filept/$value\",\"pages\":26},{\"id\":\"F305\",\"title\":\"ANACOM STAT — Competências digitais\",\"asset_id\":919061278,\"sha256\":\"79fd3703f5e7883aae2a2958d2f505c5bdb8004b6d962fb624d37b040af69a93\",\"url\":\"https://stat.anacom.pt/_api/cr8db_stat_staticreports(e9fd7225-2886-ef11-ac21-002248a2e6c8)/cr8db_filept/$value\",\"pages\":33},{\"id\":\"F306\",\"title\":\"ANACOM STAT — O consumidor de comunicações eletrónicas\",\"asset_id\":919061352,\"sha256\":\"5698df0267f13700c0c5216463e247070831b5823b0082ca81df955e512b86a6\",\"url\":\"https://stat.anacom.pt/_api/cr8db_stat_staticreports(318a9118-2886-ef11-ac21-002248a2e6c8)/cr8db_filept/$value\",\"pages\":43},{\"id\":\"F307\",\"title\":\"ANACOM STAT — Serviços over-the-top\",\"asset_id\":919061085,\"sha256\":\"9bc0160da62d70eb7beb39391b9586bf6e4271a02c7d7f9e86cb82b77f2fb54e\",\"url\":\"https://stat.anacom.pt/_api/cr8db_stat_staticreports(8b95834b-2886-ef11-ac21-002248a2e6c8)/cr8db_filept/$value\",\"pages\":26}]")
def geography(work):
    a=[];info={'producer':'ANACOM','source_url':COV,'scope':'Producer public coverage footprint polygons only, bounded Norte envelope; no building points or network topology. Geometry requested with 0.00005-degree maximum allowable offset, not physical network routes.','layers':[]}
    params=bbox_params((-9.15,40.5,-6.0,42.30))
    municipalities=[]
    try:
        src=ROOT+'/101';m,u=get_json(src,{'f':'json'},max_bytes=4000000);fs,oid,n=query_all(src,m,['concelho','data'],params,True,400)
        for f in fs:
            at=f['attributes'];g=poly(f['geometry']['rings'])
            if at.get('concelho') and not g.is_empty:municipalities.append((at['concelho'],g))
    except Exception as e:info['municipality_error']=failure(e)
    for i,name,fields in [(8,'Fibra Ótica',['tecnologia','data']),(116,'Satélite',['vel_dl_sat','vel_ul_sat','vel_pc_dl_sat','vel_pc_ul_sat','data','operador_txt'])]:
        rec={'layer_id':i,'layer_name':name};src=COV+'/'+str(i)
        try:
            m,u=get_json(src,{'f':'json'},max_bytes=4000000)
            if m.get('geometryType')!='esriGeometryPolygon' or 'Query' not in str(m.get('capabilities')):raise RuntimeError('no_public_polygon_query')
            a.append(write_asset(work,f'coverage__{i}__metadata.json',js(layer_info(m)),u,'JSON','producer_coverage_polygon_metadata',{}))
            fields=[x for x in fields if x in {f['name'] for f in m.get('fields',[])}]
            q={'f':'json','where':'1=1',**params};v,_=get_json(src+'/query',{**q,'returnCountOnly':'true'},max_bytes=1000000);n=v.get('count');ids,_=get_json(src+'/query',{**q,'returnIdsOnly':'true'},max_bytes=4000000)
            oids=ids.get('objectIds') or [];oid=ids.get('objectIdFieldName')
            if not isinstance(n,int) or n<1 or n>5000 or len(set(oids))!=n or not oid:raise RuntimeError('count_ids_mismatch_or_bound')
            out=[];errors=[];clip=box(-9.15,40.5,-6.0,42.30)
            for k in range(0,n,40):
                pp=oids[k:k+40]
                try:
                    j,_=get_json(src+'/query',{'f':'json','objectIds':','.join(map(str,pp)),'outFields':','.join([oid,*fields]),'returnGeometry':'true','outSR':'4326','maxAllowableOffset':'0.00005'},max_bytes=35000000)
                    fs=j.get('features',[])
                    if j.get('exceededTransferLimit') or len(fs)!=len(pp) or {f['attributes'].get(oid) for f in fs}!=set(pp):raise RuntimeError('page_id_mismatch')
                    for f in fs:
                        g=poly(f.get('geometry',{}).get('rings',[]))
                        if g.is_empty:continue
                        if not g.is_valid:g=g.buffer(0)
                        g=g.intersection(clip)
                        if not g.is_empty:out.append({'type':'Feature','properties':f['attributes'],'geometry':mapping(g)})
                except Exception as e:errors.append({'batch_start':k,'size':len(pp),'error':failure(e)})
            rec.update({'source_query_count':n,'geometry_features':len(out),'failed_batches':errors,'published_periods':dict(Counter(str(x['properties'].get('data')) for x in out)),'municipal_boundaries':len(municipalities)})
            if out:
                fc={'type':'FeatureCollection','features':out};raw=gzip.compress(js(fc),mtime=0)
                a.append(write_asset(work,f'coverage__{i}__norte-envelope.geojson.gz',raw,src,'GeoJSON.GZIP','producer_coverage_footprint_polygon_bounded_clipped_geometry',rec.copy()))
                rec['state']='ACQUIRED_PUBLIC_FOOTPRINTS_PARTIAL' if errors else 'ACQUIRED_PUBLIC_FOOTPRINTS'
                if not errors and i==8 and municipalities:
                    from shapely.geometry import shape
                    tr=Transformer.from_crs(4326,3763,always_xy=True).transform
                    periods=sorted(set(str(f['properties'].get('data')) for f in out))
                    rr=[]
                    # Do not combine source periods; use only wholly enclosed municipalities.
                    for per in periods:
                        gs=[transform(tr,shape(f['geometry'])) for f in out if str(f['properties'].get('data'))==per]
                        uni=unary_union(gs)
                        for label,g in municipalities:
                            if not clip.covers(g):continue
                            pg=transform(tr,g);total=pg.area
                            if total<=0:continue
                            ar=pg.intersection(uni).area
                            rr.append({'municipality_source_label':label,'source_period':per,'published_footprint_area_km2':ar/1e6,'municipal_area_km2':total/1e6,'published_footprint_area_pct':100*ar/total,'source':'ANACOM public fibre footprint, not household/service availability'})
                    if rr:
                        a.append(writecsv(work,'coverage__8__municipal-area.csv',rr,src,'derived_union_public_coverage_footprint_area_not_population',{'rows':len(rr),'municipalities':len(set(x['municipality_source_label'] for x in rr)),'periods':periods}));rec['municipal_area_rows']=len(rr)
            else:rec['state']='NO_POLYGONS_ACQUIRED'
        except Exception as e:rec['error']=failure(e)
        info['layers'].append(rec)
    info['state']='ACQUIRED_FOOTPRINTS' if any(r.get('geometry_features',0) for r in info['layers']) else 'NO_FOOTPRINTS_ACQUIRED'
    a.append(receipt(work,'anacom-native-coverage-footprints',info,COV));return a,info

def reportwork(work):
    a=[];info={'producer':'ANACOM','scope':'Readback verified primary publisher PDF bytes; inspect region data tables and chart labels, do not infer missing values or admit unverified OCR.','reports':[]}
    token=os.environ['MN_PRIVATE_SINK_TOKEN']
    for r in REPORTS:
        rec={'source_set_id':r['id'],'title':r['title'],'source_pdf_sha256':r['sha256'],'pages':[]}
        try:
            b=req('GET',f'{API}/repos/{REPO}/releases/assets/{r["asset_id"]}',token,headers={'Accept':'application/octet-stream'}).content
            if hashlib.sha256(b).hexdigest()!=r['sha256']:raise RuntimeError('readback_mismatch')
            with pdfplumber.open(io.BytesIO(b)) as pdf:
                assert len(pdf.pages)==r['pages']
                for pi,p in enumerate(pdf.pages,1):
                    txt=p.extract_text(layout=True) or ''
                    if not re.search(r'NUTS|concelho|munic[ií]pio|freguesia|baixa densidade|regi[õo][eã]s|Norte',txt,re.I):continue
                    if r['id']=='F306' and pi not in [19,20,35,36,37]:continue
                    if r['id']=='F305' and pi not in [18,19]:continue
                    if r['id']=='F307' and pi!=21:continue
                    lines=[l.strip() for l in txt.splitlines() if re.search(r'NUTS|concelho|munic[ií]pio|freguesia|baixa densidade|regi[õo][eã]s|Norte|Centro|Lisboa|Algarve|Açores|Madeira|Figura|Tabela|Quadro',l,re.I)]
                    tables=p.extract_tables()
                    region_tables=[]
                    for t in tables:
                        joined=' '.join(str(c or '') for rr in t for c in rr)
                        if re.search(r'Norte|NUTS|concelho|freguesia|baixa densidade',joined,re.I):region_tables.append(t)
                    row={'pdf_page':pi,'regional_lines':lines[:20],'candidate_tables':region_tables}
                    if r['id']=='F306' and pi in [19,20,35,36,37] or r['id'] in ['F300','F301'] and re.search(r'Norte|NUTS|concelho|freguesia|baixa densidade',txt,re.I):
                        im=p.to_image(resolution=180).original
                        with tempfile.NamedTemporaryFile(suffix='.png') as tf:
                            im.save(tf.name);ocr=subprocess.run(['tesseract',tf.name,'stdout','--psm','6'],capture_output=True,text=True,timeout=60).stdout
                        row['ocr_candidate_lines']=[x.strip() for x in ocr.splitlines() if re.search(r'\d|Norte|Centro|Lisboa|Algarve|Açores|Madeira|Figura|Tabela',x,re.I)][:60]
                    rec['pages'].append(row)
                rec['state']='PRIMARY_PDF_READBACK_REGIONAL_EVIDENCE_EXTRACTED'
        except Exception as e:rec['error']=failure(e)
        info['reports'].append(rec)
    info['state']='PRIMARY_REPORT_EVIDENCE_INSPECTED';a.append(receipt(work,'anacom-original-report-regional-evidence',info,REPORTS[0]['url']));return a,info
if __name__=='__main__':
    mode=sys.argv[1];fun={'footprints':geography,'reports':reportwork}[mode];batch='anacom-territorial-next-'+mode;result={}
    def f(work):
        a,i=fun(work)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-'+batch+'-'+sig[:20]
        return a,i
    preserve(batch,f);stage(result['tag'])

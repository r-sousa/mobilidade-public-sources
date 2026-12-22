"""Public-source prioritized acquisition. Data never written to public repository."""
import csv, gzip, hashlib, io, json, os, re, sys, shutil, zipfile, sqlite3
from pathlib import Path
from urllib.parse import urlparse,urljoin
import requests
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,get_json,failure,write_asset,receipt
from mn_public_acquisition.digital_preintake_batch import copy_private_manifests
DGT='https://dados.gov.pt/api/1/datasets/697bfb97e3afb878082c01a1/'
ICNF='https://geocatalogo.icnf.pt/catalogo_tema5.html'
HAZ='https://www.dgterritorio.gov.pt/download/CARTA_PERIGOSIDADE_INCENDIO_RURAL/PERIGOSIDADE_INCENDIO_RURAL.zip'
IDR='https://hdl.handle.net/1822/97177'
CHUNK=96_000_000; MAX=3_800_000_000
def stream(url,p,hosts,lim=MAX):
    n=0;h=hashlib.sha256()
    with requests.get(url,stream=True,timeout=(20,120),headers={'User-Agent':'Mobilidade Norte public dataset acquisition'}) as r:
        r.raise_for_status()
        if urlparse(r.url).scheme!='https' or not any(urlparse(r.url).hostname==x or urlparse(r.url).hostname.endswith('.'+x) for x in hosts):raise RuntimeError('unexpected_redirect')
        z=int(r.headers.get('Content-Length') or 0)
        if z>lim:raise RuntimeError('bounded_size_limit')
        with p.open('wb') as f:
            for c in r.iter_content(2**20):
                n+=len(c)
                if n>lim:raise RuntimeError('bounded_size_limit')
                f.write(c); h.update(c)
        if z and n!=z:raise RuntimeError('length_mismatch')
    return n,h.hexdigest()
def rasterprofile(p):
    import rasterio
    with rasterio.open(p) as ds:
        if not ds.crs or ds.count!=1 or not ds.width or not ds.height:raise RuntimeError('not_native_categorical_raster')
        from rasterio.enums import Resampling
        a=ds.read(1,out_shape=(min(ds.height,512),min(ds.width,512)),resampling=Resampling.nearest,masked=True)
        vals=sorted(set(a.compressed().tolist()))
        if not vals or len(vals)>100:raise RuntimeError('not_classified_raster')
        return {'format':ds.driver,'crs':str(ds.crs),'width':ds.width,'height':ds.height,'resolution':list(ds.res),'bounds':list(ds.bounds),'dtype':ds.dtypes[0],'nodata':ds.nodata,'sample_class_codes':vals,'sample_only':True}
def validate_archive(p,w,key):
    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            files=[x for x in z.infolist() if not x.is_dir()]
            if sum(x.file_size for x in files)>15_000_000_000:raise RuntimeError('unbounded_archive')
            if z.testzip() is not None:raise RuntimeError('crc_failure')
            tif=[x for x in files if x.filename.lower().endswith(('.tif','.tiff'))]; layers=[]
            for i,x in enumerate(tif):
                q=w/f'check-{i}.tif'
                with z.open(x) as i0,q.open('wb') as o:shutil.copyfileobj(i0,o)
                layers.append({'member':x.filename,**rasterprofile(q)});q.unlink()
            if key=='hazard-srup' and not layers:
                import shapefile
                for x in files:
                    if not x.filename.lower().endswith('.shp'):continue
                    stem=x.filename[:-4];parts={}
                    for ext in ('.shp','.shx','.dbf','.prj'):
                        a=next((v for v in files if v.filename.lower()==(stem+ext).lower()),None)
                        if a is None:raise RuntimeError('shapefile_component_missing')
                        q=w/('check'+ext)
                        with z.open(a) as src,q.open('wb') as out:shutil.copyfileobj(src,out)
                        parts[ext]=q
                    with shapefile.Reader(str(parts['.shp'])) as rr:
                        layers.append({'member':x.filename,'features':len(rr),'bounds':list(rr.bbox),'fields':[a[0] for a in rr.fields[1:]],'crs_wkt':parts['.prj'].read_text()[:1000]})
                    for q in parts.values():q.unlink()
            if not layers:raise RuntimeError('no_analytical_layer')
            return {'crc_pass':True,'layers':layers,'members':[x.filename for x in files]}
    return {'layers':[rasterprofile(p)]}
def archive(w,key,url,hosts,extra):
    p=w/(key+'.download');n,h=stream(url,p,hosts);prof=validate_archive(p,w,key)
    if key=='cosc2025' and not all(x.get('resolution')==[10.0,10.0] for x in prof['layers']):raise RuntimeError('cosc_resolution_mismatch')
    ext='zip' if zipfile.is_zipfile(p) else 'tif';assets=[];parts=[];recon=hashlib.sha256()
    with p.open('rb') as f:
        while c:=f.read(CHUNK):
            name=f'{key}__original.{ext}.part{len(parts):04d}';recon.update(c)
            ss=write_asset(w,name,c,url,ext.upper()+'.segment','source_native_archive_segment',{'order':len(parts),'archive_sha256':h,'archive_bytes':n})
            parts.append({'name':name,'sha256':ss['sha256'],'bytes':ss['bytes'],'order':len(parts)});assets.append(ss)
    if recon.hexdigest()!=h or sum(x['bytes'] for x in parts)!=n:raise RuntimeError('reconstruction_mismatch')
    p.unlink();info={'state':'ACQUIRED_VALIDATED','source_url':url,'archive_bytes':n,'archive_sha256':h,'segments':parts,'profile':prof,**extra}
    return assets,info
def cosc(w):
    info={'producer':'DGT','product_key':'dgt.pt::cosc','edition':'2025 revised','metadata_url':DGT,'scope':'Portugal Continental; annual raster, not COS vector. DGT metadata revised 04 Dec 2026; corrected NW building representation.','attempts':[]}
    try:
        m,_=get_json(DGT,max_bytes=5_000_000)
        if '2025' not in m['title'] or 'Conjuntural' not in m['title']:raise RuntimeError('wrong_product')
        info['license']=m.get('license');info['resources']=[{k:a.get(k) for k in ('id','title','format','url','filesize','last_modified')} for a in m['resources']]
        urls=[]
        for a in m['resources']:
            u=a.get('url') or ''
            if re.search(r'\.(zip|tiff?)(\?|$)',u,re.I) and urlparse(u).hostname and urlparse(u).hostname.endswith('dgterritorio.gov.pt'):urls.append(u)
        for u in urls:
            try:
                aa,info=archive(w,'cosc2025',u,['dgterritorio.gov.pt'],info)
                return aa+[receipt(w,'cosc2025',info,DGT)],info
            except Exception as e:info['attempts'].append({'url':u,'error':failure(e)})
        if not urls:raise RuntimeError('native_download_not_advertised')
    except Exception as e:info['attempts'].append({'error':failure(e)})
    info['state']='HOLD';return [receipt(w,'cosc2025',info,DGT)],info
def hazard(w):
    from bs4 import BeautifulSoup
    results=[];assets=[]
    # Only publisher-advertised links from relevant structural hazard panel, otherwise DGT official archive.
    sources=[]
    try:
        b,u,_=public_get(ICNF,max_bytes=4_000_000);s=BeautifulSoup(b,'html.parser')
        for a in s.find_all('a',href=True):
            link=urljoin(u,a['href'])
            if re.search(r'perigosidade_estrutural.*\.(zip|tiff?)(\?|$)',link,re.I) and urlparse(link).hostname=='geocatalogo.icnf.pt':sources.append(('hazard-raster',link))
    except Exception as e:results.append({'discovery_error':failure(e)})
    sources.append(('hazard-srup',HAZ))
    for k,u in list(dict.fromkeys(sources))[:3]:
        try:
            aa,meta=archive(w,k,u,['icnf.pt','dgterritorio.gov.pt'],{'producer':'ICNF / DGT','product_key':'icnf.pt::perigosidade-estrutural-2020-2030' if k=='hazard-raster' else 'dgt.pt::srup-cpir','edition':'2020–2030','scope':'Analytical source archive; SRUP statutory vector distinct from ICNF native raster; attribution and use conditions retained.'})
            assets+=aa;results.append(meta)
        except Exception as e:results.append({'state':'HOLD','source_url':u,'error':failure(e)})
    info={'state':'ACQUIRED_VALIDATED' if assets else 'HOLD','results':results}
    return assets+[receipt(w,'hazard',info,ICNF)],info
def pdf_tables(w,key,url,b,expected):
    import pdfplumber
    tabs=[];pages=[];sha=hashlib.sha256(b).hexdigest()
    with pdfplumber.open(io.BytesIO(b)) as pdf:
        txt=' '.join((p.extract_text() or '') for p in pdf.pages[:4])
        if not all(re.search(x,txt,re.I) for x in expected):raise RuntimeError('report_identity_mismatch')
        for i,p in enumerate(pdf.pages):
            for j,t in enumerate(p.extract_tables()):
                rows=[r for r in t if sum(bool(c and re.search(r'\d',c)) for c in r)>=2]
                if len(rows)>=3:tabs.append({'page':i+1,'table_no':j+1,'cells':t,'numeric_rows':len(rows)})
        c=len(pdf.pages)
    if not tabs:raise RuntimeError('no_factual_tables')
    profile={'report_sha256':sha,'pages':c,'table_candidates':len(tabs),'numeric_rows':sum(t['numeric_rows'] for t in tabs),'scope':'Original published table cell structure and page; semantic interpretation requires header/unit review.'}
    return [write_asset(w,key+'__tables.json',json.dumps(tabs,ensure_ascii=False).encode(),url,'JSON','source_factual_table_extraction',profile)],profile
def reports(w):
    root='https://www.icnf.pt/api/file/doc/'
    ids={'2025-01':'4aace2f9e74b15de','2025-02':'ddae506002987e09','2025-03':'946e6a3994af88c9','2025-04':'03cdece79debba1e','2025-05':'966ead6820230a66','2025-06':'310bec0066d41b81','2025-07':'2ddb8ceae473db04','2025-08':'2d5418de7e363d54'}
    assets=[];rs=[]
    for k,code in ids.items():
        u=root+code
        try:
            b,uu,_=public_get(u,max_bytes=30_000_000)
            if not b.startswith(b'%PDF'):raise RuntimeError('not_pdf')
            aa,p=pdf_tables(w,'icnf-'+k,uu,b,[r'INCÊNDIOS RURAIS',r'2025',r'ÁREA ARDIDA'])
            assets+=aa;rs.append({'edition':k,'state':'ACQUIRED_VALIDATED','source_url':uu,'profile':p})
        except Exception as e:rs.append({'edition':k,'state':'HOLD','error':failure(e)})
    info={'state':'ACQUIRED_VALIDATED' if assets else 'HOLD','product_key':'icnf.pt::relatorios-incendios-rurais','producer':'ICNF','results':rs,'scope':'2025 provisional reports, cumulative periods not additive. Extracted tables only, not historical complete series.'}
    return assets+[receipt(w,'icnf-reports',info,'https://www.icnf.pt/florestas/gfr/gfrgestaoinformacao/grfrelatorios/areasardidaseocorrencias')],info
def idr(w):
    from bs4 import BeautifulSoup
    info={'producer':'GÁVEA / Universidade do Minho','product_key':'gavea::idr','edition':'2024','attempts':[]}
    urls=[]
    try:
        b,u,_=public_get(IDR,max_bytes=10_000_000)
        if b.startswith(b'%PDF'):urls.append((u,b))
        else:
            soup=BeautifulSoup(b,'html.parser')
            for a in soup.select('meta[name="citation_pdf_url"]'):
                link=a.get('content')
                if link:urls.append((urljoin(u,link),None))
            for a in soup.find_all('a',href=True):
                link=urljoin(u,a['href'])
                if re.search(r'/bitstreams/[^/]+/download|\.pdf($|\?)',link,re.I) and urlparse(link).hostname and urlparse(link).hostname.endswith('uminho.pt'):urls.append((link,None))
            # DSpace public handle resolver; only publicly exposed ORIGINAL bundles.
            for host in ['https://repositorium.sdum.uminho.pt','https://repositorium.uminho.pt']:
                try:
                    api=host+'/server/api';item,_=get_json(api+'/core/items/search/findByHandle',{'handle':'1822/97177'},max_bytes=3_000_000)
                    if 'regional' not in str(item.get('name','')).lower():continue
                    bundles,_=get_json(api+'/core/items/'+item['uuid']+'/bundles',max_bytes=3_000_000)
                    for bu in bundles.get('_embedded',{}).get('bundles',[]):
                        if bu.get('name')!='ORIGINAL':continue
                        bits,_=get_json(api+'/core/bundles/'+bu['uuid']+'/bitstreams',max_bytes=3_000_000)
                        for bit in bits.get('_embedded',{}).get('bitstreams',[]):
                            if str(bit.get('name','')).lower().endswith('.pdf'):urls.append((api+'/core/bitstreams/'+bit['uuid']+'/content',None))
                except Exception as e:info['attempts'].append({'route':host,'error':failure(e)})
        for link,data in urls[:8]:
            try:
                if not data:data,_,_=public_get(link,max_bytes=60_000_000)
                aa,p=pdf_tables(w,'idr2024',link,data,[r'Índice Digital Regional',r'2024'])
                info.update({'state':'ACQUIRED_VALIDATED','source_url':link,'profile':p});return aa+[receipt(w,'idr',info,IDR)],info
            except Exception as e:info['attempts'].append({'route':link,'error':failure(e)})
    except Exception as e:info['attempts'].append({'route':IDR,'error':failure(e)})
    info['state']='HOLD';return [receipt(w,'idr',info,IDR)],info
def ookla(w):
    # Official public Open Data parquet, bounded Portuguese mainland+islands envelope; no individual tests or sample extrapolation.
    import pyarrow.dataset as ds, pyarrow.fs as fs, pyarrow.parquet as pq, pyarrow.compute as pc
    info={'producer':'Ookla','product_key':'ookla::global-performance-map-tiles','license':'CC BY-NC-SA 4.0; private noncommercial regional policy evaluation only; public redistrib not authorised','scope':'Producer aggregated tiles with centroids in bounding boxes for mainland Portugal and islands, not administrative clipping; may include neighbouring territory. No individual tests.','results':[]}
    assets=[];s3=fs.S3FileSystem(anonymous=True,region='us-west-2')
    for typ in ['fixed','mobile']:
      for year,q,dt in [(2025,4,'2025-10-01'),(2026,1,'2026-01-01'),(2026,2,'2026-04-01'),(2026,3,'2026-07-01')]:
        path=f'ookla-open-data/parquet/performance/type={typ}/year={year}/quarter={q}/{dt}_performance_{typ}_tiles.parquet'
        url='https://ookla-open-data.s3-us-west-2.amazonaws.com/'+path.split('/',1)[1]
        try:
            d=ds.dataset(path,filesystem=s3,format='parquet')
            fields=['quadkey','tile','avg_d_kbps','avg_u_kbps','avg_lat_ms','tests','devices','tile_x','tile_y']
            if not set(fields)<=set(d.schema.names):raise RuntimeError('unexpected_schema')
            x=ds.field('tile_x');y=ds.field('tile_y'); filt=((x>=-9.6)&(x<=-6.1)&(y>=36.9)&(y<=42.2))|((x>=-32)&(x<=-24)&(y>=36.8)&(y<=40.1))|((x>=-17.5)&(x<=-15.5)&(y>=32.2)&(y<=33.3))
            t=d.to_table(filter=filt,columns=fields);n=t.num_rows
            if not 100<=n<=600000 or len(set(t['quadkey'].to_pylist()))!=n:raise RuntimeError('row_count_or_key')
            if pc.min(t['tests']).as_py()<1 or pc.min(t['devices']).as_py()<1:raise RuntimeError('invalid_sample_count')
            name=f'ookla-{typ}-{year}q{q}__pt-envelope.parquet';p=w/name;pq.write_table(t,p,compression='zstd')
            prof={'rows':n,'unique_quadkeys':n,'year':year,'quarter':q,'technology':typ,'tests_sum':pc.sum(t['tests']).as_py(),'columns':fields}
            assets.append({'asset_name':name,'name':name,'path':name,'_path':str(p),'sha256':hashlib.file_digest(p.open('rb'),'sha256').hexdigest(),'bytes':p.stat().st_size,'source_url':url,'format':'Parquet','role':'source_native_geographic_subset','profile':prof})
            info['results'].append({'state':'ACQUIRED_VALIDATED','profile':prof,'source_url':url})
        except Exception as e:info['results'].append({'state':'HOLD','source_url':url,'error':failure(e)})
    info['state']='ACQUIRED_VALIDATED' if assets else 'HOLD';return assets+[receipt(w,'ookla',info,'https://github.com/teamookla/ookla-open-data')],info
if __name__=='__main__':
    k=sys.argv[1]
    if k=='readback':copy_private_manifests()
    else:preserve('priority-'+k,{'cosc':cosc,'hazard':hazard,'icnf-reports':reports,'idr':idr,'ookla':ookla}[k])

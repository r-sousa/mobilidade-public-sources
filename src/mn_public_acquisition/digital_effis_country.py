"""Public complementary fire-product recoveries; separate from historical ICNF polygon series."""
import csv, io, json, os, re, sys, zipfile, hashlib
from pathlib import Path
from collections import Counter
from urllib.parse import urljoin,urlparse
from html.parser import HTMLParser
import openpyxl
from mn_public_acquisition.digital_resistance_recovery import public_get, failure, write_asset, receipt
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_preintake_batch import ine,copy_private_manifests
INE_CODES=['0013509','0013510','0013514','0013515','0013537']
EFFIS='https://forest-fire.emergency.copernicus.eu/applications/data-and-services'
FWI='https://mf2.ipma.pt/downloads/data/lsasaf/fwi/'
def ine_aggregate(work):
    assets=[];info={'producer':'INE / ICNF and identified regional sources','scope':'Official independently published aggregate annual counts and hectares, not polygon-derived counts or exact ICNF report archives; NUTS 2024 in producer titles','results':[]}
    for code in INE_CODES:
        w=work/code;w.mkdir()
        try:
            a,d=ine(code,w)
            assets+=a
            info['results'].append({'code':code,'state':'ACQUIRED_VALIDATED','metadata':d,'assets':[{k:v for k,v in x.items() if k!='_path'} for x in a]})
        except Exception as e:info['results'].append({'code':code,'state':'HOLD','error':failure(e)})
    info['state']='ACQUIRED_VALIDATED' if all(x['state']=='ACQUIRED_VALIDATED' for x in info['results']) else ('ACQUIRED_PARTIAL' if assets else 'HOLD')
    assets.append(receipt(work,'ine-icnf-aggregate',info,'https://www.ine.pt/'));return assets,info
def effis(work):
    import shapefile
    urls=[('country-totals-2024','https://forest-fire.emergency.copernicus.eu/effis/applications/data-and-services/report_2024.xlsx')]
    assets=[];info={'producer':'European Commission JRC / EFFIS','license':'CC BY 4.0 unless otherwise indicated; attribution and change indication, no public redistribution here','license_url':'https://forest-fire.emergency.copernicus.eu/about-effis/data-license','scope':'Retry annual country totals only; current RDA size limit remains, no claim of historical perimeters.','results':[]}
    for kind,url in urls:
      rec={'kind':kind,'url':url}
      try:
        b,u,ct=public_get(url,max_bytes=120_000_000)
        if kind=='rda-current':
          with zipfile.ZipFile(io.BytesIO(b)) as z:
            files=[f for f in z.infolist() if not f.is_dir() and not f.flag_bits&1];ext={Path(x.filename).suffix.lower() for x in files}
            if not {'.shp','.shx','.dbf','.prj'}<=ext or sum(f.file_size for f in files)>450_000_000:raise RuntimeError('invalid_or_oversized_shapefile_zip')
            shapes=[x for x in files if x.filename.lower().endswith('.shp')]
            if len(shapes)!=1:raise RuntimeError('expected_single_shapefile')
            root=shapes[0].filename[:-4]
            rdr=shapefile.Reader(shp=io.BytesIO(z.read(root+'.shp')),shx=io.BytesIO(z.read(root+'.shx')),dbf=io.BytesIO(z.read(root+'.dbf')),encodingErrors='replace')
            fields=[x[0] for x in rdr.fields[1:]]
            if any(re.search(r'nif|email|telephone|owner|propriet|address',p,re.I) for p in fields):raise RuntimeError('unexpected_sensitive_fields')
            if rdr.shapeType not in (5,15,25) or len(rdr)<1:raise RuntimeError('expected_polygon_records')
            ci=next((i for i,f in enumerate(fields) if f.lower() in ('country','countryiso','country_id','iso','iso2','cntr_code')),None)
            portugal=0
            if ci is not None:
                for r in rdr.iterRecords():portugal+=str(r[ci]).strip().lower() in ('pt','prt','portugal')
            profile={'rows':len(rdr),'shape_type':rdr.shapeType,'fields':fields,'bbox':list(rdr.bbox),'portugal_record_count_if_coded':portugal if ci is not None else None,'prj':z.read(root+'.prj').decode('utf-8','replace')[:1000]}
          name='effis-rda-current__source-native.zip';fmt='ZIP'
        else:
          w=openpyxl.load_workbook(io.BytesIO(b),read_only=True,data_only=True);sheets=[]
          for sh in w:
            n=0;pt=0;sample=[]
            for row in sh.iter_rows(values_only=True):
                if any(v is not None for v in row):n+=1
                pt+=any(str(v).strip().lower() in ('portugal','pt','prt') or re.match(r'^Portugal\s*[*¹²(]',str(v).strip(),re.I) for v in row if v is not None)
                if n<=35 and any(v is not None for v in row):sample.append([str(v)[:70] for v in row[:4] if v is not None])
            sheets.append({'sheet':sh.title,'nonempty_rows':n,'portugal_rows':pt,'first_nonempty_row_labels':sample})
          rec['workbook_profile']=sheets
          if not any(x['portugal_rows'] for x in sheets):raise RuntimeError('no_portugal_rows')
          profile={'sheets':sheets};name='effis-country-totals-2024__source-native.xlsx';fmt='XLSX'
        assets.append(write_asset(work,name,b,u,fmt,'source_native',profile));rec.update({'state':'ACQUIRED_VALIDATED','profile':profile})
      except Exception as e:rec.update({'state':'HOLD','error':failure(e)})
      info['results'].append(rec)
    info['state']='ACQUIRED_VALIDATED' if len(assets)==len(urls) else ('ACQUIRED_PARTIAL' if assets else 'HOLD')
    assets.append(receipt(work,'effis-complementary',info,EFFIS));return assets,info
class Links(HTMLParser):
    def __init__(self):super().__init__();self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
          u=dict(attrs).get('href')
          if u:self.links.append(u)
def listed(url):
    b,u,c=public_get(url,max_bytes=4_000_000);p=Links();p.feed(b.decode('utf-8','replace'))
    return sorted(set(urljoin(u,x) for x in p.links if urlparse(urljoin(u,x)).hostname=='mf2.ipma.pt' and urljoin(u,x).startswith(url) and urljoin(u,x)!=url and '?' not in x))
def ipma(work):
    import rasterio
    from rasterio.io import MemoryFile
    info={'producer':'IPMA / LSA SAF','scope':'Historical FWI 2025 sample from official directory, separate from RCM and ICNF structural danger. One time slice only; no full historical series claim. Internal-only non-commercial evaluation, attribution; verify underlying LSA SAF terms before publication.','source_url':FWI,'attempts':[]}
    assets=[]
    try:
        roots=listed(FWI);year=next((u for u in roots if u.rstrip('/').endswith('/2025')),None)
        if not year:raise RuntimeError('2025_directory_not_listed')
        cand=listed(year);folders=[x for x in cand if x.endswith('/')];files=[x for x in cand if re.search(r'\.(?:tiff?|nc|h5|hdf5?)$',x,re.I)]
        if not files and folders:
            # select August if explicitly listed, otherwise earliest dated directory; sample only
            sel=next((x for x in folders if x.rstrip('/').endswith('/08')),folders[0]);info['sample_directory']=sel
            cand=listed(sel);files=[x for x in cand if re.search(r'\.(?:tiff?|nc|h5|hdf5?)$',x,re.I)]
            if not files:
                d=[x for x in cand if x.endswith('/')]
                if d:files=[x for x in listed(d[0]) if re.search(r'\.(?:tiff?|nc|h5|hdf5?)$',x,re.I)]
        if not files:raise RuntimeError('no_supported_analytical_file_listed')
        url=files[0];b,u,ct=public_get(url,max_bytes=100_000_000)
        with MemoryFile(b) as mf:
          with mf.open() as ds:
            profile={'width':ds.width,'height':ds.height,'count':ds.count,'crs':str(ds.crs),'bounds':list(ds.bounds),'driver':ds.driver,'dtype':list(ds.dtypes),'nodata':ds.nodata}
            if not ds.width or not ds.height or not ds.crs:raise RuntimeError('no_georeferenced_raster')
        name='ipma-fwi-2025-sample__'+Path(urlparse(url).path).name
        assets.append(write_asset(work,name,b,u,profile['driver'],'source_native_sample',profile));info.update({'state':'ACQUIRED_VALIDATED_SAMPLE','profile':profile,'file_url':u})
    except Exception as e:info.update({'state':'HOLD_HISTORICAL_FWI','error':failure(e)})
    assets.append(receipt(work,'ipma-fwi-sample',info,FWI));return assets,info
if __name__=='__main__':
    try:
        batch=sys.argv[1]
        if batch=='readback':copy_private_manifests()
        elif batch in ('ine-icnf-aggregate','effis','ipma-fwi'):preserve(batch,{'ine-icnf-aggregate':ine_aggregate,'effis':effis,'ipma-fwi':ipma}[batch])
        else:raise RuntimeError('invalid_batch')
    except Exception as e:
        print('RESISTANCE_FAILED '+type(e).__name__,flush=True);raise SystemExit(1)

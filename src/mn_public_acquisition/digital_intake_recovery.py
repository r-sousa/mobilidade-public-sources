"""Bounded targeted recovery of official public datasets; private sink only.
Large archive streaming, exact segment reconstruction, and producer adapter retries.
"""
import hashlib,json,os,re,sqlite3,sys,zipfile,shutil,time
from pathlib import Path
from urllib.parse import urlparse
import requests
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_preintake_batch import ine, sha256, copy_private_manifests
from mn_public_acquisition.digital_resistance_recovery import receipt,failure
COS='https://geo2.dgterritorio.gov.pt/cos/S2/COS2025/COS2025v1-S2-gpkg.zip'
GRIDROOT='https://mapas.ine.pt/download/filesGPG/2021grid/'
# Direct filenames from public INE's documented naming convention, verified on content.
GRID=[GRIDROOT+'GRID1K21_CONT.zip',GRIDROOT+'GRID1K21_CONTINENTE.zip',GRIDROOT+'GRID1K21_PT.zip']
LIMIT=4_000_000_000; CHUNK=96_000_000

def stream(url,path,limit):
    n=0; digest=hashlib.sha256()
    with requests.get(url,stream=True,timeout=(20,180),headers={'User-Agent':'Mobilidade Norte public dataset acquisition'},allow_redirects=True) as r:
        r.raise_for_status()
        if urlparse(r.url).hostname not in ('geo2.dgterritorio.gov.pt','mapas.ine.pt'):raise RuntimeError('unexpected_redirect')
        length=r.headers.get('Content-Length')
        if length and int(length)>limit:raise RuntimeError('bounded_size_limit')
        with path.open('wb') as out:
            for b in r.iter_content(2**20):
                n+=len(b)
                if n>limit:raise RuntimeError('bounded_size_limit')
                if b:out.write(b);digest.update(b)
        if length and n!=int(length):raise RuntimeError('length_mismatch')
    return n,digest.hexdigest()

def archive(work,key):
    urls=[COS] if key=='cos2025' else GRID
    info={'producer':'DGT' if key=='cos2025' else 'INE','product':key,'attempts':[],'scope':'Original official archive; exact byte-preserving split, no alteration of producer geometries; internal preservation only.'}
    for url in urls:
        p=work/(key+'.zip')
        try:
            n,digest=stream(url,p,LIMIT if key=='cos2025' else 500_000_000)
            with zipfile.ZipFile(p) as z:
                entries=[x for x in z.infolist() if not x.is_dir()]
                if not entries or sum(x.file_size for x in entries)>8_000_000_000:raise RuntimeError('unbounded_archive')
                gp=[x for x in entries if x.filename.lower().endswith('.gpkg')]
                if not gp:raise RuntimeError('no_gpkg')
                if z.testzip() is not None:raise RuntimeError('crc_failure')
                layers=[]
                for i,x in enumerate(gp):
                    q=work/f'layer-{i}.gpkg'
                    with z.open(x) as src,q.open('wb') as dst:shutil.copyfileobj(src,dst)
                    db=sqlite3.connect(f'file:{q}?mode=ro',uri=True)
                    try:
                        for table,typ,srs in db.execute('select table_name,data_type,srs_id from gpkg_contents'):
                            if typ!='features':continue
                            name='"'+table.replace('"','""')+'"'
                            count=db.execute('select count(*) from '+name).fetchone()[0]
                            cols=[a[1] for a in db.execute('pragma table_info('+name+')')]
                            layers.append({'layer':table,'type':typ,'srs_id':srs,'records':count,'columns':cols})
                    finally:db.close();q.unlink()
            if not layers or any(x['records']<=0 for x in layers):raise RuntimeError('empty_layer')
            if key=='grid2021' and not any('GRD_ID2021' in [c.upper() for c in x['columns']] for x in layers):raise RuntimeError('grid_identity_not_confirmed')
            info.update({'state':'ACQUIRED_VALIDATED','source_url':url,'archive_bytes':n,'archive_sha256':digest,'crc_pass':True,'layers':layers,'segments':[]})
            assets=[]; reconstructed=hashlib.sha256()
            with p.open('rb') as f:
                index=0
                while chunk:=f.read(CHUNK):
                    name=f'{key}__original.zip.part{index:04d}'; out=work/name;out.write_bytes(chunk);reconstructed.update(chunk)
                    ss=hashlib.sha256(chunk).hexdigest();info['segments'].append({'name':name,'order':index,'size':len(chunk),'sha256':ss})
                    assets.append({'asset_name':name,'name':name,'path':name,'_path':str(out),'sha256':ss,'bytes':len(chunk),'source_url':url,'format':'ZIP.segment','role':'source_native_archive_segment','profile':{'order':index,'archive_sha256':digest,'archive_bytes':n}});index+=1
            if reconstructed.hexdigest()!=digest or sum(a['bytes'] for a in assets)!=n:raise RuntimeError('reconstruction_mismatch')
            p.unlink();info['reconstruction']='Concatenate parts in numeric order; verify archive_sha256 and CRC.'
            return assets+[receipt(work,key,info,url)],info
        except Exception as e:
            info['attempts'].append({'url':url,'error':failure(e)})
            if p.exists():p.unlink()
            if getattr(getattr(e,'response',None),'status_code',0) in (401,403,429):break
    info['state']='HOLD';return [receipt(work,key,info,urls[0])],info

def aggregates(work):
    results=[];assets=[]
    for code in ('0013509','0013510','0013514','0013515','0013537'):
        try:
            folder=work/code;folder.mkdir();rows,meta=ine(code,folder)
            # Scope each product's raw chunks; no assumption of comparability or complete coverage.
            if not rows or not any(a.get('profile',{}).get('period_counts') for a in rows):raise RuntimeError('no_aggregate_observations')
            assets+=rows;results.append({'code':code,'state':'ACQUIRED_VALIDATED','metadata':meta})
        except Exception as e:results.append({'code':code,'state':'HOLD','error':failure(e)})
    info={'state':'ACQUIRED_VALIDATED' if all(r['state']=='ACQUIRED_VALIDATED' for r in results) else 'ACQUIRED_PARTIAL' if assets else 'HOLD','results':results,'scope':'Official independently published aggregate indicator series; not derived polygon counts or substitutes for ICNF exact reports.'}
    return assets+[receipt(work,'ine-icnf-aggregate',info,'https://www.ine.pt/')],info

if __name__=='__main__':
    k=sys.argv[1]
    if k=='readback':copy_private_manifests()
    elif k=='ine-icnf-aggregate':preserve('intake-recovery-'+k,aggregates)
    elif k in ('cos2025','grid2021'):preserve('intake-recovery-'+k,lambda w:archive(w,k))
    else:raise SystemExit(2)

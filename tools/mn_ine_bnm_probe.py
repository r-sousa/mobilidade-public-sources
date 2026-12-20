#!/usr/bin/env python3
"""Bounded connectivity and metadata test; no bulk address download and no geocoding."""
import os,pathlib,subprocess,time,json,urllib.request,urllib.error,hashlib
R='r-sousa/EU-transp-weekly';BR='mobilidade-norte-recovery-20260919'
P=pathlib.Path('bnm-probe.json')
U='https://inspire.ine.pt/AD/atom/'
urls=[('INE_ATOM_INDEX',U+'downloadservice.xml'),('INE_NORTE_ATOM_CANDIDATE',U+'CDG_AD_BNM_pc_Norte_Atom.xml'),('INE_BRAGANCA_ARCHIVE_CANDIDATE',U+'gml/Addresses_0402_EPSG4258.zip'),('INE_PORTO_ARCHIVE_CANDIDATE',U+'gml/Addresses_1312_EPSG4258.zip'),('INE_BRAGA_ARCHIVE_CANDIDATE',U+'gml/Addresses_0303_EPSG4258.zip'),('SECONDARY_INE_CONVERSION_OPENADDRESSES', 'https://data.openaddresses.io/cache/uploads/jeffdefacto/2026-02-23-921i3/pt_addresses.csv.zip')]
out=[]
for k,u in urls:
    try:
        # Bounded range probe. A non-range server may send the whole body, but we close after 8192 bytes.
        req=urllib.request.Request(u,headers={'Range':'bytes=0-8191','User-Agent':'MobilidadeNorte research source availability probe','Accept':'*/*'})
        with urllib.request.urlopen(req,timeout=30) as f:
            b=f.read(8192); c=f.headers.get('Content-Type',''); resolved=f.geturl()
            row=dict(key=k,url=u,http=f.status,resolved_url=resolved,content_type=c,content_length=f.headers.get('Content-Length'),content_range=f.headers.get('Content-Range'),etag=f.headers.get('ETag'),last_modified=f.headers.get('Last-Modified'),sample_bytes=len(b),sample_sha256=hashlib.sha256(b).hexdigest(),zip_magic=b.startswith(b'PK'),xml_prefix=b.lstrip().startswith(b'<?xml'),maintenance=('manutencao' in resolved.lower() or b'temporariamente indispon' in b.lower()))
    except Exception as e:row=dict(key=k,url=u,error=str(e)[:250],http=getattr(e,'code',None))
    out.append(row);print(json.dumps(row),flush=True);time.sleep(2.5)
s=dict(state='SOURCE_AVAILABILITY_PROBE_COMPLETE',dataset='INE Base Nacional de Moradas',official_catalogue='https://dados.gov.pt/en/datasets/base-nacional-de-moradas',data_edition_confirmed=False,geocoding_performed=False,results=out,publication_authorized=False)
P.write_text(json.dumps(s,ensure_ascii=False,indent=2)+'\n')
subprocess.run(['gh','release','create','mn-ine-bnm-source-probe-'+os.environ['GITHUB_RUN_ID'],str(P),'--repo',R,'--target',BR,'--prerelease','--title','INE BNM source availability probe','--notes','Private bounded source connectivity probe; no full address data downloaded or matched.'],check=True)

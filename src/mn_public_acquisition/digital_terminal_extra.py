"""Public aggregate statistical downloads; private-only preservation."""
import io,json,re,sys,zipfile,sqlite3
from html.parser import HTMLParser
from urllib.parse import urljoin,urlparse
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,write_asset,receipt,failure
from mn_public_acquisition.digital_terminal import xlsx_qa
class Links(HTMLParser):
    def __init__(self):super().__init__();self.urls=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            a=dict(attrs)
            if a.get('href'):self.urls.append(a['href'])
def links(page):
    raw,url,_=public_get(page,max_bytes=12_000_000);p=Links();p.feed(raw.decode('utf-8',errors='replace'))
    return sorted(set(urljoin(url,a) for a in p.urls if urljoin(url,a).startswith('https://')))
def books(work,k):
    pages={'oecd':'https://www.oecd.org/en/topics/sub-issues/broadband-statistics.html','itu':'https://www.itu.int/en/ITU-D/Statistics/Pages/ICTprices/default.aspx'}
    page=pages[k];out=[];res=[]
    info={'producer':'OECD' if k=='oecd' else 'ITU','public_landing':page,'scope':'Producer national-level international comparison; never infer Norte or municipality; internal preservation only. Confirm redistribution, vintage and methodology before intake.'}
    try:
        urls=[u for u in links(page) if re.search(r'\.xlsx?(?:\?|$)',u,re.I) and (urlparse(u).hostname.endswith('oecd.org') if k=='oecd' else urlparse(u).hostname.endswith('itu.int'))]
        # All bounded spreadsheets on the dedicated producer page; each is distinct.
        for n,u in enumerate(urls[:36]):
            try:
                b,final,_=public_get(u,max_bytes=40_000_000)
                profile=xlsx_qa(b)
                out.append(write_asset(work,f'{k}-{n:02d}__producer-workbook.xlsx',b,final,'XLSX','source_native',profile))
                res.append({'url':u,'state':'ACQUIRED_VALIDATED','name':out[-1]['asset_name'],'sheets':len(profile['sheets'])})
            except Exception as e:res.append({'url':u,'state':'HOLD','error':failure(e)})
        info.update({'state':'ACQUIRED_VALIDATED' if out and len(out)==len(urls) else 'ACQUIRED_PARTIAL' if out else 'HOLD','links_found':len(urls),'results':res,'omitted':max(0,len(urls)-36)})
    except Exception as e:info.update({'state':'HOLD','error':failure(e)})
    return out+[receipt(work,k,info,page)],info
def geo(work,k):
    sources={'cos2025':'https://geo2.dgterritorio.gov.pt/cos/S2/COS2025/COS2025v1-S2-gpkg.zip','effis-current':'https://forest-fire.emergency.copernicus.eu/downloads/data.request.form/effis_layer.zip','grid2021':'https://mapas.ine.pt/download/index2021Grid.phtml'}
    page=sources[k];info={'scope':'Native official aggregate/cartographic data; no feature repair, no equivalence with previously preserved derived representations; private only','source':page,'producer':'DGT' if k=='cos2025' else 'INE' if k=='grid2021' else 'JRC/EFFIS'}
    rows=[];results=[]
    try:
        urls=[page] if k!='grid2021' else [u for u in links(page) if re.search(r'\.(zip|gpkg)(?:\?|$)',u,re.I) and re.search(r'grid|grelha',u,re.I) and urlparse(u).hostname.endswith('ine.pt')]
        for n,u in enumerate(urls[:6]):
            try:
                b,final,_=public_get(u,max_bytes=550_000_000 if k=='cos2025' else 400_000_000)
                with zipfile.ZipFile(io.BytesIO(b)) as z:
                    fs=[{'name':x.filename,'uncompressed_bytes':x.file_size} for x in z.infolist() if not x.is_dir()]
                    if not any(re.search(r'\.(gpkg|shp|geojson|csv|tif|gdbtable)$',x['name'],re.I) for x in fs):raise RuntimeError('no_data_files')
                    if sum(x['uncompressed_bytes'] for x in fs)>2_500_000_000:raise RuntimeError('uncompressed_size_gate')
                    if z.testzip() is not None:raise RuntimeError('zip_crc_fail')
                profile={'members':fs,'zip_crc_pass':True,'geometry_schema_not_certified':True}
                rows.append(write_asset(work,f'{k}-{n:02d}__native.zip',b,final,'ZIP','source_native',profile))
                results.append({'url':u,'state':'ACQUIRED_VALIDATED_ARCHIVE','name':rows[-1]['asset_name'],'bytes':len(b)})
            except Exception as e:results.append({'url':u,'state':'HOLD','error':failure(e)})
        info.update({'state':'ACQUIRED_PARTIAL' if rows else 'HOLD','candidate_urls':urls,'results':results,'remaining':'Geospatial schema and scope validation required for archive-only results; no full historical perimeter claim.'})
    except Exception as e:info.update({'state':'HOLD','error':failure(e)})
    return rows+[receipt(work,k,info,page)],info
if __name__=='__main__':
    k=sys.argv[1]
    try:
        if k in ('oecd','itu'):preserve('terminal-'+k,lambda w:books(w,k))
        elif k in ('cos2025','effis-current','grid2021'):preserve('terminal-'+k,lambda w:geo(w,k))
        else:raise RuntimeError('invalid')
    except Exception as e:print('TERMINAL_EXTRA_FAILED '+type(e).__name__,flush=True);raise SystemExit(1)

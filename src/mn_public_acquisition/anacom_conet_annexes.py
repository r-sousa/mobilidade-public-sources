"""Public documentary acquisition for exact CONET procedure and contract IDs.
No guessed document IDs, credential use, platform access circumvention or personal data extraction."""
import concurrent.futures,csv,hashlib,io,json,re,unicodedata,zipfile
from urllib.parse import urljoin,urlparse
from bs4 import BeautifulSoup
from pypdf import PdfReader
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,failure,write_asset
CCDR='https://www.ccdr-a.gov.pt/contratacao-publica/'
MADEIRA='https://www.madeira.gov.pt/drec/Pesquisar/ctl/ReadInformcao/mid/15745/InformacaoId/208744/UnidadeOrganicaId/27/LiveSearch/CPI'
URLS={
 'ccdr-original-tender-package':'https://www.ccdr-n.pt/storage/app/media/uploaded-files/pecasprocedimento702478-1.zip',
 'madeira-caderno-encargos':'https://www.madeira.gov.pt/Portals/30/Documentos/RH_ProcedimentosConcursais/1_Caderno_Encargos_CPI.AGRUP.2023.CONET_A.pdf',
 'madeira-programa-concurso':'https://www.madeira.gov.pt/Portals/30/Documentos/RH_ProcedimentosConcursais/2_Programa_CPI.AGRUP.2023.CONET_A.pdf',
 'ccdr-alentejo-procurement-page':CCDR,'madeira-procurement-page':MADEIRA,
 'base-procedure-6813894':'https://www.base.gov.pt/Base4/pt/detalhe/?type=procedimentos&id=6813894',
 **{f'base-contract-{n}':f'https://www.base.gov.pt/Base4/pt/detalhe/?type=contratos&id={n}' for n in ('15283861','15316112','15320589','15421435')}}
def fold(s):return ''.join(c for c in unicodedata.normalize('NFKD',s.lower()) if not unicodedata.combining(c))
def clean(s):return re.sub(r'\s+',' ',s).strip()
def get(item):
 k,u=item
 try:
  b,v,ct=public_get(u,max_bytes=180_000_000 if k=='ccdr-original-tender-package' else 50_000_000)
  return k,u,b,v,ct,None
 except Exception as e:return k,u,None,None,None,failure(e)
def run(w):
 a=[];info={'producer':'CCDR, Madeira, IMPIC/BASE','procedure':'CPI.AGRUP.2023.CONET; BASE procedure 6813894','attempts':[],'document_profiles':[],'package_inventory':[],'scope':'2023 tender and signed instrument routes; no implied final contract or execution from historical tender.'};seen=set();pending=[]
 def add(n,b,u,role,p,fmt):a.append(write_asset(w,n,b,u,fmt,role,p))
 def pdf(k,b,v):
  if not b.startswith(b'%PDF'):raise RuntimeError('not_pdf')
  rd=PdfReader(io.BytesIO(b)); pages=[]
  for i,p in enumerate(rd.pages):
   s=clean(p.extract_text() or '')
   if re.search(r'ANEXO\s+I\b|\b138\s*626\b|edifícios (?:a cobrir|com cobertura)|subsecção estatística|CPI.AGRUP.2023.CONET',s,re.I):
    hits=[]
    for pat in [r'.{0,70}138\s*626.{0,70}',r'.{0,80}subsecção estatística.{0,110}',r'.{0,70}edifícios com cobertura.{0,100}',r'.{0,60}ANEXO\s+I\b.{0,100}']:
     hits.extend(m.group(0) for m in re.finditer(pat,s,re.I))
    if hits:pages.append({'page':i+1,'matched_excerpts':hits[:8]})
  profile={'pages':len(rd.pages),'annex_reference_pages':pages,'geographic_data_file':False,'edition':'original tender' if 'madeira' in k or 'ccdr-original' in k else 'contract document; identity must be validated'}
  add(k+'.pdf',b,v,'official_public_procurement_pdf',profile,'PDF');info['document_profiles'].append({'asset':k+'.pdf','url':v,**profile})
 def zip_profile(k,b,v):
  z=zipfile.ZipFile(io.BytesIO(b));rows=[]
  for x in z.infolist():
   ext=x.filename.rsplit('.',1)[-1].lower();geo=ext in ('shp','gpkg','geojson','json','kml','kmz','gdb','csv','xlsx','xls','gml','dbf','prj','shx','tif','tiff','parquet')
   rows.append({'member':x.filename,'bytes':x.file_size,'compressed_bytes':x.compress_size,'extension':ext,'candidate_territorial_data':geo})
  info['package_inventory']+=rows
  # Preserve publisher's ZIP as received; do not extract unknown executables or unsafe member paths.
  assert rows and sum(r['bytes'] for r in rows)<3_000_000_000
  add(k+'.zip',b,v,'official_public_tender_package_native_archive',{'members':len(rows),'candidate_territorial_data_members':sum(r['candidate_territorial_data'] for r in rows)},'ZIP')
  for i,x in enumerate(z.infolist()):
   if x.file_size<50_000_000 and x.filename.lower().endswith('.pdf') and re.search(r'caderno|contrato|programa|anexo',fold(x.filename)):
    try:pdf(k+'-member-'+str(i),z.read(x),v)
    except Exception as e:info['attempts'].append({'member':x.filename,'error':failure(e)})
  z.close()
 def process(result,discover):
  k,u,b,v,ct,err=result;note={'key':k,'url':u,'error':err}
  if b is None:info['attempts'].append(note);return
  note.update({'final_url':v,'content_type':ct,'bytes':len(b),'sha256':hashlib.sha256(b).hexdigest()});info['attempts'].append(note)
  try:
   if b.startswith(b'%PDF'):pdf(k,b,v);return
   if zipfile.is_zipfile(io.BytesIO(b)):zip_profile(k,b,v);return
   soup=BeautifulSoup(b,'html.parser');links=[]
   for el in soup.select('a[href]'):
    h=urljoin(v,el['href']);label=clean(el.get_text(' ',strip=True));host=urlparse(h).hostname or ''
    if urlparse(h).scheme!='https' or not (host.endswith('.gov.pt') or host.endswith('.ccdr-n.pt') or host=='ccdr-n.pt' or host.endswith('.ccdr-a.gov.pt')):continue
    term=fold(h+' '+label)
    if not (re.search(r'\.(?:zip|pdf)(?:\?|$)|download|documento|anexo|caderno',term) and re.search(r'conet|702478|contrato|caderno.encargos|anexo|documento|download',term)):continue
    if k=='ccdr-alentejo-procurement-page' and '702478' not in term and 'conet' not in term:continue
    if k=='madeira-procurement-page' and 'conet' not in term:continue
    links.append({'url':h,'label':label})
    if discover and h not in seen and len(pending)<18:seen.add(h);pending.append((k+'-link-'+str(len(pending)),h))
   note['document_links']=links[:30];note['title']=clean(soup.title.get_text()) if soup.title else '';note['html_only']=True
   # Only preserve HTML evidence containing exact procedure or contract reference, not unrelated generic pages.
   s=clean(soup.get_text(' ',strip=True));specific='CPI.AGRUP.2023.CONET' in s or ('capacidade muito elevada' in s.lower() and any(n in s for n in ['15283861','15316112','15320589','15421435','6813894']))
   if specific:add(k+'.html',b,v,'official_public_document_index',{'document_links':links[:30]},'HTML')
  except Exception as e:note['parse_error']=failure(e)
 seen.update(URLS.values())
 with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
  for res in pool.map(get,URLS.items()):process(res,True)
  for res in pool.map(get,pending):process(res,False)
 geo=[r for r in info['package_inventory'] if r['candidate_territorial_data']]
 info['geographic_data_candidates']=geo
 info['state']='ACQUIRED_DOCUMENTARY_AND_GEOGRAPHIC_CANDIDATES' if geo else 'ACQUIRED_DOCUMENTARY_NO_GEOGRAPHIC_ANNEX' if info['document_profiles'] else 'HOLD_NO_DOCUMENT_BYTES'
 info['publication_authorized']=False
 add('conet-procurement-annex-receipt.json',(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode(),CCDR,'technical_receipt',{},'JSON')
 print('CONET_ANNEX_RECOVERY '+json.dumps(info,ensure_ascii=False),flush=True);return a,info
if __name__=='__main__':preserve('conet-procurement-annexes-20261223',run)

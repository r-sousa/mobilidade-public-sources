"""Recover independent published aggregates and consultation files, not private address-level data."""
import csv, io, re, json, hashlib, sys, unicodedata
from urllib.parse import urljoin,urlparse
from bs4 import BeautifulSoup
from pypdf import PdfReader
from mn_public_acquisition.digital_resistance_recovery import public_get, failure, write_asset
from mn_public_acquisition.digital_icnf_historical import preserve
REPORTS=['https://www.anacom.pt/render.jsp?contentId=1778161','https://www.anacom.pt/render.jsp?contentId=1809701']
FLIP='https://fliphtml5.com/rchw/zgar/O_Sector_das_Comunica%C3%A7%C3%B5es_2023/86/'
CONSULT='https://www.anacom.pt/render.jsp?categoryId=426663'
LABELS=['Norte','Centro','A. M. Lisboa','Alentejo','Algarve','R. A. Açores','R. A. Madeira','Total']
def clean(x):return re.sub(r'\s+',' ',x).strip()
def run(w):
 assets=[];info={'producer':'ANACOM','scope':'Published aggregate contextual check for 2023 target-area mapping; no building address data; no current coverage inference.','attempts':[]};best=None
 def add(name,b,u,role,profile={},fmt='JSON'):assets.append(write_asset(w,name,b,u,fmt,role,profile))
 def table(txt):
  p=clean(txt);a=re.search(r'Tabela\s*14\s*[–—-]\s*Informação estatística sobre as [“"«]?áreas alvo[”"»]? por NUTS\s*II,\s*2023',p,re.I)
  if not a:return None
  p=p[a.end():a.end()+1800];res=[]
  for l in LABELS:
   m=re.search(r'(?<!\w)'+re.escape(l)+r'\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)(?!\d)',p,re.I)
   if not m:return None
   c,cp,f,fp=map(int,m.groups());res.append([l,c,cp,f,fp])
  if res[0]!=['Norte',81,94,803,56] or res[-1]!=['Total',288,94,1967,64] or sum(r[1] for r in res[:-1])!=288 or sum(r[3] for r in res[:-1])!=1967:return None
  return res
 for u in REPORTS:
  try:
   b,final,ct=public_get(u,max_bytes=6_000_000);soup=BeautifulSoup(b,'html.parser');links=[]
   for a in soup.select('a[href]'):
    href=urljoin(final,a['href']);label=clean(a.get_text(' ',strip=True));host=urlparse(href).hostname
    if host in ('anacom.pt','www.anacom.pt') and (re.search(r'\.pdf(?:\?|$)',href,re.I) or 'PDF' in label) and re.search(r'sector|comunica',href+' '+label,re.I):links.append((href,label))
   info['attempts'].append({'page':final,'pdf_links':links[:8]})
   for i,(p,l) in enumerate(links[:3]):
    try:
     pdf,url,_=public_get(p,max_bytes=40_000_000)
     if not pdf.startswith(b'%PDF'):raise RuntimeError('not_pdf')
     reader=PdfReader(io.BytesIO(pdf));
     for ix,pg in enumerate(reader.pages):
      t=pg.extract_text() or '';rr=table(t)
      if rr:best=(rr,url,ix+1,hashlib.sha256(pdf).hexdigest());break
     if best:break
    except Exception as e:info['attempts'].append({'pdf':p,'error':failure(e)})
   if best:break
  except Exception as e:info['attempts'].append({'page':u,'error':failure(e)})
 if not best:
  try:
   b,u,c=public_get(FLIP,max_bytes=5_000_000);p=BeautifulSoup(b,'html.parser');rr=table(p.get_text(' ',strip=True))
   if not rr:raise RuntimeError('published_table_not_extractable')
   best=(rr,u,86,hashlib.sha256(b).hexdigest())
  except Exception as e:info['attempts'].append({'page':FLIP,'error':failure(e)})
 if best:
  rr,u,page,digest=best;f=io.StringIO();cw=csv.writer(f);cw.writerow(['region_source_label','period','municipalities_with_target_areas','municipalities_pct_published','parishes_with_target_areas','parishes_pct_published','source_page','source_checksum']);cw.writerows([[r[0],2023,*r[1:],page,digest] for r in rr]);add('anacom-2023-target-areas-table14.csv',f.getvalue().encode(),u,'source_factual_published_aggregate_table',{'rows':len(rr),'norte_municipalities':81,'norte_parishes':803,'national_municipalities':288,'national_parishes':1967,'region_vintage':'as printed in 2023 report; not NUTS 2024','source_page':page,'source_sha256':digest},'CSV');info.update({'state':'ACQUIRED_VALIDATED','rows':rr,'source':u,'page':page,'source_sha256':digest})
 else:info['state']='HOLD_NO_TABLE_BYTES'
 print('WHITE_TABLE '+json.dumps(info,ensure_ascii=False),flush=True);add('white-areas-table14-receipt.json',(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode(),CONSULT,'technical_receipt');return assets,info
if __name__=='__main__':preserve('anacom-white-areas-table14-20261223',run)

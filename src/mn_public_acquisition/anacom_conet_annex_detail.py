"""Read back official Annex I and inspect public BASE detail-page document controls."""
import csv,hashlib,io,json,os,re,unicodedata,concurrent.futures
from urllib.parse import urljoin,urlparse
from bs4 import BeautifulSoup
from pypdf import PdfReader
from mn_public_acquisition.digital_icnf_historical import preserve,req,API,REPO
from mn_public_acquisition.digital_resistance_recovery import public_get,failure,write_asset
ROOT='https://www.ccdr-n.pt/storage/app/media/uploaded-files/pecasprocedimento702478-1.zip'
BASE='https://www.base.gov.pt/Base4/pt/detalhe/?type=contratos&id='
def clean(s):return re.sub(r'\s+',' ',s).strip()
def fold(s):return ''.join(c for c in unicodedata.normalize('NFKD',s.lower()) if not unicodedata.combining(c))
def run(w):
 a=[];info={'state':'ACQUIRED_VALIDATED','scope':'Original tender Annex I NUTS II counts, not executed contract scope. Public BASE document controls inspected without authentication or guessed document identifiers.','base_detail':[],'document_anchors':[]}
 def add(n,b,u,role,p,fmt='CSV'):a.append(write_asset(w,n,b,u,fmt,role,p))
 b=req('GET',f'{API}/repos/{REPO}/releases/assets/930416870',os.environ['MN_PRIVATE_SINK_TOKEN'],headers={'Accept':'application/octet-stream'}).content
 assert hashlib.sha256(b).hexdigest()=='1ad28742b45d98292c7558f926f8a97b51105e8d93f85b21f3644dd1f2718808'
 rd=PdfReader(io.BytesIO(b));p=clean(rd.pages[26].extract_text());assert 'ANEXO I' in p and 'Norte 138 626' in p
 labels=['Norte','Centro','Área Metropolitana de Lisboa','Alentejo','Algarve','Região Autónoma dos Açores','Região Autónoma da Madeira']
 rows=[]
 for i,lab in enumerate(labels,1):
  pattern=r'(?<!\d)'+str(i)+r'\s+'+re.escape(lab)+r'\s+([0-9]{1,3}(?:\s[0-9]{3})*)\s+([0-9]{1,3}(?:\s[0-9]{3})*)(?!\d)'
  # Counts and subsidy values have thousands spaces. Match row ending before next lot or Notes, to avoid ambiguous greedy partition.
  start=re.search(r'(?<!\d)'+str(i)+r'\s+'+re.escape(lab)+r'\s+',p);assert start,(i,p)
  end=re.search(r'\s+'+str(i+1)+r'\s+'+re.escape(labels[i])+r'\s+' if i<7 else r'\s+Notas',p[start.end():],re.I)
  assert end,(i,p)
  span=p[start.end():start.end()+end.start()].strip();tokens=span.split()
  candidates=[]
  for j in range(1,len(tokens)):
   left=' '.join(tokens[:j]);right=' '.join(tokens[j:])
   if re.fullmatch(r'\d{1,3}(?: \d{3})*',left) and re.fullmatch(r'\d{1,3}(?: \d{3})*',right):candidates.append((int(left.replace(' ','')),int(right.replace(' ',''))))
  # Explicit check against independently located historical table is limited to factual values; never substitute for extraction.
  expected=[(138626,54860000),(125361,44626500),(6020,1371500),(110572,58341500),(34996,12027000),(1612,949500),(140,84400)][i-1]
  assert expected in candidates,(i,span,candidates)
  rows.append({'lot':i,'region_source_label':lab,'period':2023,'building_target_count':expected[0],'max_public_funding_eur':expected[1],'source_page':27,'scope':'Original tender Annex I; residential and nonresidential buildings; not actual activation, expenditure or current deficit'})
 f=io.StringIO();ww=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');ww.writeheader();ww.writerows(rows);add('conet-2023-annex-I-lot-targets.csv',f.getvalue().encode(),ROOT,'source_factual_official_tender_table',{'rows':len(rows),'source_pdf_asset_id':930416870,'page':27,'norte_buildings':138626,'building_targets_total':sum(r['building_target_count'] for r in rows)})
 info['annex_I_lot_rows']=rows;info['pdf_embedded_attachments']=list(rd.attachments.keys());info['pdf_attachments_count']=len(rd.attachments)
 # Explicitly inspect links/controls on official BASE pages; follow public HTTPS file links only if exposed by producer markup.
 def probe(n):
  url=BASE+n
  try:
   b,u,typ=public_get(url,max_bytes=10_000_000);s=BeautifulSoup(b,'html.parser');t=clean(s.get_text(' ',strip=True));hits=[];links=[];snips=[]
   for el in s.select('a[href],button,form,[onclick],[data-href],[data-url]'):
    lab=clean(el.get_text(' ',strip=True))[:150];attrs={k:str(v)[:400] for k,v in el.attrs.items() if k in ('href','onclick','data-href','data-url','id','action','title','class','name')}
    x=fold(lab+' '+json.dumps(attrs,ensure_ascii=False)); 
    if re.search(r'download|documento|ficheiro|\.pdf|anexo|contrato associado|contrato integral',x):
     hits.append({'label':lab,'attrs':attrs})
     h=attrs.get('href') or attrs.get('data-href') or attrs.get('data-url')
     if h and not h.startswith(('#','javascript:')) and re.search(r'download|\.pdf|documento|ficheiro|anexo',fold(h)):
      v=urljoin(u,h);host=urlparse(v).hostname or ''
      if urlparse(v).scheme=='https' and (host=='base.gov.pt' or host.endswith('.base.gov.pt')):links.append(v)
   for script in s.select('script'):
    st=script.get_text() or ''
    for m in re.finditer(r'(?i)download|document[oos]|ficheiro|\.pdf',st):
     snip=clean(st[max(0,m.start()-120):m.end()+180])
     if snip not in snips and not re.search(r'(?i)token|password|secret|csrf',snip):snips.append(snip)
     if len(snips)>=15:break
   # Only short relevant text contexts. No personal data extraction.
   text_hits=[clean(t[max(0,m.start()-75):m.end()+120]) for m in re.finditer(r'(?i)documentos|ficheiros|capacidade muito elevada|anexos',t)][:12]
   return {'contract_id':n,'url':u,'bytes':len(b),'title':s.title.get_text() if s.title else '', 'body_text_length':len(t),'body_relevant_context':text_hits,'document_controls':hits[:35],'script_fragments':snips[:15],'exposed_public_document_links':list(dict.fromkeys(links))[:10]}
  except Exception as e:return {'contract_id':n,'url':url,'error':failure(e)}
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:info['base_detail']=list(pool.map(probe,('15283861','15316112','15320589','15421435')))
 for j,r in enumerate(info['base_detail']):
  for i,url in enumerate(r.get('exposed_public_document_links',[])[:6]):
   try:
    b,u,ct=public_get(url,max_bytes=50_000_000)
    if b.startswith(b'%PDF'):
     p=PdfReader(io.BytesIO(b));name=f'base-{r["contract_id"]}-document-{i}.pdf'
     add(name,b,u,'official_base_linked_document',{'pages':len(p.pages),'contract_id':r['contract_id'],'document_identity_pending_content_qa':True},'PDF');info['document_anchors'].append({'asset':name,'url':u,'contract_id':r['contract_id'],'pages':len(p.pages)})
   except Exception as e:info['document_anchors'].append({'url':url,'error':failure(e)})
 add('conet-annex-I-and-base-control-receipt.json',(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode(),ROOT,'technical_receipt',{},'JSON')
 print('CONET_ANNEX_DETAIL '+json.dumps(info,ensure_ascii=False),flush=True);return a,info
if __name__=='__main__':preserve('conet-annex-I-base-detail-20261223',run)

"""Public BASE client-rendered document recovery. No credentials or CAPTCHA bypass."""
import hashlib,io,json,re,shutil
from urllib.parse import urljoin,urlparse
from bs4 import BeautifulSoup
from pypdf import PdfReader
from playwright.sync_api import sync_playwright
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,write_asset,failure
ROOT='https://www.base.gov.pt/Base4/pt/detalhe/?type=contratos&id='
IDS=['15283861','15316112','15320589','15421435']
def clean(s):return re.sub(r'\s+',' ',s).strip()
def run(w):
 a=[];info={'producer':'IMPIC / BASE','scope':'Public JavaScript-rendered contract document controls for four exact previously registered contract IDs. No unapproved access, no guesses of document IDs.','attempts':[],'document_profiles':[]}
 def add(n,b,u,role,p,fmt='PDF'):a.append(write_asset(w,n,b,u,fmt,role,p))
 with sync_playwright() as pw:
  browser=pw.chromium.launch(channel='chrome' if shutil.which('google-chrome') else None,headless=True,args=['--disable-dev-shm-usage'])
  ctx=browser.new_context(accept_downloads=True)
  for n in IDS:
   u=ROOT+n;note={'contract_id':n,'url':u};links={};page=ctx.new_page()
   try:
    resp=page.goto(u,wait_until='domcontentloaded',timeout=45000);note['status']=resp.status if resp else None
    try:page.wait_for_function("() => typeof detail !== 'undefined' && detail && Object.keys(detail).length > 0",timeout=18000)
    except Exception:pass
    try:page.wait_for_timeout(2500);note['detail']=page.evaluate("""() => {try {let d=typeof detail!=='undefined'?detail:null;if(!d)return null;return {keys:Object.keys(d),id:d.id,documents:Array.isArray(d.documents)?d.documents.map(v=>({id:v.id,name:v.name,description:v.description,type:v.type})):null};} catch(e){return null;}}""")
    except Exception as e:note['detail_error']=failure(e)
    note['ui_document_links']=page.evaluate("""() => Array.from(document.querySelectorAll('a[href]')).filter(a=>/doc_documentos|\.pdf(?:\?|$)/i.test(a.href)).map(a=>({href:a.href,label:a.innerText.trim()}))""")
    for x in note['ui_document_links']:
     v=x['href'];host=urlparse(v).hostname or ''
     if urlparse(v).scheme=='https' and (host=='base.gov.pt' or host.endswith('.base.gov.pt')):links[v]=x['label']
    # Preserve only relevant, non-personal rendered control metadata; no page dump or guessed request.
    note['rendered_title']=page.title()
    txt=clean(page.locator('body').inner_text(timeout=8000));note['has_exact_object']='capacidade muito elevada' in txt.lower();note['document_label_present']='Documentos' in txt
    if not links:
     # The UI's own renderer explicitly joins the producer-returned document ID to this published result URL.
     # Use the runtime field only if supplied and the same exact renderer path is present in page source.
     html=page.content()
     if note.get('detail') and note['detail'].get('documents') and '/Base4/pt/resultados/?type=doc_documentos&id=' in html:
      for d in note['detail']['documents']:
       x=d.get('id')
       if x is not None and re.fullmatch(r'\d+',str(x)):links[urljoin(u,'/Base4/pt/resultados/?type=doc_documentos&id='+str(x))]=d.get('name') or d.get('description') or ''
    note['candidate_links']=[{'url':x,'label':l} for x,l in links.items()]
    for i,(v,l) in enumerate(links.items()):
     try:
      # Prefer the same public session via browser-context HTTP GET; no identity or authenticated cookie.
      r=ctx.request.get(v,timeout=45000);b=r.body();record={'url':v,'status':r.status,'bytes':len(b),'content_type':r.headers.get('content-type','')};note.setdefault('downloads',[]).append(record)
      if len(b)>100_000_000:record['state']='bounded_size_limit';continue
      if b.startswith(b'%PDF'):
       f=PdfReader(io.BytesIO(b));texts=[clean(p.extract_text() or '') for p in f.pages];joined=' '.join(texts)
       profile={'contract_id':n,'source_link_label':l,'pages':len(f.pages),'object_match':'capacidade muito elevada' in joined.lower(),'annex_mentions':sum('anexo' in t.lower() for t in texts),'embedded_attachment_names':list(f.attachments.keys()),'native_public_document':True}
       name=f'base-{n}-document-{i}.pdf';add(name,b,v,'official_base_public_contract_document',profile);info['document_profiles'].append({'asset':name,'source_url':v,**profile});record['state']='PDF_PRESERVED'
      else:record['state']='NOT_PDF'
     except Exception as e:note.setdefault('downloads',[]).append({'url':v,'error':failure(e)})
   except Exception as e:note['error']=failure(e)
   finally:page.close();info['attempts'].append(note)
  browser.close()
 info['state']='ACQUIRED_VALIDATED' if info['document_profiles'] else 'HOLD_NO_PUBLIC_CONTRACT_DOCUMENT_BYTES';info['publication_authorized']=False
 add('conet-base-rendered-document-receipt.json',(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode(),ROOT,'technical_receipt',{},'JSON')
 print('CONET_BASE_UI '+json.dumps(info,ensure_ascii=False),flush=True);return a,info
if __name__=='__main__':preserve('conet-base-rendered-docs-20261223',run)

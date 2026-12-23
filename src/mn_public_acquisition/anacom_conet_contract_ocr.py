"""OCR the public, redacted BASE Norte contract; retain page-level provenance and exact original PDF."""
import collections,concurrent.futures,hashlib,io,json,os,re,subprocess,unicodedata
from pathlib import Path
import fitz
from mn_public_acquisition.digital_icnf_historical import preserve,req,API,REPO
from mn_public_acquisition.digital_resistance_recovery import write_asset
SOURCE='https://www.base.gov.pt/Base4/pt/resultados/?type=doc_documentos&id=2551411&ext=.pdf'
ASSET=930463326
SHA='f30e5cd48eaa153c0f03308901e2b8137888a880f72f2df1a7435065eabf153f'
def fold(s):return ''.join(c for c in unicodedata.normalize('NFKD',s.lower()) if not unicodedata.combining(c))
def run(w):
 a=[];b=req('GET',f'{API}/repos/{REPO}/releases/assets/{ASSET}',os.environ['MN_PRIVATE_SINK_TOKEN'],headers={'Accept':'application/octet-stream'}).content;assert hashlib.sha256(b).hexdigest()==SHA
 d=fitz.open(stream=b,filetype='pdf');assert len(d)==29
 langs=subprocess.check_output(['tesseract','--list-langs'],text=True);lang='por+eng' if 'por' in langs and 'eng' in langs else 'por' if 'por' in langs else 'eng'
 # Rasterization in page order; OCR only exact publicly posted redacted document, no source changes.
 imgs=[]
 for i,p in enumerate(d):
  f=w/f'p{i+1:02}.png';p.get_pixmap(matrix=fitz.Matrix(2.6,2.6),colorspace=fitz.csGRAY,alpha=False).save(str(f));imgs.append((i+1,f))
 def ocr(x):
  i,f=x
  env={**os.environ,'OMP_THREAD_LIMIT':'1'}
  out=subprocess.run(['tesseract',str(f),'stdout','-l',lang,'--psm','3'],capture_output=True,env=env,timeout=100,check=True)
  return i,out.stdout.decode('utf-8','replace')
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:pages=list(pool.map(ocr,imgs))
 full='\n\n'.join(f'--- PAGE {i} (OCR) ---\n'+t for i,t in pages);a.append(write_asset(w,'norte-contract-15283861-ocr.txt',full.encode(),SOURCE,'TXT','derived_ocr_of_official_redacted_contract',{'pages':29,'source_asset_id':ASSET,'source_sha256':SHA,'language':lang,'ocr_not_authoritative':True}))
 inventory=[];selected=[]
 for i,t in pages:
  lines=[re.sub(r'\s+',' ',x).strip() for x in t.splitlines() if x.strip()];matches=[]
  for j,line in enumerate(lines):
   z=fold(line)
   if re.search(r'\banexo(?:s)?\b|\bbgri\b|subse[cç]cao|\bsse\b|\b138[ .]?626\b|edificios a cobrir|\bconcelhos\b|\bfreguesias\b|\blote\s*1\b|dstelecom\s*(?:ii|11|il)\s*norte|\b2551411\b|\barea[s]? geografic[ao]s?\b|\bplano tecnico\b|\bcaderno de encargos\b',z):
    # bounded contextual excerpt; exclude contact identifiers and person names from logs where possible.
    items=lines[max(0,j-1):min(len(lines),j+3)];s=' '.join(items)
    if not re.search(r'@|\b(?:nif|nipc|iban|cartao de cidadao)\b',fold(s)):matches.append(s[:350])
  inventory.append({'page':i,'ocr_chars':len(t),'keywords':{k:len(re.findall(k,fold(t))) for k in ['anexo','bgri','subseccao','edificios','freguesia','concelho','lote','dstelecom']},'first_nonempty_line':lines[0][:80] if lines else ''})
  if matches:selected.append({'page':i,'excerpts':list(dict.fromkeys(matches))[:12]})
 info={'state':'ACQUIRED_VALIDATED_OCR_REVIEW_REQUIRED','contract_id':'15283861','source_asset_id':ASSET,'source_sha256':SHA,'source_url':SOURCE,'page_count':29,'ocr_language':lang,'pages_with_text':sum(bool(t.strip()) for _,t in pages),'page_inventory':inventory,'selected_excerpts':selected,'limitations':'Machine OCR is derivative; verify factual values and annex presence against original pages. No personal data extraction or inferred service activation.','publication_authorized':False}
 a.append(write_asset(w,'norte-contract-ocr-receipt.json',(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode(),SOURCE,'JSON','technical_receipt',{}))
 print('CONET_NORTE_OCR '+json.dumps(info,ensure_ascii=False),flush=True);return a,info
if __name__=='__main__':preserve('conet-norte-contract-ocr-20261223',run)

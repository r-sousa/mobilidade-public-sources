"""Acquire public quarterly NET.mede reports from ANACOM's publication site.
Does not access the live NET.mede portal, individual tests or personal data.
"""
import csv, hashlib, io, json, re, sys, unicodedata
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
import pdfplumber
from mn_public_acquisition.digital_resistance_recovery import public_get, pdf_get, write_asset, receipt, failure
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.anacom_public_wms import stage
CAT='https://anacom.pt/render.jsp?categoryId=337754'
OLD='https://www.anacom.pt/render.jsp?contentId=1823366'
def clean(s):return ' '.join(s.split())
class LinkParser(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.current=None;self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            a=dict(attrs)
            if a.get('href'):self.current=[a['href'],a.get('title',''),[]]
    def handle_data(self,data):
        if self.current:self.current[2].append(data)
    def handle_endtag(self,tag):
        if tag=='a' and self.current:
            href,title,bits=self.current
            self.links.append((href,clean(' '.join(bits)+' '+title)))
            self.current=None
def links(url):
    b,u,ct=public_get(url,max_bytes=6_000_000)
    if b.startswith(b'%PDF-'):return [(u,'PDF')]
    p=LinkParser();p.feed(b.decode('utf-8',errors='replace'))
    return [(urljoin(u,h),t) for h,t in p.links if urlsplit(urljoin(u,h)).scheme=='https' and urlsplit(urljoin(u,h)).hostname in ('anacom.pt','www.anacom.pt')]
def get_quarter(key):
    if key=='2025Q3':return OLD
    match=[u for u,t in links(CAT) if 'net.mede' in t.casefold() and re.search(r'2\s*[.º°o]*\s*trimestre\s+de\s+2026',t,re.I)]
    if not match:raise RuntimeError('exact_quarter_report_link_not_found')
    return list(dict.fromkeys(match))[0]
def acquire(work,key):
    info={'producer':'ANACOM','product':'NET.mede quarterly statistical reports','quarter':key,'state':'HOLD','catalogue':CAT,'scope':'Quarterly public report, opt-in measurement samples; no raw or individual tests. Municipality/region results only where explicitly printed. No population-representativeness inference.'}
    assets=[]
    try:
        p=get_quarter(key);info['report_page']=p
        ll=links(p)
        pdfs=list(dict.fromkeys(u for u,t in ll if (re.search(r'\.pdf(?:\?|$)|/streaming/',u,re.I) or 'pdf' in t.casefold()) and ('net' in (u+' '+t).casefold() or 'relatório' in t.casefold() or 'pdf' in t.casefold())))
        info['candidate_downloads']=pdfs[:4]
        for src in pdfs[:4]:
            b,u,errs=pdf_get([src])
            if not b:continue
            with pdfplumber.open(io.BytesIO(b)) as pdf:
                texts=[x.extract_text() or '' for x in pdf.pages];first=' '.join(texts[:3]).casefold();year,quarter=key.split('Q')
                if 'net.mede' not in first or year not in first:continue
                if not re.search(quarter+r'\s*[.º°o]*\s*trimestre|'+quarter+r'\s*[.º°o]*\s*trim',first,re.I):continue
                tables=[];regional=[]
                for i,page in enumerate(pdf.pages):
                    t=texts[i]
                    if re.search(r'concelhos?|NUTS\s*(?:II|III|2|3)|Norte|Cávado|Douro',t,re.I):
                        regional.append({'page':i+1,'markers':sorted(set(re.findall(r'concelhos?|NUTS\s*(?:II|III|2|3)|Norte|Cávado|Douro',t,re.I)))})
                    for j,table in enumerate(page.extract_tables()):
                        if table and sum(bool(re.search(r'\d',str(c))) for row in table for c in row if c is not None)>=3:
                            tables.append({'page':i+1,'table':j+1,'rows':table})
                info.update({'state':'ACQUIRED_VALIDATED_REPORT','source_url':u,'pages':len(pdf.pages),'table_candidates':len(tables),'regional_marker_pages':regional,'source_pdf_sha256':hashlib.sha256(b).hexdigest(),'edition_verified':True})
                assets.append(write_asset(work,'NETmede-'+key+'__producer-report.pdf',b,u,'PDF','source_native_public_report',{'pages':len(pdf.pages),'period':key}))
                if tables:assets.append(write_asset(work,'NETmede-'+key+'__table-candidates.json',(json.dumps(tables,ensure_ascii=False,indent=2)+'\n').encode(),u,'JSON','structural_table_candidate_extraction',{'tables':len(tables),'semantic_reconciliation_pending':True}))
                break
        if not assets:info['state']='HOLD_REPORT_BYTES_NOT_VERIFIED'
    except Exception as e:info['error']=failure(e)
    assets.append(receipt(work,'netmede-report-'+key,info,info.get('report_page',CAT)));return assets,info
if __name__=='__main__':
    group=sys.argv[1]
    result={}
    def f(work):
        a,i=acquire(work,group)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-netmede-report-'+group+'-'+sig[:20]
        return a,i
    preserve('netmede-report-'+group,f)
    stage(result['tag'])

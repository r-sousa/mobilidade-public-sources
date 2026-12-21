"""Public IDR 2024 technical report discovery; do not infer missing data archive."""
import csv, io, re, sys, json, hashlib
from pathlib import Path
from urllib.parse import urljoin,urlparse
from html.parser import HTMLParser
import pdfplumber
from mn_public_acquisition.digital_resistance_recovery import public_get, failure, write_asset, receipt
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_preintake_batch import copy_private_manifests
URL='https://repositorium.uminho.pt/entities/publication/bd57642d-4df7-4f55-a4ba-f78099f3f5b6'
PAGE='https://gaveadsi.wixsite.com/gavea/publicacoes/4e543d22-f1ab-46b5-ab40-98026e140ded'
class Links(HTMLParser):
    def __init__(self):super().__init__();self.links=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='a' and a.get('href'):self.links.append((a['href'],'anchor'))
        if tag=='meta' and a.get('name','').lower() in ('citation_pdf_url','dc.identifier.uri') and a.get('content'):self.links.append((a['content'],a['name']))
def run(work):
    a=[];info={'producer':'Gávea / Universidade do Minho','source_url':URL,'publication_page':PAGE,'scope':'Report only; authors publish 113-indicator IDR 2024 (nine NUTS II); no dataset equivalence. Public webpage button Dados displayed empty download list. Rights for public redistribution unresolved; internal QA only.','state':'HOLD'}
    try:
        b,u,ct=public_get(URL,max_bytes=20000000)
        if b.startswith(b'%PDF'):pdf=b;pu=u
        else:
            p=Links();p.feed(b.decode('utf-8','replace'))
            links=sorted(set(urljoin(u,x) for x,k in p.links if (k.lower()=='citation_pdf_url' or re.search(r'\.pdf(?:\?|$)|/bitstreams/[^/]+/download',x,re.I)) and urlparse(urljoin(u,x)).hostname in ('repositorium.uminho.pt','www.repositorium.uminho.pt')))
            info['published_pdf_links']=links[:10]
            if len(links)!=1:raise RuntimeError('no_unambiguous_published_pdf_link')
            pdf,pu,ct=public_get(links[0],max_bytes=40000000)
        if not pdf.startswith(b'%PDF'):raise RuntimeError('not_pdf')
        with pdfplumber.open(io.BytesIO(pdf)) as doc:
            pages=len(doc.pages);sample=' '.join((p.extract_text() or '') for p in doc.pages[:min(pages,5)])
            if not (re.search(r'ndice\s+Digital\s+Regional',sample,re.I) and re.search(r'2024',sample)):raise RuntimeError('report_identity_not_verified')
            tables=[]
            for i,page in enumerate(doc.pages):
                t=page.extract_text() or ''
                if ('Norte' in t and ('Lisboa' in t or 'Alentejo' in t)):tables.append(i+1)
        info.update({'state':'ACQUIRED_VALIDATED_REPORT','profile':{'pages':pages,'candidate_territorial_table_pages':tables},'pdf_url':pu})
        a.append(write_asset(work,'idr-2024__producer-report.pdf',pdf,pu,'PDF','source_document',info['profile']))
    except Exception as e:info['error']=failure(e)
    a.append(receipt(work,'idr-2024-recovery',info,PAGE));return a,info
if __name__=='__main__':
    if sys.argv[1]=='readback':copy_private_manifests()
    else:preserve('idr-2024',run)

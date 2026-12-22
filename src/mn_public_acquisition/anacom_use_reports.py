"""Acquire public ANACOM user-side reports, source PDFs and page-level factual tables.
Private verified release sink only; no new observation admission or redistribution.
"""
import csv, hashlib, io, json, re, sys
import pdfplumber
from mn_public_acquisition.digital_resistance_recovery import pdf_get, write_asset, receipt
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.anacom_public_wms import stage
ROOT='https://stat.anacom.pt/_api/cr8db_stat_staticreports('
SPEC={
 'skills':('REP-Q2R9','e9fd7225-2886-ef11-ac21-002248a2e6c8','Competências digitais','https://anacom.pt/streaming/Competencias_digitais_2025.pdf?contentId=1825535&field=ATTACHED_FILE'),
 'consumer':('REP-J7D8','318a9118-2886-ef11-ac21-002248a2e6c8','O consumidor de comunicações eletrónicas',None),
 'ott':('REP-L1J1','8b95834b-2886-ef11-ac21-002248a2e6c8','Serviços over-the-top',None),
}
REGIONS=['Norte','Centro','Oeste e Vale do Tejo','Grande Lisboa','Península de Setúbal','Alentejo','Algarve','R.A. Açores','R.A. Madeira']
MANUAL=[('internet_use',[87,86,89,95,96,87,None,89,88]),('digital_skills_basic_or_above',[53,59,60,69,69,52,61,53,49])]
def acquire(work,key):
    rid,uuid,title,alternative=SPEC[key]; report='https://stat.anacom.pt/pt-PT/Relat%C3%B3rios/Relat%C3%B3rio/?id='+rid
    url=ROOT+uuid+')/cr8db_filept/$value'
    info={'producer':'ANACOM','report_id':rid,'report_url':report,'expected_title':title,'source_url':url,'format':'PDF','scope':'Public reports published by ANACOM; underlying survey producer may be INE/European Commission/Eurostat; do not treat as operator measurements.','state':'HOLD'}
    assets=[]
    b,u,errs=pdf_get([url]+([alternative] if alternative else []));info['attempts']=errs
    if b is None:return [receipt(work,'anacom-use-'+key,info,report)],info
    with pdfplumber.open(io.BytesIO(b)) as pdf:
        texts=[p.extract_text() or '' for p in pdf.pages];n=len(texts)
        if not n:raise RuntimeError('empty_pdf')
        first=' '.join(texts[:3]).casefold();info['edition_2025_text_visible']='2025' in first
        title_ok=('competências digitais' in first if key=='skills' else ('consumidor' in first if key=='consumer' else ('over-the-top' in first or 'ott' in first)))
        if not title_ok:raise RuntimeError('report_title_not_verified')
        regions=[];tables=[];fig=None
        for i,p in enumerate(pdf.pages):
            t=texts[i]
            if re.search(r'NUTS\s*(?:II|2)|Norte|Grande Lisboa|Península de Setúbal',t,re.I):
                regions.append({'pdf_page':i+1,'regional_markers':sorted(set(re.findall(r'NUTS\s*(?:II|2)|Norte|Grande Lisboa|Península de Setúbal',t,re.I)))})
            if key=='skills' and re.search(r'Figura\s*15\s*[–—-]',t,re.I) and re.search(r'Utilização de Internet',t,re.I) and '2025' in t:
                fig={'pdf_page':i+1,'figure':'15','numeric_text_tokens':re.findall(r'(?<!\d)\d{1,3}\s*%(?!\d)',t),'chart_word_positions':[{'text':x['text'],'x0':round(x['x0'],2),'top':round(x['top'],2)} for x in p.extract_words() if re.fullmatch(r'\d{1,3}%?',x['text'])]}
            for j,table in enumerate(p.extract_tables()):
                if table and sum(bool(re.search(r'\d',str(c))) for row in table for c in row if c is not None)>=3:
                    tables.append({'page':i+1,'table':j+1,'rows':table})
        info.update({'state':'ACQUIRED_VALIDATED_REPORT','source_url':u,'pages':n,'table_candidates':len(tables),'regional_marker_pages':regions,'source_pdf_sha256':hashlib.sha256(b).hexdigest(),'title_verified':title_ok})
        assets.append(write_asset(work,rid+'__producer-report.pdf',b,u,'PDF','source_native_public_report',{'pages':n,'title_verified':title_ok,'edition_2025_text_visible':info['edition_2025_text_visible']}))
        if tables:assets.append(write_asset(work,rid+'__extracted-table-candidates.json',(json.dumps(tables,ensure_ascii=False,indent=2)+'\n').encode(),u,'JSON','structural_table_candidate_extraction',{'tables':len(tables),'semantic_reconciliation_pending':True}))
        if key=='skills' and fig and info['edition_2025_text_visible']:
            buf=io.StringIO();w=csv.writer(buf);w.writerow(['year','territorial_level','region_report_label','indicator','value_percent','status','age_group','source_figure','pdf_page'])
            # Values independently read from the published Figure 15 map labels; Algarve's
            # internet-use numeric label was not recovered; no inferred fill based on colour.
            for metric,vals in MANUAL:
                for region,val in zip(REGIONS,vals):w.writerow([2025,'NUTS2',region,metric,val if val is not None else '', 'observed_report_label' if val is not None else 'unobserved_numeric_label','16-74','15',fig['pdf_page']])
            info['figure15']={**fig,'rows':18,'numeric_observations':17,'unobserved_labels':1,'method':'Independent published chart label transcription; PDF caption and edition checked; source labels retain displayed integer precision, not automatically paired by OCR.'}
            assets.append(write_asset(work,rid+'__figure15-regional-use-and-skills.csv',buf.getvalue().encode(),u,'CSV','public_chart_factual_transcription',{'rows':18,'numeric_observations':17,'NUTS2_regions':9,'unobserved':1,'year':2025,'age':'16-74','source_figure':15,'pdf_page':fig['pdf_page']}))
    assets.append(receipt(work,'anacom-use-'+key,info,report));return assets,info
if __name__=='__main__':
    group=sys.argv[1]
    result={}
    def f(work):
        a,i=acquire(work,group)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-anacom-use-'+group+'-'+sig[:20]
        return a,i
    preserve('anacom-use-'+group,f)
    stage(result['tag'])

"""Official DGEEC public statistical summaries (not microdata)."""
import io,sys,json,re
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,write_asset,receipt,failure
from mn_public_acquisition.digital_terminal import xlsx_qa
BASE='https://www.dgeec.medu.pt/api/ficheiros/'
ITEMS={
 'cm':[(2025,'6a01dc61da4ccbf2f0e06ec2'),(2024,'6825acb76de2cd7b39ced598'),(2023,'6642075f1db6cfad1f773cab'),(2022,'657721506f750be4b1166e6f'),(2021,'657722356f750be4b1166e7e'),(2020,'657723056f750be4b1166e9c'),(2019,'6577239b6f750be4b1166ebf'),(2018,'6577240e6f750be4b1166ecd')],
 'ap':[(2025,'6a01de77da4ccbf2f0e06ec5'),(2024,'6825ac656de2cd7b39ced595'),(2023,'664206f51db6cfad1f773ca9'),(2022,'657720f76f750be4b1166e67'),(2021,'6577218a6f750be4b1166e74'),(2020,'657722c46f750be4b1166e93'),(2019,'657723596f750be4b1166eae'),(2018,'657723df6f750be4b1166ec5')],
 'historical':[(2017,'657724566f750be4b1166ed5'),(2016,'657724996f750be4b1166edc'),(2015,'657724bd6f750be4b1166ee0'),(2014,'657725006f750be4b1166eea'),(2013,'6577258e1c5ebb42fe23c879')]}
def check_xls(b):
    import xlrd
    w=xlrd.open_workbook(file_contents=b,on_demand=True);out=[]
    for sh in w.sheets():
        h=[]
        for i in range(min(3,sh.nrows)):h.append([str(x)[:120] for x in sh.row_values(i)[:40]])
        out.append({'sheet':sh.name,'rows':sh.nrows,'columns':sh.ncols,'top_rows_header_candidates':h})
    return {'type':'XLS','sheets':out,'header_and_semantic_key_not_certified':True}
def run(work,k):
    assets=[];results=[]
    for year,ident in ITEMS[k]:
        url=BASE+ident
        try:
            b,u,_=public_get(url,max_bytes=40_000_000)
            if b.startswith(b'PK'):pf=xlsx_qa(b);fmt='XLSX'
            elif b.startswith(b'\xd0\xcf\x11\xe0'):pf=check_xls(b);fmt='XLS'
            else:raise RuntimeError('not_excel')
            # The public site explicitly describes these as statistical summaries, never microdata.
            if not pf.get('sheets'):raise RuntimeError('no_sheets')
            if any(re.search(r'(^|\W)(nif|email|telefone|nome[_ ]?utente|citizen_id|person_id)(\W|$)',str(s.get('top_rows_header_candidates','')),re.I) for s in pf['sheets']):raise RuntimeError('sensitive_header')
            a=write_asset(work,f'iutic-{k}-{year}__native.{fmt.lower()}',b,u,fmt,'source_native',pf);assets.append(a);results.append({'year':year,'url':url,'state':'ACQUIRED_VALIDATED','name':a['asset_name'],'sheets':len(pf['sheets'])})
        except Exception as e:results.append({'year':year,'url':url,'state':'HOLD','error':failure(e)})
    info={'state':'ACQUIRED_VALIDATED' if len(assets)==len(ITEMS[k]) else 'ACQUIRED_PARTIAL' if assets else 'HOLD','producer':'DGEEC','collection':'IUTIC publicação de sumários estatísticos','scope':'Public statistical summaries, not respondent microdata; check geography/unit and year by workbook. Do not equate reported adoption to verified service operation.','results':results,'source_page':'https://www.dgeec.medu.pt/l/enlts','license':'Official public statistical summaries; source citation DGEEC; no redistribution clearance inferred.'}
    return assets+[receipt(work,'iutic-'+k,info,info['source_page'])],info
if __name__=='__main__':
    k=sys.argv[1]
    if k not in ITEMS:raise SystemExit(2)
    try:preserve('terminal-iutic-'+k,lambda w:run(w,k))
    except Exception as e:print('TERMINAL_IUTIC_FAILED '+type(e).__name__,flush=True);raise SystemExit(1)

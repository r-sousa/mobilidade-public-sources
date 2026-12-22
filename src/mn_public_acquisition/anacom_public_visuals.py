"""Public visual-export pilot. Only observed STAT.ANACOM public aggregate routes.
Use the normal unauthenticated table tabs and Excel export menus. No authentication,
hidden semantic model, guessed endpoints, raw test/person records or access-control bypass.
"""
import os,sys,io,json,re,hashlib,csv,time
from pathlib import Path
from openpyxl import load_workbook
from playwright.sync_api import sync_playwright
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import write_asset,receipt
from mn_public_acquisition.anacom_public_wms import stage
ROOT='https://stat.anacom.pt/pt-PT/'
GEO=ROOT+'Geoespacial/Explorador/?code='
INT=ROOT+'Explora%C3%A7%C3%A3o-de-dados/Indicadores-interativos/Explorador/?code='
SCOPE={
 'geospatial': [('IndG_013',GEO,'Número de acessos'),('IndG_014',GEO,'Taxa de penetração por 100 habitantes')],
 'interactive': [('IndI_P218',INT,'Taxa de penetração por 100 habitantes'),('IndI_P063',INT,'Número de acessos'),('IndI_P065',INT,'Taxa de penetração por 100 habitantes')]
}
def norm(t): return ' '.join(str(t).split())
def public_rows(page):
    table=page.locator('table').filter(has_text=re.compile(r'Concelhos|Período')).first
    table.wait_for(state='visible',timeout=40000)
    rows=table.locator('tr').evaluate_all("(rs) => rs.map(r=>Array.from(r.querySelectorAll('th,td')).map(c=>c.innerText))")
    rows=[[norm(v) for v in x] for x in rows if any(norm(v) for v in x)]
    if len(rows)<5: raise RuntimeError('insufficient_visible_rows')
    if not any(re.search(r'Concelhos|Período',v,re.I) for v in rows[0]): raise RuntimeError('unknown_table_headers')
    if any(re.search(r'e-?mail|NIF|morada|latitude|longitude|subscriber.?id|customer.?id',x,re.I) for x in rows[0]):raise RuntimeError('unexpected_sensitive_columns')
    if any(len(r)<2 for r in rows):raise RuntimeError('irregular_table')
    return rows
def acquire(work,group):
    info={'producer':'ANACOM','scope':'Public statistical visual displayed table/Excel only, original filter configuration retained; not network geometry or hidden model.','group':group,'results':[]}
    assets=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        for code,root,title in SCOPE[group]:
            url=root+code
            r={'indicator_code':code,'source_url':url,'title_expected':title}
            ctx=browser.new_context(accept_downloads=True,locale='pt-PT',viewport={'width':1500,'height':1000})
            page=ctx.new_page()
            try:
                response=page.goto(url,wait_until='domcontentloaded',timeout=45000)
                r['http_status']=response.status if response else None
                if response and response.status>=400:raise RuntimeError('http_'+str(response.status))
                if not page.url.startswith(ROOT):raise RuntimeError('unexpected_redirect')
                page.get_by_role('heading',name=title,exact=False).first.wait_for(timeout=45000)
                tab=page.get_by_role('tab',name='Tabela',exact=True)
                if tab.count():tab.first.click(timeout=10000)
                rows=public_rows(page)
                r['resolved_url']=page.url
                # Capture exact visible UI metadata, including period/segment settings; avoid page forms.
                r['metadata_text']=page.locator('main').inner_text(timeout=5000)[:1200] if page.locator('main').count() else page.locator('body').inner_text()[:1200]
                r['table_header']=rows[0];r['visible_rows']=len(rows)-1;r['distinct_first_column_labels']=len(set(x[0] for x in rows[1:]))
                r['numeric_bearing_rows']=sum(any(re.fullmatch(r'[-+−]?\d[\d .,]*(?: ?%)?',x) for x in row[1:]) for row in rows[1:])
                if r['numeric_bearing_rows']<3:raise RuntimeError('no_numeric_table')
                if code=='IndG_013':
                    anchors={'Porto':'138 324','Braga':'85 762','Vila Nova de Gaia':'137 528'}
                    r['observed_2025_anchors_match']=all(any(row[0]==k and row[1]==v for row in rows[1:]) for k,v in anchors.items())
                raw=(json.dumps({'source_url':url,'indicator_code':code,'table_rows':rows,'capture':r},ensure_ascii=False,indent=2)+'\n').encode()
                assets.append(write_asset(work,code+'__displayed-table.json',raw,url,'JSON','producer_public_visual_displayed_aggregate_table',{'indicator_code':code,'visible_rows':r['visible_rows'],'header':rows[0]}))
                r['state']='ACQUIRED_VALIDATED_DISPLAYED_TABLE'
                try:
                    save=page.get_by_role('button',name=re.compile(r'Guardar',re.I)).first
                    save.click(timeout=10000)
                    excel=page.get_by_role('button',name=re.compile(r'Excel',re.I)).first
                    excel.wait_for(state='visible',timeout=7000)
                    with page.expect_download(timeout=25000) as ev:excel.click(timeout=10000)
                    d=ev.value
                    p=work/(code+'__export-tmp.xlsx');d.save_as(p)
                    b=p.read_bytes()
                    if not b.startswith(b'PK\x03\x04') or len(b)>40_000_000:raise RuntimeError('not_bounded_xlsx')
                    book=load_workbook(io.BytesIO(b),read_only=True,data_only=True)
                    sheets=[]
                    for sh in book:
                        sheets.append({'title':sh.title,'rows':sh.max_row,'columns':sh.max_column})
                    book.close()
                    if not sheets or not any((s['rows'] or 0)>1 for s in sheets):raise RuntimeError('xlsx_empty')
                    r['export_sheets']=sheets;r['state']='ACQUIRED_VALIDATED_DISPLAYED_TABLE_AND_PRODUCER_EXCEL'
                    assets.append(write_asset(work,code+'__producer-visual-export.xlsx',b,url,'XLSX','producer_public_visual_excel_export',{'indicator_code':code,'sheets':sheets}))
                except Exception as e:r['export_state']='UNAVAILABLE_OR_FAILED_'+type(e).__name__
            except Exception as e:
                r['state']='HOLD';r['error']=type(e).__name__+': '+str(e)[:200]
            finally:
                ctx.close()
            info['results'].append(r)
            time.sleep(1)
        browser.close()
    info['displayed_tables_acquired']=sum(r['state'].startswith('ACQUIRED_VALIDATED') for r in info['results'])
    info['producer_excel_exports_acquired']=sum(r['state'].endswith('AND_PRODUCER_EXCEL') for r in info['results'])
    info['displayed_rows']=sum(r.get('visible_rows',0) for r in info['results'] if r['state'].startswith('ACQUIRED_VALIDATED'))
    info['state']='ACQUIRED_VALIDATED' if info['displayed_tables_acquired']==len(SCOPE[group]) else ('ACQUIRED_PARTIAL' if info['displayed_tables_acquired'] else 'HOLD_VISUAL_EXTRACTION')
    assets.append(receipt(work,'anacom-public-visuals-'+group,info,ROOT))
    return assets,info
if __name__=='__main__':
    group=sys.argv[1]
    result={}
    def f(work):
        a,i=acquire(work,group)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-anacom-visuals-'+group+'-'+sig[:20]
        return a,i
    preserve('anacom-visuals-'+group,f)
    stage(result['tag'])

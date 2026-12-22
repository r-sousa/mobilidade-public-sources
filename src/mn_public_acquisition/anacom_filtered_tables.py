"""ANACOM public visual-table acquisition: public UI only, scoped, private sink.
A Power BI table pilot validates the method, while municipal rate histories and
technology filters take acquisition priority. Never query the semantic model or
bypass disabled native export; retain original displayed labels and filter states.
"""
from __future__ import annotations
import csv, hashlib, io, json, re, sys, time
from collections import defaultdict
from playwright.sync_api import sync_playwright
from mn_public_acquisition.anacom_public_pbi import PBI, REPORT, pbi as tooltip_fallback
from mn_public_acquisition.anacom_public_visuals import GEO, public_rows
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import write_asset, receipt
from mn_public_acquisition.anacom_public_wms import stage

GEO_SCOPE={
 'IndG_002':('Taxa de cobertura','coverage_crosscheck'),
 'IndG_005':('Taxa de penetração por 100 habitantes','packaged_services_rate'),
 'IndG_011':('Taxa de penetração por 100 habitantes','fixed_telephone_rate'),
 'IndG_014':('Taxa de penetração por 100 habitantes','fixed_internet_rate'),
 'IndG_017':('Taxa de penetração por 100 habitantes','subscription_tv_rate'),
}
PERIOD=re.compile(r'^20\d{2}(?: T[1-4])?$')
NUM=re.compile(r'^[+−-]?\d[\d .,]*(?: ?%)?$')
def clean(s):return ' '.join(s.split())
def js_bytes(v):return (json.dumps(v,ensure_ascii=False,indent=2)+'\n').encode()
def csv_bytes(header,rows):
    b=io.StringIO();w=csv.writer(b,lineterminator='\n');w.writerow(header);w.writerows(rows);return b.getvalue().encode()
def err(e):return type(e).__name__+': '+str(e)[:180]
def safe_goto(page,url):
    r=page.goto(url,wait_until='domcontentloaded',timeout=60000)
    if r and r.status>=400:raise RuntimeError('http_'+str(r.status))
def pbi_rows(page):
    # The table is virtualized. Read current displayed cells, scroll through UI,
    # and keep stable source row keys rather than assuming viewport completeness.
    table=page.get_by_role('table').filter(has_text=re.compile(r'Período')).last
    table.wait_for(state='visible',timeout=30000)
    seen={};unchanged=0
    for _ in range(24):
        row_cells=[]
        for row in table.get_by_role('row').all():
            cells=row.get_by_role('cell').all()
            if len(cells)<2:cells=row.get_by_role('gridcell').all()
            if len(cells)>=2:row_cells.append([clean(x.inner_text(timeout=3000)) for x in cells])
        before=len(seen)
        for row in row_cells:
            if len(row)==2 and PERIOD.fullmatch(row[0]) and re.fullmatch(r'\d[\d ]*',row[1]):
                value=int(row[1].replace(' ',''))
                if row[0] in seen and seen[row[0]]!=value:raise RuntimeError('unstable_visual_row')
                seen[row[0]]=value
        if len(seen)==before:unchanged+=1
        else:unchanged=0
        if unchanged>=2:break
        down=page.get_by_role('button',name='Scroll down',exact=True)
        try:
            if down.count():down.first.click(timeout=1000)
            else:raise RuntimeError('no_scroll_button')
        except Exception:
            b=table.bounding_box()
            if not b:raise RuntimeError('no_table_box')
            page.mouse.move(b['x']+b['width']/2,b['y']+b['height']/2);page.mouse.wheel(0,600)
        page.wait_for_timeout(350)
    if len(seen)<2:raise RuntimeError('no_readable_visual_table_rows')
    return seen
def pbi_table(work):
    info={'producer':'ANACOM','report_id':'REP-Y5V2','report_url':REPORT,'public_visual_url':PBI,'scope':'Validation control only; national aggregate, no territorial inference; table via public context menu','state':'HOLD','filters':[]}
    assets=[];values={}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        page=browser.new_page(viewport={'width':1363,'height':940},locale='pt-PT')
        try:
            safe_goto(page,PBI)
            page.locator('[aria-label="Período"][role="listbox"]').wait_for(state='visible',timeout=60000)
            for segment,flags in [('Total',(False,False)),('Residencial',(True,False)),('Não residencial',(False,True))]:
                item={'segment':segment}
                try:
                    for label,wanted in zip(('Residencial','Não residencial'),flags):
                        cb=page.get_by_role('button',name=label,exact=True)
                        if not cb.count():cb=page.get_by_role('checkbox',name=label,exact=True)
                        cb.wait_for(state='visible',timeout=15000)
                        checked=cb.get_attribute('aria-pressed') or cb.get_attribute('aria-checked')
                        if checked not in ('true','false'):raise RuntimeError('unresolved_filter_state')
                        if (checked=='true')!=wanted:cb.click(timeout=10000)
                        if (cb.get_attribute('aria-pressed') or cb.get_attribute('aria-checked'))!=str(wanted).lower():raise RuntimeError('filter_state_mismatch')
                    page.wait_for_timeout(1400)
                    period=clean(page.get_by_role('combobox',name='Período',exact=True).first.inner_text())
                    axis=page.locator('[aria-label="Período"][role="listbox"]').first.bounding_box()
                    plots=page.locator('rect.tooltip-overlay').evaluate_all("es=>es.map(e=>{let b=e.getBoundingClientRect();return {x:b.x,y:b.y,width:b.width,height:b.height};}).filter(b=>b.width>20&&b.height>20)")
                    plot=next((b for b in plots if abs(b['x']-axis['x'])<40 and b['y']<axis['y']),None)
                    if not plot:raise RuntimeError('plot_not_identified')
                    page.mouse.click(plot['x']+plot['width']*.45,plot['y']+plot['height']*.22,button='right')
                    menu=page.get_by_text(re.compile(r'^(Show as a table|Mostrar como tabela|Mostrar como uma tabela)$',re.I),exact=True)
                    menu.first.wait_for(state='visible',timeout=8000);menu.first.click()
                    page.get_by_role('button',name=re.compile(r'Back to report|Voltar ao relat',re.I)).wait_for(timeout=15000)
                    data=pbi_rows(page)
                    item.update({'filter_period':period,'rows':len(data),'first':min(data),'last':max(data),'state':'ACQUIRED'})
                    values[segment]=data
                except Exception as e:item.update({'state':'HOLD','error':err(e)})
                finally:
                    back=page.get_by_role('button',name=re.compile(r'Back to report|Voltar ao relat',re.I))
                    if back.count() and back.first.is_visible():back.first.click(timeout=8000)
                    else:page.keyboard.press('Escape')
                info['filters'].append(item)
            # Fixed historical anchors from verified prior UI; latest can move.
            complete=set(values)=={'Total','Residencial','Não residencial'}
            keys=sorted(values.get('Total',{}))
            reconciled=complete and all(set(values[s])==set(keys) for s in values) and all(values['Total'][k]==values['Residencial'][k]+values['Não residencial'][k] for k in keys)
            anchor=complete and values['Total'].get('2022 T4')==4472779 and values['Residencial'].get('2021 T1')==3554269 and values['Não residencial'].get('2021 T1')==643186
            info.update({'anchor_pass':bool(anchor),'series_reconciled':bool(reconciled),'quarter_count':len(keys),'rows':sum(map(len,values.values())),'state':'ACQUIRED_VALIDATED' if anchor and reconciled and len(keys)>=23 else ('ACQUIRED_PARTIAL' if values else 'HOLD_TABLE')})
            if values:
                rows=[[k,seg,v] for seg,series in values.items() for k,v in sorted(series.items())]
                assets.append(write_asset(work,'REP-Y5V2__pbi-filtered-ui-table.csv',csv_bytes(['period_label','segment','accesses'],rows),PBI,'CSV','public_visual_table_transcription',{'rows':len(rows),'quarter_count':len(keys),'anchor_pass':bool(anchor),'series_reconciled':bool(reconciled)}))
        except Exception as e:info['error']=err(e)
        finally:browser.close()
    # Do not lose partial table results; fallback only when no table can be read.
    if not values:
        try:
            fa,fi=tooltip_fallback(work);assets+=fa;info['fallback']={'method':'public_tooltip','state':fi.get('state'),'rows':fi.get('tooltip_records',0)}
            if fi.get('state','').startswith('ACQUIRED'):info['state']='ACQUIRED_PARTIAL_TOOLTIP_ONLY'
        except Exception as e:info['fallback_error']=err(e)
    assets.append(receipt(work,'anacom-pbi-filtered-table',info,PBI));return assets,info

def open_geo(page,url,title):
    safe_goto(page,url)
    if not page.url.startswith('https://stat.anacom.pt/'):raise RuntimeError('unexpected_redirect')
    page.get_by_role('heading',name=title,exact=True).wait_for(timeout=45000)
    tab=page.get_by_role('tab',name='Tabela',exact=True)
    tab.click(timeout=15000)
    page.locator('table').filter(has_text='Concelhos').first.wait_for(state='visible',timeout=45000)
def combos(page):return page.locator('input[role="combobox"]')
def menu_options(page,combo):
    combo.click(timeout=10000)
    page.get_by_role('option').first.wait_for(state='visible',timeout=10000)
    vals=[clean(x.inner_text()) for x in page.get_by_role('option').all()]
    page.keyboard.press('Escape')
    return vals
def choose(page,combo,value):
    combo.click(timeout=10000)
    o=page.get_by_role('option',name=value,exact=True)
    o.wait_for(state='visible',timeout=10000);o.click()
def table_period(rows):
    p=[v for v in rows[0] if PERIOD.fullmatch(v)]
    if len(p)!=1:raise RuntimeError('unresolved_table_period')
    return p[0]
def await_period(page,period):
    table=page.locator('table').filter(has_text=re.compile(r'Concelhos')).first
    table.locator('tr').first.get_by_text(period,exact=True).wait_for(timeout=20000)
    page.wait_for_timeout(600)
    rows=public_rows(page)
    if table_period(rows)!=period:raise RuntimeError('period_header_mismatch')
    return rows
def parse_municipal(rows,period,dimension):
    # Producer sometimes has a constant Total or technology/segment first cell.
    h=rows[0];idx=h.index('Concelhos');pi=h.index(period)
    payload=[]
    for row in rows[1:]:
        if max(idx,pi)>=len(row):raise RuntimeError('nonrectangular_municipal_row')
        name=clean(row[idx]);value=clean(row[pi])
        if not name or not value:raise RuntimeError('missing_source_cell')
        if not (NUM.fullmatch(value) or value in ('-','—','–','..','…','n.d.','N.D.','x','X')):raise RuntimeError('unrecognized_value_label')
        payload.append([name,period,dimension,value])
    if not 1<=len(payload)<=308 or len({r[0] for r in payload})!=len(payload):raise RuntimeError('invalid_municipal_keys_'+str(len(payload)))
    if len(payload)!=308 and dimension!='HFC':raise RuntimeError('municipal_universe_count_'+str(len(payload)))
    return payload
def geo_tables(work,code):
    title,topic=GEO_SCOPE[code];url=GEO+code
    info={'producer':'ANACOM','indicator_code':code,'topic':topic,'source_url':url,'geography':'Concelhos; exact producer names; no interpolation or postcode/subscriber data','rows':0,'state':'HOLD','captures':[],'filters':[]}
    assets=[];out=[];raw=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        try:
            # New page for each observed technology filter avoids carried selections.
            modes=['Total','Fibra ótica','HFC'] if code=='IndG_002' else ['Total']
            for mode in modes:
                page=browser.new_page(viewport={'width':1500,'height':1000},locale='pt-PT',accept_downloads=True)
                try:
                    open_geo(page,url,title)
                    rows=public_rows(page);latest=table_period(rows)
                    cb=combos(page);n=cb.count()
                    if n not in (2,3):raise RuntimeError('unexpected_filter_count_'+str(n))
                    period_combo=cb.nth(n-2)
                    available=menu_options(page,period_combo)
                    periods=[v for v in available if PERIOD.fullmatch(v)]
                    if latest not in periods:raise RuntimeError('default_period_not_in_options')
                    if mode!='Total':
                        if n!=3:raise RuntimeError('technology_filter_unavailable')
                        opts=menu_options(page,cb.nth(0))
                        if mode not in opts:raise RuntimeError('technology_not_offered')
                        choose(page,cb.nth(0),mode);page.wait_for_timeout(1200)
                    # Counts/coverage already available through official CSV;
                    # check the current quarterly representation independently.
                    # New penetration-rate products: recover all enumerated annual/quarterly periods (bounded).
                    target=[latest] if code=='IndG_002' else periods[:40]
                    if len(target)>40:raise RuntimeError('period_scope_bound')
                    info['filters'].append({'mode':mode,'offered_periods':periods,'target_periods':target,'filter_count':n})
                    meta=page.locator('main').inner_text(timeout=5000)[:1200] if page.locator('main').count() else page.locator('body').inner_text()[:1200]
                    for period in target:
                        try:
                            if table_period(public_rows(page))!=period:choose(page,period_combo,period)
                            rows=await_period(page,period)
                            data=parse_municipal(rows,period,mode)
                            # For a changed technology, table header/leading dimension must not contradict selector.
                            # Record exact table, selected label and visible metadata without normalization.
                            if mode!='Total' and mode not in page.locator('body').inner_text()[:1800]:raise RuntimeError('technology_selection_not_visible')
                            raw.append({'period':period,'dimension':mode,'rows':rows})
                            out.extend(data)
                            info['captures'].append({'period':period,'dimension':mode,'rows':len(data),'state':'ACQUIRED_VALIDATED' if len(data)==308 else 'ACQUIRED_PARTIAL_SOURCE_UNIVERSE','unobserved_municipalities':308-len(data),'header':rows[0]})
                        except Exception as e:info['captures'].append({'period':period,'dimension':mode,'state':'HOLD','error':err(e)})
                        page.wait_for_timeout(600)
                    # Preserve producer native workbook for current/default or final period as exact additional evidence.
                    try:
                        if table_period(public_rows(page))!=latest:choose(page,period_combo,latest)
                        await_period(page,latest)
                        page.get_by_role('button',name=re.compile('Guardar',re.I)).first.click(timeout=10000)
                        excel=page.get_by_role('button',name=re.compile('Excel',re.I)).first
                        with page.expect_download(timeout=25000) as ev:excel.click(timeout=10000)
                        fp=work/(code+'__'+str(modes.index(mode))+'__tmp.xlsx');ev.value.save_as(fp)
                        data=fp.read_bytes()
                        if not data.startswith(b'PK\x03\x04') or len(data)>40_000_000:raise RuntimeError('invalid_xlsx')
                        from openpyxl import load_workbook
                        book=load_workbook(io.BytesIO(data),read_only=True,data_only=True)
                        sheets=[{'name':s.title,'rows':s.max_row,'cols':s.max_column} for s in book];book.close()
                        assets.append(write_asset(work,code+'__'+str(modes.index(mode))+'__producer-export.xlsx',data,url,'XLSX','producer_public_visual_excel_export',{'period':latest,'dimension':mode,'sheets':sheets}))
                    except Exception as e:info.setdefault('export_failures',[]).append({'mode':mode,'error':err(e)})
                    info.setdefault('visible_metadata',[]).append({'mode':mode,'text':meta})
                except Exception as e:info['captures'].append({'dimension':mode,'state':'HOLD','error':err(e)})
                finally:page.close()
        finally:browser.close()
    keys={(r[0],r[1],r[2]) for r in out}
    ok=sum(x.get('state') in ('ACQUIRED_VALIDATED','ACQUIRED_PARTIAL_SOURCE_UNIVERSE') for x in info['captures'])
    info.update({'rows':len(out),'unique_municipality_period_dimension_keys':len(keys),'successful_filter_tables':ok,'state':'ACQUIRED_VALIDATED' if out and len(keys)==len(out) and ok==len(info['captures']) and all(x.get('state')=='ACQUIRED_VALIDATED' for x in info['captures']) else ('ACQUIRED_PARTIAL' if out else 'HOLD_VISUAL_EXTRACTION')})
    if out and len(keys)==len(out):
        assets.append(write_asset(work,code+'__municipal-filtered-tables.csv',csv_bytes(['municipality_producer_label','period_label','dimension_selection','raw_display_value'],out),url,'CSV','public_municipal_visual_table_transcription',{'rows':len(out),'keys':len(keys),'tables':ok,'periods':sorted({r[1] for r in out}),'dimension_selections':sorted({r[2] for r in out})}))
        assets.append(write_asset(work,code+'__municipal-raw-tables.json',js_bytes(raw),url,'JSON','source_displayed_table_rows_with_headers',{'tables':len(raw),'rows':len(out)}))
    assets.append(receipt(work,'anacom-filtered-'+code,info,url));return assets,info

if __name__=='__main__':
    group=sys.argv[1]
    if group!='pbi' and group not in GEO_SCOPE:raise SystemExit('unsupported_group')
    result={}
    def f(work):
        a,i=pbi_table(work) if group=='pbi' else geo_tables(work,group)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-anacom-filtered-'+group.lower()+'-'+sig[:20]
        return a,i
    preserve('anacom-filtered-'+group.lower(),f)
    stage(result['tag'])

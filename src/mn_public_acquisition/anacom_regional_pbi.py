"""Territorial Power BI tables directly from published visual UI.
ANACOM REP-B5L7, NUTS 2024. Source labels and exact displayed values only.
No hidden model, private interface, or native export workaround.
"""
import csv, hashlib, io, json, os, re, sys, time
from playwright.sync_api import sync_playwright
from mn_public_acquisition.anacom_filtered_tables import clean, err, csv_bytes, js_bytes, safe_goto
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import write_asset, receipt
from mn_public_acquisition.anacom_public_wms import stage
ROOT='https://app.powerbi.com/view?r=eyJrIjoiYmFkNTM1ZjQtMTRmNi00NDBkLThlYWItNDFlNDA3ZmRjMTJjIiwidCI6IjQ0MGIyYjc4LWE5NjgtNGM5MS04YzUxLThhZWFjOTVkYzJlOCIsImMiOjl9'
REPORT='https://stat.anacom.pt/pt-PT/Relat%C3%B3rios/Relat%C3%B3rio/?id=REP-B5L7'
PAGES={'coverage':('77d01ea7d5aae92cd559','Cobertura','Taxa de cobertura','percent'),
       'premises':('5746791aa1b02ee00066','Alojamentos cablados','Alojamentos Cablados','count'),
       'accesses':('8deada0e309b8d1db814','Acessos','Acessos','count')}
REGIONS_II={'Alentejo','Algarve','Centro','Grande Lisboa','Norte','Oeste e Vale do Tejo','Península de Setúbal','Região Autónoma da Madeira','Região Autónoma dos Açores'}
REGIONS_III={'Alentejo Central','Alentejo Litoral','Algarve','Alto Alentejo','Alto Minho','Alto Tâmega e Barroso','Área Metropolitana do Porto','Ave','Baixo Alentejo','Beira Baixa','Beiras e Serra da Estrela','Cávado','Douro','Grande Lisboa','Lezíria do Tejo','Médio Tejo','Oeste','Península de Setúbal','Região Autónoma da Madeira','Região Autónoma dos Açores','Região de Aveiro','Região de Coimbra','Região de Leiria','Tâmega e Sousa','Terras de Trás-os-Montes','Viseu Dão Lafões'}
NORTE_III={'Alto Minho','Cávado','Ave','Área Metropolitana do Porto','Alto Tâmega e Barroso','Tâmega e Sousa','Douro','Terras de Trás-os-Montes'}
PERIOD=re.compile(r'^20\d\d T[1-4]$')
def toggle(page,label):
    b=page.get_by_role('button',name=label,exact=True)
    b.wait_for(state='visible',timeout=30000)
    if b.get_attribute('aria-pressed')!='true':
        try:b.click(timeout=4500)
        except Exception:
            # Same visible slicer control, pointer click using its rendered bounds.
            # Do not force clicks or bypass overlays; verify the selected state.
            box=b.bounding_box()
            if not box:raise
            page.mouse.click(box['x']+box['width']/2,box['y']+box['height']/2)
        page.wait_for_timeout(1500)
    if b.get_attribute('aria-pressed')!='true':raise RuntimeError('toggle_not_verified_'+label)
def read_table(page,metric,expected,unit):
    # Table mode only, not the underlying dataset. Role-based rows are virtualized.
    table=page.locator('.interactive-grid[role="grid"]').filter(has_text=re.compile(metric,re.I)).last
    table.wait_for(state='visible',timeout=25000)
    found={};stale=0;header=False
    for _ in range(20):
        rows=table.locator('[role="row"]').evaluate_all("es=>es.map(r=>Array.from(r.querySelectorAll('[role=columnheader],[role=rowheader],[role=gridcell]')).map(c=>c.innerText))")
        before=len(found)
        for row in rows:
            if len(row)!=2:continue
            name,raw=map(clean,row)
            if name=='Região' and raw.lower()==metric.lower():header=True;continue
            if name not in expected:continue
            pattern=r'\d{1,3}[.,]\d+%' if unit=='percent' else r'\d[\d ]*'
            if not re.fullmatch(pattern,raw):continue
            if unit=='percent' and not 0<=float(raw.rstrip('%').replace(',','.'))<=100:raise RuntimeError('invalid_percent')
            if name in found and found[name]!=raw:raise RuntimeError('unstable_table_value')
            found[name]=raw
        if set(found)==expected:break
        stale=stale+1 if len(found)==before else 0
        if stale>=3:break
        down=page.get_by_role('button',name='Scroll down',exact=True)
        try:
            if down.count():down.first.click(timeout=1000)
            else:raise RuntimeError('no_scroll_button')
        except Exception:
            b=table.bounding_box()
            if not b:raise RuntimeError('no_table_box')
            page.mouse.move(b['x']+b['width']/2,b['y']+b['height']/2);page.mouse.wheel(0,600)
        page.wait_for_timeout(350)
    if not header:raise RuntimeError('header_not_verified')
    if not found:raise RuntimeError('no_region_table_rows')
    return found
def map_boxes(page,expected):
    # Mainland maps have a tall visible viewport. Islands use separate wide insets.
    for _ in range(8):
        items=page.locator('svg.shapeMap').evaluate_all("es=>es.map(e=>{let b=e.getBoundingClientRect();return {x:b.x,y:b.y,w:b.width,h:b.height};}).filter(b=>b.w>50&&b.h>b.w)")
        if len(items)==expected:return sorted(items,key=lambda b:b['x'])
        page.wait_for_timeout(700)
    raise RuntimeError('mainland_map_count_'+str(len(items)))
def capture_map(page,idx,count,metric,regions,unit):
    boxes=map_boxes(page,count);b=boxes[idx]
    page.mouse.click(b['x']+b['w']*.51,b['y']+b['h']*.18,button='right')
    menu=page.get_by_text(re.compile(r'^(Show as a table|Mostrar como tabela|Mostrar como uma tabela)$',re.I),exact=True).first
    menu.wait_for(state='visible',timeout=10000);menu.click()
    back=page.get_by_role('button',name=re.compile(r'Back to report|Voltar ao relat',re.I))
    back.wait_for(state='visible',timeout=20000)
    try:return read_table(page,metric,regions,unit)
    finally:
        back.click();page.wait_for_timeout(800)
def acquire(work,group):
    pid,title,metric,unit=PAGES[group];url=ROOT+'&pageName='+pid
    info={'producer':'ANACOM','report_id':'REP-B5L7','report_url':REPORT,'public_visual_url':url,'page':title,'geography':'NUTS II and III 2024 source classifications; exact region labels','unit':unit,'state':'HOLD','captures':[],'scope':'Quarterly publicly selected visual tables, no underlying semantic model; counts/coverage not inferred from map colors.'}
    out=[];assets=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        page=browser.new_page(viewport={'width':1363,'height':940},locale='pt-PT')
        try:
            safe_goto(page,url)
            combo=page.get_by_role('combobox',name='Descricao_PT',exact=True)
            combo.wait_for(state='visible',timeout=60000)
            combo.click()
            page.get_by_role('option').filter(has_text=PERIOD).first.wait_for(timeout=15000)
            options=[clean(x.text_content() or '') for x in page.get_by_role('option').all()]
            periods=sorted(set(x for x in options if PERIOD.fullmatch(x)),reverse=True)
            page.keyboard.press('Escape')
            # Prioritize the newest year of available quarters; explicit bounded window.
            # Earlier options are logged for a subsequent historical run.
            target=periods if os.environ.get('MN_ANACOM_ALL_VISIBLE_PERIODS')=='1' else periods[:4]
            if not target:raise RuntimeError('period_menu_empty')
            info['offered_visible_periods']=periods;info['target_periods']=target
            for period in target:
                try:
                    # Fresh report canvas for the missing-level probe; prevents
                    # focus-mode exit state and other slicer selections persisting.
                    page.close()
                    page=browser.new_page(viewport={'width':1363,'height':940},locale='pt-PT')
                    safe_goto(page,url)
                    combo=page.get_by_role('combobox',name='Descricao_PT',exact=True)
                    combo.wait_for(state='visible',timeout=60000)
                    current=clean(combo.inner_text())
                    if period not in current:
                        combo.click();page.get_by_role('option',name=period,exact=True).click(timeout=15000)
                        page.wait_for_timeout(1300)
                    if period not in clean(combo.inner_text()):raise RuntimeError('period_filter_not_verified')
                except Exception as e:
                    info['captures'].append({'period':period,'state':'HOLD','error':err(e)});continue
                levels=[('NUTS2',REGIONS_II,'NUTSII 2024'),('NUTS3',REGIONS_III,'NUTSIII 2024')]
                if os.environ.get('MN_ANACOM_COMPLEMENTARY_ONLY')=='1':
                    levels=levels[:1] if group=='coverage' else levels[1:]
                for level,regions,toggle_name in levels:
                    try:toggle(page,toggle_name)
                    except Exception as e:
                        info['captures'].append({'period':period,'level':level,'state':'HOLD','error':err(e)});continue
                    technologies=['RAV','Fibra ótica','HFC'] if group in ('coverage','premises') else ['Total']
                    for idx,tech in enumerate(technologies):
                        c={'period':period,'level':level,'technology':tech}
                        try:
                            if group=='premises':toggle(page,tech)
                            if period not in clean(combo.inner_text()):raise RuntimeError('period_changed')
                            data=capture_map(page,idx if group=='coverage' else 0,3 if group=='coverage' else 1,metric,regions,unit)
                            if group=='coverage' and period=='2026 T3' and level=='NUTS2':
                                anchor={'RAV':96.9,'Fibra ótica':96.4,'HFC':50.9}[tech]
                                if float(data.get('Norte','0%').replace(',','.').rstrip('%'))!=anchor:raise RuntimeError('norte_manual_anchor_mismatch')
                            if group=='premises' and period=='2026 T3' and level=='NUTS2' and tech=='RAV' and int(data.get('Norte','0').replace(' ',''))!=2008839:raise RuntimeError('premises_manual_anchor_mismatch')
                            if group=='accesses' and period=='2026 T3' and level=='NUTS2' and int(data.get('Norte','0').replace(' ',''))!=1504531:raise RuntimeError('access_manual_anchor_mismatch')
                            if level=='NUTS3' and period=='2026 T3' and group in ('premises','accesses') and (group=='accesses' or tech=='RAV'):
                                anchor=2008839 if group=='premises' else 1504531
                                if sum(int(data[x].replace(' ','')) for x in NORTE_III)!=anchor:raise RuntimeError('nuts3_norte_total_anchor_mismatch')
                            out.extend([[period,level,tech,metric,region,value,unit] for region,value in sorted(data.items())])
                            c.update({'rows':len(data),'expected':len(regions),'missing_regions':sorted(regions-set(data)),'state':'ACQUIRED_VALIDATED' if set(data)==regions else 'ACQUIRED_PARTIAL'})
                        except Exception as e:
                            c.update({'state':'HOLD','error':err(e)})
                            back=page.get_by_role('button',name=re.compile(r'Back to report|Voltar ao relat',re.I))
                            if back.count() and back.first.is_visible():back.first.click()
                            else:page.keyboard.press('Escape')
                        info['captures'].append(c);page.wait_for_timeout(450)
        except Exception as e:info['error']=err(e)
        finally:browser.close()
    keys={(r[0],r[1],r[2],r[3],r[4]) for r in out}
    expected_tables=len(info.get('target_periods',[]))*(1 if os.environ.get('MN_ANACOM_COMPLEMENTARY_ONLY')=='1' else 2)*(3 if group in ('coverage','premises') else 1)
    complete=sum(c.get('state')=='ACQUIRED_VALIDATED' for c in info['captures'])
    info.update({'rows':len(out),'unique_keys':len(keys),'norte_nuts3_rows':sum(r[1]=='NUTS3' and r[4] in NORTE_III for r in out),'norte_nuts2_rows':sum(r[1]=='NUTS2' and r[4]=='Norte' for r in out),'complete_tables':complete,'expected_tables':expected_tables,'state':'ACQUIRED_VALIDATED' if out and complete==expected_tables and len(keys)==len(out) else ('ACQUIRED_PARTIAL' if out else 'HOLD_TABLES')})
    if out and len(keys)==len(out):
        assets.append(write_asset(work,'REP-B5L7__'+group+'__territorial-power-bi-tables.csv',csv_bytes(['period_label','nuts_2024_level','technology_filter','metric_label','region_producer_label','raw_display_value','unit'],out),url,'CSV','public_visual_filtered_regional_table',{'rows':len(out),'complete_tables':complete,'expected_tables':expected_tables,'norte_nuts3_rows':info['norte_nuts3_rows'],'norte_nuts2_rows':info['norte_nuts2_rows'],'periods':sorted({r[0] for r in out})}))
    assets.append(receipt(work,'anacom-regional-pbi-'+group,info,url));return assets,info
if __name__=='__main__':
    group=sys.argv[1]
    result={}
    def f(work):
        a,i=acquire(work,group)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-anacom-regional-pbi-'+group+'-'+sig[:20]
        return a,i
    preserve('anacom-regional-pbi-'+group,f)
    stage(result['tag'])

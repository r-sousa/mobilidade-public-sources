"""Actual public Power BI report UI pilot and producer-provided official PDF routes.
No semantic-model endpoint, export bypass, hidden tables, or personal observations.
Extract only public chart tooltips and accessibility labels under observed page filters.
"""
import base64,hashlib,io,json,re,sys,time
from playwright.sync_api import sync_playwright
import pdfplumber
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,write_asset,receipt
from mn_public_acquisition.anacom_public_wms import stage
PBI='https://app.powerbi.com/view?r=eyJrIjoiNjA0NmIwYzItYzg2Ni00Mjc0LTkyZmYtYjE1OGQxNmVlOGI0IiwidCI6IjQ0MGIyYjc4LWE5NjgtNGM5MS04YzUxLThhZWFjOTVkYzJlOCIsImMiOjl9&pageName=3ed38dd81f683f72295e'
REPORT='https://stat.anacom.pt/pt-PT/Relat%C3%B3rios/Relat%C3%B3rio/?id=REP-Y5V2'
def clean(s):return ' '.join(s.split())
def pbi(work):
    info={'producer':'ANACOM','report_id':'REP-Y5V2','report_url':REPORT,'public_visual_url':PBI,'page_name':'Clientes e Acessos','scope':'Public Power BI displayed aggregate tooltips and accessible chart labels, exact as published; not raw model or full underlying datasets.','state':'HOLD'}
    assets=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        page=browser.new_page(viewport={'width':1363,'height':940},locale='pt-PT')
        try:
            resp=page.goto(PBI,wait_until='domcontentloaded',timeout=60000)
            if resp and resp.status>=400:raise RuntimeError('http_'+str(resp.status))
            page.locator('[aria-label="Período"][role="listbox"]').wait_for(state='visible',timeout=60000)
            page.wait_for_timeout(1500)
            axis=page.locator('[aria-label="Período"][role="listbox"]').first
            tick=axis.locator('text').evaluate_all("""es=>es.map(e=>{let b=e.getBoundingClientRect();return {text:e.textContent,x:b.left+b.width/2,width:b.width};}).filter(e=>e.width>0)""")
            axisbox=axis.bounding_box(timeout=10000)
            if not axisbox or not tick:raise RuntimeError('no_axis_or_ticks')
            # Tooltip overlay and visible time-axis are public visual geometry. Derive a hover position inside the observed plot; label match is mandatory.
            overlays=page.locator('rect.tooltip-overlay').evaluate_all("es=>es.map(e=>{let b=e.getBoundingClientRect();return {x:b.x,y:b.y,width:b.width,height:b.height};}).filter(b=>b.width>20&&b.height>20)")
            plot=next((b for b in overlays if abs(b['x']-axisbox['x'])<40 and b['y']<axisbox['y']),None)
            hover_y=plot['y']+plot['height']/2 if plot else axisbox['y']-.36*axisbox['width']
            info['axis_geometry']=axisbox;info['overlay_geometry']=plot;info['hover_y']=hover_y
            # Verify chart label and tooltip period at every point; never infer from pixel position.
            rows=[]
            for t in tick[:32]:
                m=re.search(r'(20\d\d T[1-4])',t['text'])
                if not m:continue
                period=m.group(1)
                page.mouse.move(t['x'],hover_y)
                try:
                    page.locator('.tooltip-header').filter(has_text=period).wait_for(state='visible',timeout=2500)
                    tt=page.locator('.tooltip-data-container').last
                    header=clean(tt.locator('.tooltip-header').inner_text())
                    if header!=period:continue
                    cells=tt.locator('.tooltip-row').evaluate_all("""rs=>rs.map(r=>({label:r.querySelector('.tooltip-title-cell')?.innerText,value:r.querySelector('.tooltip-value-cell')?.innerText}))""")
                    for c in cells:
                        if c['label']=='Acessos' and re.fullmatch(r'\d[\d \u00a0\u202f]*',c['value'] or ''):
                            rows.append({'period':period,'metric':'fixed_internet_accesses','label':c['label'],'value':int(re.sub(r'\s','',c['value'])),'raw_display':c['value'],'unit':'accesses','geography':'Portugal','capture_method':'public_visual_tooltip'})
                except Exception:continue
            uniq={x['period']:x for x in rows}
            rows=list(uniq.values())
            # Public aria labels on the pie and card; preserve exact visible semantics and format.
            labels=page.locator('[aria-label]').evaluate_all("""es=>es.map(e=>({label:e.getAttribute('aria-label'),role:e.getAttribute('role')})).filter(x=>x.label&&(/Comercialização (Pacote|Single play)\. Acessos/i.test(x.label)||/^(accesses,|clients,|in 100 families,|DestaqueAcessosVelocidade|YoY var\.)/i.test(x.label)))""")
            selected=page.locator('[role="combobox"][aria-label="Período"]').first.inner_text(timeout=5000) if page.locator('[role="combobox"][aria-label="Período"]').count() else 'UNRESOLVED_FILTER'
            info.update({'filter_period':clean(selected),'visible_axis_ticks':len(tick),'tooltip_records':len(rows),'public_accessible_labels':labels,'coverage':'Visible time-axis ticks only; scrollbar may contain additional periods; no exhaustive series claim.','observed_2022T4_anchor_pass':any(x['period']=='2022 T4' and x['value']==4472779 for x in rows)})
            if len(rows)>=3 and info['observed_2022T4_anchor_pass']:
                assets.append(write_asset(work,'ANACOM-REP-Y5V2__pbi-public-tooltip-values.jsonl',(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in rows)).encode(),PBI,'JSONL','public_pbi_visual_tooltip_values',{'rows':len(rows),'periods':[x['period'] for x in rows],'observed_anchor_pass':True}))
                info['state']='ACQUIRED_VALIDATED'
            if labels:
                assets.append(write_asset(work,'ANACOM-REP-Y5V2__pbi-public-accessibility-labels.json',json.dumps({'filter_period':clean(selected),'labels':labels},ensure_ascii=False,indent=2).encode(),PBI,'JSON','public_pbi_visual_accessible_numeric_labels',{'labels':len(labels),'filter_period':clean(selected)}))
                if info['state']!='ACQUIRED_VALIDATED':info['state']='ACQUIRED_PARTIAL'
        except Exception as e:info['error']=type(e).__name__+': '+str(e)[:250]
        finally:browser.close()
    assets.append(receipt(work,'anacom-pbi',info,PBI));return assets,info
def reports(work):
    records=[
      ('REF-C0V6','Desenvolvimento do 5G em Portugal','6b32f2f8-a2b9-f011-bbd2-7ced8d2ea891','2026-12-04'),
      ('REP-Y5V2','Serviço de acesso à Internet em local fixo','cc2bd9a9-2786-ef11-ac21-002248a2e6c8','2026-12-07')]
    info={'producer':'ANACOM','report_scope':'Exact official public PDF links observed in STAT.ANACOM reports; current 2026 Q3 editions, not historical Q4 2025.','results':[]};assets=[]
    for code,title,uid,publication in records:
        url='https://stat.anacom.pt/_api/cr8db_stat_staticreports('+uid+')/cr8db_filept/$value'
        r={'report_id':code,'title':title,'publication_date':publication,'source_url':url}
        try:
            raw,actual,ct=public_get(url,max_bytes=45_000_000)
            if raw.lstrip().startswith(b'{'):
                data=json.loads(raw)
                if not isinstance(data.get('value'),str):raise RuntimeError('not_public_file_envelope')
                raw=base64.b64decode(data['value'],validate=True)
            if not raw.startswith(b'%PDF-'):raise RuntimeError('not_pdf')
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                r['pages']=len(pdf.pages);tx=[];tables=[]
                for idx,p in enumerate(pdf.pages):
                    t=p.extract_text() or '';tx.append(t)
                    for tb in p.extract_tables():
                        if tb and len(tb)>1:tables.append({'page':idx+1,'rows':tb})
                r['text_pages']=sum(bool(x.strip()) for x in tx)
                r['table_candidates']=len(tables)
                r['edition_anchor_5g']=bool(re.search(r'16[ .\u00a0]?345',' '.join(tx))) if code=='REF-C0V6' else None
                r['edition_anchor_fixed']=bool(re.search(r'50[,.]8',' '.join(tx))) if code=='REP-Y5V2' else None
                if not r['pages'] or not r['text_pages']:raise RuntimeError('empty_pdf')
            r['state']='ACQUIRED_VALIDATED'
            assets.append(write_asset(work,code+'__producer-original.pdf',raw,actual,'PDF','official_public_report_original',r))
            if tables:assets.append(write_asset(work,code+'__extracted-table-candidates.json',json.dumps(tables,ensure_ascii=False,indent=2).encode(),url,'JSON','producer_pdf_table_candidates_semantic_qa_pending',{'table_candidates':len(tables)}))
        except Exception as e:r['state']='HOLD';r['error']=type(e).__name__+': '+str(e)[:250]
        info['results'].append(r)
    info['reports_acquired']=sum(r['state']=='ACQUIRED_VALIDATED' for r in info['results'])
    info['state']='ACQUIRED_VALIDATED' if info['reports_acquired']==len(records) else ('ACQUIRED_PARTIAL' if info['reports_acquired'] else 'HOLD_REPORTS')
    assets.append(receipt(work,'anacom-stat-reports',info,REPORT));return assets,info
if __name__=='__main__':
    group=sys.argv[1];result={}
    def f(work):
        a,i={'pbi':pbi,'reports':reports}[group](work)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-anacom-'+group+'-'+sig[:20]
        return a,i
    preserve('anacom-'+group,f)
    stage(result['tag'])

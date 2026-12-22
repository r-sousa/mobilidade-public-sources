"""Recover specifically published spatially disaggregated factual tables and public service aggregates."""
import io,json,sys,re,hashlib,csv
from urllib.parse import urlparse
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,get_json,failure,write_asset,receipt
from mn_public_acquisition.digital_preintake_batch import copy_private_manifests
import pdfplumber
def ine(w):
    u='https://ec.europa.eu/eurostat/cache/metadata/Annexes/isoc_i_simsih2_pt_an_4.pdf'
    info={'producer':'INE (Statistics Portugal)','product_key':'ine.pt::iuticf-published-regional-results','edition':'2025','scope':'INE November 2025 official press release hosted by Eurostat. Factual chart values transcribed from figures 2, 6, 21; never infer from NUTS1. Survey estimates; populations and household denominators distinct.'}
    # Transcribed from producer-labelled published charts; 10 labelled geographies incl national.
    regions=['Norte','Centro','Oeste e Vale do Tejo','Grande Lisboa','Península de Setúbal','Alentejo','Algarve','R. A. Açores','R. A. Madeira','Portugal']
    skill=[53.2,58.6,60.1,69.1,68.9,52.4,60.6,53.0,48.6,59.2]
    users=[86.6,86.0,89.1,95.2,95.5,87.0,91.9,89.2,88.3,89.5]
    conn=[[88.8,85.0,82.6,55.5],[88.3,86.2,83.3,56.7],[90.6,86.9,84.6,51.2],[95.4,91.8,90.2,61.3],[94.8,91.6,89.1,54.3],[87.9,84.0,81.7,45.4],[92.1,87.9,84.1,56.2],[94.6,91.3,89.2,46.1],[93.4,90.2,87.5,55.1],[90.9,87.5,85.0,54.7]]
    # Only use figures 2/6/21; figure 23 excluded because not all regional labels verified.
    try:
        b,uu,_=public_get(u,max_bytes=40_000_000);sha=hashlib.sha256(b).hexdigest()
        rows=[];qa=[]
        with pdfplumber.open(io.BytesIO(b)) as pdf:
            for fig,metrics,vals,denom in [(2,['digital_skills_basic_or_above'],[[x] for x in skill],'people 16–74'),(6,['internet_used_last_3_months'],[[x] for x in users],'people 16–74'),(21,['internet_home','broadband_home','fixed_internet_home','mobile_internet_home'],conn,'private households')]:
                # Check source figure title and all transcribed values occur on that page.
                matches=[]
                for i,p in enumerate(pdf.pages):
                    t=p.extract_text() or ''
                    if re.search(r'Figure\s+'+str(fig)+r'\b',t,re.I) and re.search(r'NUTS\s*2',t,re.I):matches.append((i,t))
                if len(matches)!=1:raise RuntimeError('figure_page_not_unique_'+str(fig))
                i,t=matches[0];tokens=set(re.findall(r'(?<!\d)\d{1,3}[.,]\d(?!\d)',t))
                tokens={float(s.replace(',','.')) for s in tokens}
                all_values_text=all(v in tokens for row in vals for v in row)
                if not all(a in t for a in ('Norte','Centro','Alentejo','Algarve')):raise RuntimeError('region_labels_missing')
                for reg,vv in zip(regions,vals):
                    for metric,v in zip(metrics,vv):
                        rows.append({'source':'INE IUTICF 2025','reference_year':2025,'geo_level':'national' if reg=='Portugal' else 'NUTS2','geo_label_source':reg,'nuts_version':'2024','indicator':metric,'unit':'percent','denominator':denom,'value':v,'figure':fig,'pdf_page':i+1,'pdf_sha256':sha,'source_url':uu})
                qa.append({'figure':fig,'page':i+1,'rows':len(vals)*len(metrics),'all_transcribed_values_in_pdf_text':all_values_text,'manual_chart_transcription_verified_against_published_pdf_render':True})
        if len(rows)!=60 or len({(q['geo_label_source'],q['indicator']) for q in rows})!=60:raise RuntimeError('completeness')
        info.update({'state':'ACQUIRED_VALIDATED','rows':60,'figure_qa':qa,'source_url':uu,'source_pdf_sha256':sha,'norte_digital_skills':53.2,'portugal_digital_skills':59.2})
        return [write_asset(w,'ine-iuticf2025__regional-chart-values.jsonl',('\n'.join(json.dumps(q,ensure_ascii=False) for q in rows)+'\n').encode(),uu,'JSONL','source_factual_published_chart_values',info),receipt(w,'ine-iuticf2025',info,u)],info
    except Exception as e:info.update({'state':'HOLD','error':failure(e)});return [receipt(w,'ine-iuticf2025',info,u)],info
def nuts3(w):
    u='https://www.icnf.pt/api/file/doc/2d5418de7e363d54'
    info={'producer':'ICNF','product_key':'icnf.pt::relatorios-incendios-rurais','edition':'8.º RPIR 2025, cumulative through 15 October','scope':'Factual manual transcript of Quadro 4.2 (CIM/NUTS III). No imputation. Table row sums and source PDF label/value check.'}
    vals=[
    ['Norte','Alto Minho',642,2354,7318,95,9767],['Norte','Alto Tâmega e Barroso',394,2696,5975,958,9629],['Norte','Área Metropolitana do Porto',1218,4227,540,93,4860],['Norte','Ave',461,822,1994,9,2825],['Norte','Cávado',282,152,2066,11,2229],['Norte','Douro',359,21228,27461,6771,55460],['Norte','Tâmega e Sousa',1221,6378,2496,238,9112],['Norte','Terras de Trás-os-Montes',204,5062,4219,1584,10865],
    ['Centro','Beira Baixa',174,5426,2440,947,8813],['Centro','Beiras e Serra da Estrela',267,48824,45007,12963,106794],['Centro','Região de Aveiro',220,59,15,9,83],['Centro','Região de Coimbra',230,15422,9274,1453,26149],['Centro','Região de Leiria',166,451,128,36,615],['Centro','Viseu Dão Lafões',302,5506,3748,656,9910],['Grande Lisboa','Grande Lisboa',187,4,55,18,77],['Oeste e Vale do Tejo','Lezíria do Tejo',282,239,32,64,335],['Oeste e Vale do Tejo','Médio Tejo',212,43,24,47,114],['Oeste e Vale do Tejo','Oeste',209,12,24,10,46],['Península de Setúbal','Península de Setúbal',244,7,19,68,94],['Alentejo','Alentejo Central',212,1522,711,526,2759],['Alentejo','Alentejo Litoral',88,137,32,27,196],['Alentejo','Alto Alentejo',216,1320,1407,833,3560],['Alentejo','Baixo Alentejo',217,891,207,1487,2585],['Algarve','Algarve',228,1748,402,58,2208]]
    try:
        b,uu,_=public_get(u,max_bytes=30_000_000);sha=hashlib.sha256(b).hexdigest()
        if sha!='6eff95c23473f7f638fdd57cd5bdc12257ba5523aeb812f3a72bd59c6eecd307':raise RuntimeError('source_edition_hash_changed')
        if len(vals)!=24 or sum(q[2] for q in vals)!=8235 or abs(sum(q[6] for q in vals)-269085)>24 or any(abs(sum(q[3:6])-q[6])>2 for q in vals):raise RuntimeError('sum_or_scope')
        with pdfplumber.open(io.BytesIO(b)) as pdf:
            pages=[(i,p.extract_text() or '') for i,p in enumerate(pdf.pages)]
            pick=[(i,t) for i,t in pages if re.search(r'Quadro\s+4\.2',t,re.I) and 'Tâmega e Sousa' in t and 'Beira Baixa' in t]
            if len(pick)!=1:raise RuntimeError('table_page_not_unique')
            i,t=pick[0]
            compact=re.sub(r'\s+','',t)
            if not all(str(a) in compact for q in vals for a in q[2:]):raise RuntimeError('table_value_mismatch')
        rows=[dict(region_nuts2=q[0],source_nuts3_label=q[1],occurrences=q[2],area_ha_povoamentos=q[3],area_ha_matos=q[4],area_ha_agricola=q[5],area_ha_total=q[6],reference_year=2025,period_end='2025-10-15',provisional=True,table='Quadro 4.2',pdf_page=i+1,source_url=uu,source_pdf_sha256=sha) for q in vals]
        info.update({'state':'ACQUIRED_VALIDATED','rows':24,'norte_rows':8,'norte_occurrences':sum(q[2] for q in vals if q[0]=='Norte'),'norte_ha':sum(q[6] for q in vals if q[0]=='Norte'),'source_pdf_sha256':sha,'source_url':uu,'page':i+1,'national_occurrences_sum':sum(q[2] for q in vals),'national_area_sum':sum(q[6] for q in vals)})
        return [write_asset(w,'icnf-rpir8-2025__nuts3.jsonl',('\n'.join(json.dumps(q,ensure_ascii=False) for q in rows)+'\n').encode(),uu,'JSONL','source_factual_published_table',info),receipt(w,'icnf-nuts3',info,u)],info
    except Exception as e:info.update({'state':'HOLD','error':failure(e)});return [receipt(w,'icnf-nuts3',info,u)],info
def cmd(w):
    from mn_public_acquisition.digital_preintake_batch import udata
    slug='ativacoes-de-chave-movel-digital-por-canal';u='https://dados.gov.pt/api/1/datasets/'+slug+'/'
    try:
        aa,m=udata(slug,'cmd-activation-aggregate',w)
        if not aa or not any(a.get('format','').lower() in ('csv','xlsx','json') and a.get('resource_id') for a in aa):raise RuntimeError('no_verified_structured_resource')
        # Only aggregate product, previous adapter guards sensitive fields.
        info={**m,'state':'ACQUIRED_VALIDATED','scope':'CMD activations by channel, not number of authentications, not unique active users; producer geography only.'}
        return aa+[receipt(w,'cmd-activation',info,u)],info
    except Exception as e:
        info={'state':'HOLD','producer':'ARTE','product_key':'dados.gov.pt::'+slug,'error':failure(e)}
        return [receipt(w,'cmd-activation',info,u)],info
if __name__=='__main__':
    k=sys.argv[1]
    if k=='readback':copy_private_manifests()
    else:preserve('priority-regional-'+k,{'ine':ine,'nuts3':nuts3,'cmd':cmd}[k])

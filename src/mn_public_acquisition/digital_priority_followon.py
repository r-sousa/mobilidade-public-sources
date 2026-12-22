"""Follow-on public evidence acquisition; distinct from prior failed routes."""
import re, json, io, sys, hashlib, csv, gzip, bz2
from urllib.parse import urljoin,urlparse
from pathlib import Path
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get, get_json, failure, write_asset, receipt
from mn_public_acquisition.digital_priority_recovery import pdf_tables
from mn_public_acquisition.digital_preintake_batch import copy_private_manifests
from bs4 import BeautifulSoup
import pdfplumber
def agif(w):
    urls={2025:'https://www.agif.pt/app/uploads/2026/07/Relatorio_Atividades_SGIFR_2025_v20260715.pdf',2024:'https://www.agif.pt/app/uploads/2025/07/SGIFR-RelatorioActividades2024.pdf',2023:'https://www.agif.pt/app/uploads/2024/06/Relatorio-de-Atividades-SGIFR-2023_19jun.pdf'}
    assets=[];rs=[]
    for y,u in urls.items():
        try:
            b,uu,_=public_get(u,max_bytes=90_000_000)
            if not b.startswith(b'%PDF'):raise RuntimeError('not_pdf')
            aa,p=pdf_tables(w,'agif-'+str(y),uu,b,[r'SGIFR',str(y)])
            assets+=aa;rs.append({'edition':y,'state':'ACQUIRED_VALIDATED','source_url':uu,'profile':p})
        except Exception as e:rs.append({'edition':y,'state':'HOLD','source_url':u,'error':failure(e)})
    info={'state':'ACQUIRED_VALIDATED' if assets else 'HOLD','product_key':'agif.pt::relatorios-anuais-sgifr','producer':'AGIF','results':rs,'scope':'Report table extracts; no assumption of consistent regional granularity or final semantic mapping.'}
    return assets+[receipt(w,'agif',info,'https://www.agif.pt/pt/relatorios-anuais')],info
def procurement(w):
    u='https://files.diariodarepublica.pt/cp_hora/2024/03/052/417448221.pdf'
    info={'producer':'Diário da República / CCDR','product_key':'dre.pt::CPI.AGRUP.2023.CONET','scope':'Public tender notice and lots; not award, contract value, project execution or network location. F81 related; no double counting.'}
    try:
        b,uu,_=public_get(u,max_bytes=20_000_000)
        with pdfplumber.open(io.BytesIO(b)) as pdf:
            s='\n'.join(p.extract_text() or '' for p in pdf.pages)
            if 'CPI.AGRUP.2023.CONET' not in s:raise RuntimeError('notice_identity_mismatch')
            matches=re.findall(r'N[º°o.]\s*:\s*(LOT-\d+)\s+Descrição do Lote\s*:\s*(.*?)\s+Preço base s/IVA\s*:\s*([\d.,]+)\s*EUR\s+Valor Estimado do Lote\s*:\s*([\d.,]+)\s*EUR',s,re.S|re.I)
            rows=[]
            for lot,name,price,estimated in matches:
                rows.append({'procedure':'CPI.AGRUP.2023.CONET','notice_date':'2024-03-13','lot':lot,'region':' '.join(name.split()),'base_price_eur':price.replace('.','').replace(',','.'),'estimated_price_eur':estimated.replace('.','').replace(',','.'),'evidence_type':'tender_notice_not_award'})
            if len(rows)!=7 or len({r['lot'] for r in rows})!=7 or not any(r['lot']=='LOT-0001' and r['region']=='Norte' and r['base_price_eur']=='54860000.00' for r in rows):raise RuntimeError('lot_completeness_or_anchor')
            total=sum(__import__('decimal').Decimal(r['base_price_eur']) for r in rows)
            if total!=__import__('decimal').Decimal('172260400.00'):raise RuntimeError('total_mismatch')
        p={'rows':7,'total_base_eur':str(total),'norte_anchor_verified':True,'source_pdf_sha256':hashlib.sha256(b).hexdigest(),'scope':info['scope']}
        info.update({'state':'ACQUIRED_VALIDATED','profile':p,'source_url':uu})
        return [write_asset(w,'cpi-agrup-2023-conet__lots.json',json.dumps(rows,ensure_ascii=False).encode(),uu,'JSON','source_factual_notice_table',p),receipt(w,'procurement',info,u)],info
    except Exception as e:info.update({'state':'HOLD','error':failure(e)});return [receipt(w,'procurement',info,u)],info
def anacom(w):
    cases=[('netmede-2025q3','https://anacom.pt/render.jsp?contentId=1823366',[r'NET.mede',r'2025']),('5g-2025q4','https://anacom.pt/render.jsp?contentId=1828211',[r'5G',r'2025']),('skills-2025','https://anacom.pt/streaming/Competencias_digitais_2025.pdf?contentId=1825535&field=ATTACHED_FILE',[r'Competências digitais',r'2025'])]
    assets=[];rs=[]
    for key,u,expected in cases:
        rec={'key':key,'landing_url':u,'attempts':[]};pdfs=[]
        try:
            b,uu,_=public_get(u,max_bytes=40_000_000)
            if b.startswith(b'%PDF'):pdfs.append((uu,b))
            else:
                s=BeautifulSoup(b,'html.parser')
                for a in s.find_all('a',href=True):
                    link=urljoin(uu,a['href']);host=urlparse(link).hostname or ''
                    if host.endswith('anacom.pt') and (re.search(r'\.pdf\?|\.pdf$',link,re.I) or '/streaming/' in link) and re.search(r'net.?mede|5g|compet[eê]ncia',link+' '+a.get_text(),re.I):pdfs.append((link,None))
            for link,data in pdfs[:5]:
                try:
                    if not data:data,_,_=public_get(link,max_bytes=60_000_000)
                    aa,p=pdf_tables(w,'anacom-'+key,link,data,expected);assets+=aa;rec.update({'state':'ACQUIRED_VALIDATED','profile':p,'source_url':link});break
                except Exception as e:rec['attempts'].append({'url':link,'error':failure(e)})
            if rec.get('state')!='ACQUIRED_VALIDATED':rec['state']='HOLD'
        except Exception as e:rec.update({'state':'HOLD','error':failure(e)})
        rs.append(rec)
    info={'state':'ACQUIRED_VALIDATED' if assets else 'HOLD','producer':'ANACOM','results':rs,'scope':'Aggregate statistical report tables, no site locations, no extrapolated coverage or regional values.'}
    return assets+[receipt(w,'anacom-followon',info,'https://anacom.pt/')],info
def fwi(w):
    base='https://mf2.ipma.pt/downloads/data/lsasaf/fwi/2025/'
    info={'producer':'IPMA / LSA SAF','product_key':'ipma.pt::lsasaf-fwi','scope':'Satellite gridded FWI data as published; not station FWI or combined RCM. Bounded August 2025 pilot, not complete history.','attempts':[],'files':[]}
    assets=[]
    try:
        # Only actual publicly listed links; bound archive traversal to August 2025.
        def links(u):
            b,v,_=public_get(u,max_bytes=5_000_000)
            return sorted(set(urljoin(v,a['href']) for a in BeautifulSoup(b,'html.parser').find_all('a',href=True) if urljoin(v,a['href']).startswith(base) and urljoin(v,a['href'])!=v and '?' not in a['href']))
        roots=links(base);front=[u for u in roots if re.search(r'/08/?$|/202508/?$',u)]
        listed=[]
        for u in front[:2]:
            ls=links(u);listed+=ls
            for d in [x for x in ls if re.search(r'/(?:0[1-9]|[12][0-9]|3[01])/$',x)][:31]:
                try:listed+=links(d)
                except Exception:pass
        names=[u for u in sorted(set(listed)) if re.search(r'FWI',u,re.I) and re.search(r'\.(?:nc|h5|hdf5|tif|tiff)(?:\.(?:gz|bz2))?$',u,re.I)]
        info['offered_native_file_count']=len(names)
        for i,u in enumerate(names[:12]):
            try:
                b,uu,_=public_get(u,max_bytes=75_000_000)
                d=gzip.decompress(b) if b[:2]==b'\x1f\x8b' else bz2.decompress(b) if b[:3]==b'BZh' else b
                if len(d)>300_000_000:raise RuntimeError('decoded_limit')
                if d[:8]==b'\x89HDF\r\n\x1a\n':
                    import h5py
                    with h5py.File(io.BytesIO(d),'r') as h:
                        arr=[]
                        h.visititems(lambda k,v:arr.append({'name':k,'shape':list(v.shape),'dtype':str(v.dtype)}) if isinstance(v,h5py.Dataset) else None)
                    if not any(len(a['shape'])>=2 and re.search('fwi|fire',a['name'],re.I) for a in arr):raise RuntimeError('fwi_variable_not_confirmed')
                    p={'format':'HDF5','variables':arr[:50]}
                elif d[:4] in (b'CDF\x01',b'CDF\x02',b'CDF\x05'):
                    import netCDF4
                    with netCDF4.Dataset('memory',memory=d) as nc:
                        p={'format':'netCDF','variables':{k:list(v.shape) for k,v in nc.variables.items()}}
                    if not any(re.search('fwi|fire',k,re.I) for k in p['variables']):raise RuntimeError('fwi_variable_not_confirmed')
                else:raise RuntimeError('not_verified_native_numeric_data')
                a=write_asset(w,'fwi-'+str(i)+'__'+Path(urlparse(uu).path).name,b,uu,'native archive','source_native',p);assets.append(a);info['files'].append({'name':a['asset_name'],'source_url':uu,'profile':p})
            except Exception as e:info['attempts'].append({'url':u,'error':failure(e)})
        if not names:raise RuntimeError('no_public_numeric_native_links')
    except Exception as e:info['attempts'].append({'error':failure(e)})
    info['state']='ACQUIRED_VALIDATED' if assets else 'HOLD';return assets+[receipt(w,'fwi',info,base)],info
if __name__=='__main__':
    k=sys.argv[1]
    if k=='readback':copy_private_manifests()
    else:preserve('priority-followon-'+k,{'agif':agif,'procurement':procurement,'anacom':anacom,'fwi':fwi}[k])

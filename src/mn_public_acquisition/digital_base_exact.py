"""Targeted official data intake: BASE records, TED award notice, and M-Lab aggregate monthly stats.
Private release sink only; no canonical allocation and no API credential requests."""
import sys,io,json,hashlib,zipfile,re,gzip,math,datetime,unicodedata
from urllib.parse import urlparse
from pathlib import Path
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import public_get,get_json,failure,write_asset,receipt
from mn_public_acquisition.digital_preintake_batch import copy_private_manifests
from defusedxml import ElementTree as ET

BASE='https://dados.gov.pt/api/1/datasets/66d72d488ca4b7cb2de28712/'
TED='https://ted.europa.eu/pt/notice/499781-2026/xml'
MLAB='https://storage.googleapis.com/mlab-sandbox-iqb-us-central1/manifest/v0/manifest.json'
def norm(s):return ''.join(c for c in unicodedata.normalize('NFKD',str(s).lower()) if not unicodedata.combining(c) and c.isalnum())
def bytesjson(rows):return ('\n'.join(json.dumps(r,ensure_ascii=False,default=str,allow_nan=False) for r in rows)+'\n').encode()
def base(w):
    import ijson
    info={'producer':'IMPIC / Portal BASE','product_key':'mobilidade-source-id::F81','dataset_id':'66d72d488ca4b7cb2de28712','requested_year':2026,'procedure':'CPI.AGRUP.2023.CONET','scope':'Public annual contract extract. Target procedure / exact notices or corporate dstelecom + matching contract object. No unrelated contract data or natural-person party identifiers persisted.'}
    try:
        j,_=get_json(BASE,max_bytes=8_000_000);resources=j.get('resources',[])
        pick=[r for r in resources if '2026' in str(r.get('title','')) and str(r.get('format','')).lower()=='zip']
        if len(pick)!=1:raise RuntimeError('2026_zip_not_unique_'+str(len(pick)))
        r=pick[0];b,u,_=public_get(r['url'],max_bytes=140_000_000)
        sha=hashlib.sha256(b).hexdigest();rows=[];all_fields=set();scanned=0
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            members=[f for f in z.infolist() if f.filename.lower().endswith('.json') and not f.is_dir()]
            if len(members)!=1 or members[0].file_size>1_800_000_000:raise RuntimeError('unexpected_archive_members')
            mem=members[0]
            with z.open(mem) as f:
                # Detect array or object wrapping array; do not dump unrelated records to logs.
                events=ijson.parse(f);prefix,event,val=next(events)
                if event=='start_array': item_path='item'
                elif event=='start_map':
                    item_path=None
                    for pr,ev,v in events:
                        if ev=='start_array' and '.' not in pr:
                            item_path=pr+'.item';break
                    if not item_path:raise RuntimeError('json_array_missing')
                else:raise RuntimeError('unexpected_json_root')
            with z.open(mem) as f:
                for rec in ijson.items(f,item_path,use_float=True):
                    if not isinstance(rec,dict):continue
                    scanned+=1
                    text=json.dumps(rec,ensure_ascii=False,default=str);clean=norm(text)
                    exact=str(rec.get('idprocedimento',''))=='6813894' or str(rec.get('nAnuncio','')).strip() in ('21366/2023','4264/2024','16284/2024','499781-2026','758972-2023')
                    phrase='redesdecomunicacoeseletronicasdecapacidademuitoelevada' in clean
                    parties='dstelecom' in clean and ('comissaodecoordenacaoedesenvolvimentoregional' in clean or 'ccdr' in clean)
                    if not (exact or phrase and parties):continue
                    if not phrase:continue
                    # Keep specific published contract/corporate institutional fields, exclude contacts, personal identifiers and addresses.
                    all_fields.update(rec)
                    vals={}
                    for k,v in rec.items():
                        nk=norm(k)
                        if any(a in nk for a in ('email','telefone','morada','contacto','identificacaofiscal','nif','representante','documentoidentificacao')):continue
                        if not isinstance(v,(str,int,float,bool,type(None))):
                            # Only corporate instituional names and company IDs in party objects.
                            if any(a in nk for a in ('adjudicante','adjudicatari','entidade','fornecedor')):
                                def corporate(x):
                                    if isinstance(x,str):
                                        if any(t in norm(x) for t in ('comissaodecoordenacaoedesenvolvimentoregional','ccdr','dstelecom')):return x
                                        return None
                                    if isinstance(x,list):return [z for q in x if (z:=corporate(q)) is not None]
                                    if isinstance(x,dict):
                                        name=next((str(a) for k,a in x.items() if isinstance(a,str) and any(t in norm(a) for t in ('comissaodecoordenacaoedesenvolvimentoregional','ccdr','dstelecom'))),None)
                                        if not name:return None
                                        return {k:a for k,a in x.items() if isinstance(a,(str,int)) and (a==name or norm(k) in ('nipc','nif','id','identificacao','numerocontribuinte') and str(a).isdigit())}
                                    return None
                                v2=corporate(v)
                                if v2:vals[k]=v2
                            continue
                        if any(a in nk for a in ('idcontrato','contratoid','idprocedimento','procedimentoid','anuncio','referencia','numerocontrato','ncontrato','nprocedimento','cpv','objeto','objecto','descricaocontrato','tipocontrato','tipoprocedimento','preco','valor','data','prazo','localexecucao','fundamentacao','link','url','estado','lote','adjudicante','adjudicatari','entidade','fornecedor','adjudicacao')):
                            if any(a in nk for a in ('adjudicatari','fornecedor')) and isinstance(v,str) and 'dstelecom' not in norm(v):continue
                            if any(a in nk for a in ('entidade','adjudicante')) and isinstance(v,str) and not any(a in norm(v) for a in ('comissaodecoordenacao','ccdr','dstelecom','517713233','517638754','517622610','517699044','517638827')):continue
                            vals[k]=v
                    rows.append({'source_record_ordinal':scanned,'match_basis':'EXACT_PROCEDURE_OR_ANNOUNCEMENT' if exact else 'TITLE_AND_CORPORATE_PARTIES','native_fields':vals})
        if not rows or len(rows)>80 or scanned<1000:raise RuntimeError('no_bounded_exact_contract_rows_'+str(len(rows))+'_scanned_'+str(scanned))
        ids=[]
        for q in rows:
            vals=q['native_fields']
            iid=next((str(v) for k,v in vals.items() if norm(k) in ('idcontrato','contratoid','idcontract','id') and v is not None),None)
            if iid:ids.append(iid)
        info.update({'state':'ACQUIRED_VALIDATED' if len(ids)==len(rows) and len(ids)==len(set(ids)) else 'ACQUIRED_PARTIAL_ID_QA','rows':len(rows),'unique_contract_ids':len(set(ids)),'contract_ids':ids,'source_records_scanned':scanned,'native_fields_seen':sorted(all_fields),'resource_id':r.get('id'),'resource_modified':r.get('last_modified'),'resource_title':r.get('title'),'source_url':u,'source_archive_sha256':sha,'source_archive_bytes':len(b),'archive_member':mem.filename,'license_metadata':j.get('license'),'execution_evidence':'Source fields preserved when present; not inferred actual network commissioning.'})
        # Store only relevant filtered native data.
        return [write_asset(w,'base-2026__conet-exact-contracts.jsonl',bytesjson(rows),u,'JSONL','source_native_filtered_contract_records',info),receipt(w,'base-conet',info,BASE)],info
    except Exception as e:
        info.update({'state':'HOLD','error':failure(e)})
        return [receipt(w,'base-conet',info,BASE)],info

def ted(w):
    info={'producer':'TED / Publications Office of the European Union','publication_id':'499781-2026','procedure':'CPI.AGRUP.2023.CONET','scope':'Official eForms contract award notice, native XML with lot results, tenders and settled-contract cross references; not BASE or network execution.'}
    try:
        b,u,_=public_get(TED,max_bytes=8_000_000);root=ET.fromstring(b)
        local=lambda x:x.tag.rsplit('}',1)[-1]
        txt=' '.join((x.text or '') for x in root.iter())
        if '499781-2026' not in txt or 'CPI.AGRUP.2023.CONET' not in txt:raise RuntimeError('notice_identity_mismatch')
        lots=[x for x in root.iter() if local(x)=='LotResult']
        contracts=[x for x in root.iter() if local(x)=='SettledContract']
        tenders=[x for x in root.iter() if local(x)=='LotTender']
        if not lots or not contracts or not tenders:raise RuntimeError('native_result_entities_missing')
        def flatten(x):
            return [{'element':local(q),'value':q.text.strip(),'attributes':dict(q.attrib)} for q in x.iter() if len(q)==0 and q.text and q.text.strip()]
        index={'lot_results':[flatten(x) for x in lots],'settled_contracts':[flatten(x) for x in contracts],'lot_tenders':[flatten(x) for x in tenders]}
        info.update({'state':'ACQUIRED_VALIDATED','lot_result_entities':len(lots),'settled_contract_entities':len(contracts),'lot_tender_entities':len(tenders),'source_url':u,'xml_sha256':hashlib.sha256(b).hexdigest(),'xml_bytes':len(b)})
        return [write_asset(w,'ted-499781-2026__award.xml',b,u,'XML','official_native_award_notice',info),write_asset(w,'ted-499781-2026__result-index.json',json.dumps(index,ensure_ascii=False,indent=2).encode(),u,'JSON','source_native_result_entity_index',info),receipt(w,'ted-awards',info,TED)],info
    except Exception as e:
        info.update({'state':'HOLD','error':failure(e)})
        return [receipt(w,'ted-awards',info,TED)],info

def mlab(w,geo):
    import pyarrow.parquet as pq
    info={'producer':'Measurement Lab','product_key':'measurementlab.net::ndt-monthly-stats','slice':geo,'country':'PT','scope':'Monthly NDT published precomputed aggregate summary tables; Portugal ISO subdivision/city labels retained exactly, not NUTS or municipal codes. No raw test rows, IP addresses, or inferred sample coverage. CC0. Latency/loss percentile labels inverted by producer; test counts not users. Never aggregate quantiles by averaging.'}
    rows=[];receipts=[];cols=set();months=[]
    try:
        manifest,_=get_json(MLAB,max_bytes=30_000_000);files=manifest['files']
        # Latest 12 producer-advertised months as of 22 Dec 2026; Oct 2026 is latest in portal.
        for year,month in [(2025,11),(2025,12)]+[(2026,k) for k in range(1,11)]:
            nxt=(year+1,1) if month==12 else (year,month+1)
            mo=f'{year:04d}-{month:02d}';start=f'{year:04d}{month:02d}01T000000Z';end=f'{nxt[0]:04d}{nxt[1]:02d}01T000000Z'
            for direction in ['downloads','uploads']:
                key=f'cache/v1/{start}/{end}/{direction}_by_country'+('' if geo=='country' else '_'+geo)+'/data.parquet'
                rr={'month':mo,'direction':direction,'manifest_key':key}
                try:
                    ent=files[key];url=ent['url']
                    if urlparse(url).hostname!='storage.googleapis.com':raise RuntimeError('unverified_bucket')
                    b,u,_=public_get(url,max_bytes=125_000_000)
                    if not b.startswith(b'PAR1') or not b.endswith(b'PAR1'):raise RuntimeError('parquet_signature')
                    table=pq.read_table(io.BytesIO(b),filters=[('country_code','=','PT')]);names=table.column_names
                    required={'country_code','sample_count',('download_p50' if direction=='downloads' else 'upload_p50')}
                    if geo!='country':required.add('subdivision1_iso_code')
                    if geo=='city':required.add('city')
                    if not required<=set(names) or any(re.search('(^|_)(ip|client_ip|uuid|test_id)(_|$)',s,re.I) for s in names):raise RuntimeError('schema_mismatch')
                    q=table.to_pylist()
                    if not q or any(r['country_code']!='PT' for r in q):raise RuntimeError('portugal_rows_missing')
                    keys=[tuple(str(r.get(k)) for k in ('country_code','subdivision1_iso_code','city')) for r in q]
                    if len(set(keys))!=len(keys):raise RuntimeError('duplicate_aggregate_key')
                    for r in q:
                        if not isinstance(r['sample_count'],(int,float)) or r['sample_count']<0:raise RuntimeError('invalid_sample_count')
                        for k,v in list(r.items()):
                            if isinstance(v,float) and not math.isfinite(v):r[k]=None
                    cols.update(names);srcsha=hashlib.sha256(b).hexdigest()
                    rows += [{'month':mo,'direction':direction,'geography_slice':geo,'source_sha256':srcsha,'source_url':u,'values':r} for r in q]
                    rr.update({'state':'ACQUIRED_VALIDATED','rows':len(q),'source_bytes':len(b),'source_sha256':srcsha,'source_url':u,'sample_count_sum':sum(r['sample_count'] for r in q)})
                except Exception as e:rr.update({'state':'HOLD','error':failure(e)})
                receipts.append(rr)
        if not rows:raise RuntimeError('no_valid_portugal_monthly_aggregates')
        info.update({'state':'ACQUIRED_VALIDATED' if all(x['state']=='ACQUIRED_VALIDATED' for x in receipts) else 'ACQUIRED_PARTIAL','rows':len(rows),'acquired_files':sum(x['state']=='ACQUIRED_VALIDATED' for x in receipts),'requested_files':len(receipts),'periods':sorted(set(q['month'] for q in rows)),'native_columns':sorted(cols),'source_manifest':MLAB,'file_profiles':receipts})
        return [write_asset(w,f'mlab-pt-{geo}__monthly-aggregates.jsonl.gz',gzip.compress(bytesjson(rows),mtime=0),MLAB,'JSONL.gz','source_native_filtered_aggregate_rows',info),receipt(w,'mlab-'+geo,info,MLAB)],info
    except Exception as e:
        info.update({'state':'HOLD','error':failure(e),'file_profiles':receipts})
        return [receipt(w,'mlab-'+geo,info,MLAB)],info

if __name__=='__main__':
    k=sys.argv[1]
    if k=='readback':copy_private_manifests()
    elif k=='base':preserve('continuation-base-exact',base)
    elif k=='ted':preserve('continuation-ted',ted)
    elif k in ('country','subdivision1','city'):preserve('continuation-mlab-'+k,lambda w:mlab(w,k))
    else:raise RuntimeError('unknown_batch')

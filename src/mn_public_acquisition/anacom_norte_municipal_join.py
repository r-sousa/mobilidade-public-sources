"""Join verified private ANACOM municipal products with existing 86-municipality Norte dimension.
No new producer observations, no extrapolation, no average of medians or midpoint estimation.
"""
import base64,csv,hashlib,io,json,os,unicodedata,re
from collections import Counter,defaultdict
from mn_public_acquisition.anacom_territorial_recovery import *
N_TAG="mn-preintake-digital-resistance-anacom-territorial-calibrated-netmede-faf3a771624cf5b870a7"
Q_TAG="mn-preintake-digital-resistance-anacom-territorial-calibrated-qos-30bb17fd03f51adf6c42"
DIM_PATH="statistics/derived/public-transport-service-inventory/20261216/municipality-inventory.csv"
DIM_BLOB="9186ea95701b3c85c305b438e00542b08ec01151"
DIM_PIN="bdac6451df2407bbe1fb2025022fb9254dfb4183"
def key(s):return ''.join(c for c in unicodedata.normalize('NFKD',str(s).lower().strip()) if not unicodedata.combining(c))
def loadcsv(read,name):return list(csv.DictReader(io.StringIO(read(name).decode('utf-8-sig'))))
def join(work):
    a=[];token=os.environ['MN_PRIVATE_SINK_TOKEN'];dd=req('GET',f'{API}/repos/{REPO}/contents/{DIM_PATH}?ref={DIM_PIN}',token).json()
    raw=base64.b64decode(dd['content'])
    if dd['sha']!=DIM_BLOB or hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest()!=DIM_BLOB:raise RuntimeError('dimension_blob_mismatch')
    dim=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))));by={key(x['municipality']):{'municipality':x['municipality'],'nuts3_code':x['nuts3_code'],'nuts3':x['nuts3']} for x in dim}
    if len(dim)!=86 or len(by)!=86 or len(set(x['nuts3_code'] for x in dim))!=8:raise RuntimeError('Norte_dimension_mismatch')
    info={'producer':'ANACOM','scope':'Private internal bounded territory joins using existing Norte municipality inventory. No imputed quantitative values or extrapolation.','dimension_path':DIM_PATH,'dimension_git_blob_sha':DIM_BLOB,'dimension_commit':DIM_PIN,'municipalities':86,'nuts3_count':8}
    nr,nb=oldrelease(N_TAG);qr,qb=oldrelease(Q_TAG)
    allrows=[];summary=[];unmatched=[];groups=defaultdict(Counter)
    for i in IDS:
        name=f'NETmede__{i}__recovered-display-bands.csv';rows=loadcsv(nr,name);idx=defaultdict(list)
        for r in rows:idx[key(r['municipality_source_label'])].append(r)
        metric=rows[0]['metric'] if rows else str(i)
        for k,d in by.items():
            src=idx.get(k,[]);vals={r['producer_display_band'] for r in src if r['status']=='TWO_RENDER_CONCORDANT' and r['producer_display_band']}
            if len(src)==1 and len(vals)==1:band=next(iter(vals));state='VERIFIED_RANGE'
            elif len(src)>1 and len(vals)==1 and all(r['status']=='TWO_RENDER_CONCORDANT' for r in src):band=next(iter(vals));state='VERIFIED_RANGE_IDENTICAL_DUPLICATE'
            else:band='';state='NO_SOURCE_MUNICIPAL_ROW' if not src else ('SOURCE_RANGE_UNRESOLVED' if not vals else 'AMBIGUOUS')
            allrows.append({**d,'layer_id':i,'metric':metric,'source_period':'2T2025','producer_display_band':band,'state':state,'source_municipality_label':src[0]['municipality_source_label'] if src else '','source_record_count':len(src)})
            groups[(d['nuts3_code'],d['nuts3'],i,metric)][band if band else state]+=1
    for (code,region,i,metric),c in sorted(groups.items()):
        for status,n in sorted(c.items()):
            summary.append({'nuts3_code':code,'nuts3':region,'layer_id':i,'metric':metric,'source_period':'2T2025','display_band_or_missingness':status,'municipalities_in_class':n,'municipalities_in_nuts3':sum(c.values()),'interpretation':'unweighted municipality counts; not population or test share'})
    yes=[r for r in allrows if r['state'].startswith('VERIFIED_RANGE')]
    info['netmede']={'norte_municipality_layer_rows':len(allrows),'verified_range_values':len(yes),'unresolved_or_absent_rows':len(allrows)-len(yes),'verified_municipality_labels':len(set(x['municipality'] for x in yes)),'per_layer':[{'layer_id':i,'range_values':sum(x['layer_id']==i for x in yes)} for i in IDS],'nuts3_band_count_rows':len(summary)}
    a.append(writecsv(work,'F308__norte-municipal-display-bands.csv',allrows,ROOT,'verified_source_display_range_join_norte_municipality_dimension',info['netmede']))
    a.append(writecsv(work,'F308__norte-nuts3-display-band-municipality-counts.csv',summary,ROOT,'derived_unweighted_municipality_distribution_by_display_band_not_population',{'rows':len(summary)}))
    qrows=[];outscope=Counter()
    for i in (60,51,47,48,56,55):
        for r in loadcsv(qr,f'qos__{i}__municipal-measurement-aggregates.csv'):
            d=by.get(key(r['municipality_source_label']))
            if not d:outscope[i]+=1;continue
            qrows.append({**d,**r})
    inventory=[]
    for r in loadcsv(qr,'qos__municipal-study-inventory.csv'):
        d=by.get(key(r['municipality_label']))
        if d:inventory.append({**d,**r})
    vc={r['municipality'] for r in qrows if r['controlled_service']=='voice'};dc={r['municipality'] for r in qrows if r['controlled_service']=='data'}
    info['qos']={'norte_aggregate_rows':len(qrows),'norte_distinct_measurement_municipalities':len(vc|dc),'norte_voice_municipalities':len(vc),'norte_data_municipalities':len(dc),'norte_study_inventory_rows':len(inventory),'norte_study_inventory_municipalities':len(set(x['municipality'] for x in inventory)),'norte_nuts3_measurement_coverage':sorted(set(r['nuts3_code'] for r in qrows)),'out_of_norte_aggregate_rows':dict(outscope),'qualification':'No NUTS III pooled mean or median, unequal campaign samples. Study inventory not a measurement count.'}
    a.append(writecsv(work,'F309__norte-controlled-qos-aggregates.csv',qrows,MON,'source_derived_controlled_study_aggregates_norte_nuts3_dimension_join',info['qos']))
    a.append(writecsv(work,'F309__norte-municipal-study-inventory.csv',inventory,MON,'producer_study_inventory_norte_nuts3_dimension_join_not_measures',{'rows':len(inventory)}))
    qcov=[]
    for k,d in by.items():
        subset=[r for r in qrows if r['municipality']==d['municipality']]
        qcov.append({**d,'has_voice_measurement_aggregate':str(d['municipality'] in vc).lower(),'has_data_measurement_aggregate':str(d['municipality'] in dc).lower(),'aggregate_rows':len(subset),'has_study_inventory':str(any(x['municipality']==d['municipality'] for x in inventory)).lower(),'interpretation':'absence in acquired public subset not absence of service or tests'})
    a.append(writecsv(work,'F309__norte-municipal-evidence-coverage.csv',qcov,MON,'derived_presence_of_measurement_evidence_not_service_coverage',{'rows':len(qcov)}))
    info['state']='VERIFIED_NORTE_NUTS3_TERRITORIAL_JOIN';a.append(receipt(work,'anacom-norte-territorial-join',info,ROOT));return a,info
if __name__=='__main__':
    result={}
    def f(work):
        a,i=join(work);sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-anacom-norte-territorial-join-'+sig[:20]
        return a,i
    preserve('anacom-norte-territorial-join',f);stage(result['tag'])

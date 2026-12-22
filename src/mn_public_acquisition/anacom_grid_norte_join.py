"""Strict Norte join of verified 4G/provisional 5G portrayal area shares."""
import base64,csv,hashlib,io,json,os,unicodedata
from collections import Counter,defaultdict
from mn_public_acquisition.anacom_territorial_recovery import *
from mn_public_acquisition.anacom_norte_municipal_join import key
GRID_TAG="mn-preintake-digital-resistance-anacom-territorial-portrayal-grid-c637b7b7c1cbb0e44256"
DIM_PATH="statistics/derived/public-transport-service-inventory/20261216/municipality-inventory.csv"
DIM_BLOB="9186ea95701b3c85c305b438e00542b08ec01151"
DIM_PIN="bf2be3a79662e4c80e7c07b4ace629a2a016f2ac"
def run(work):
    a=[];token=os.environ['MN_PRIVATE_SINK_TOKEN'];dd=req('GET',f'{API}/repos/{REPO}/contents/{DIM_PATH}?ref={DIM_PIN}',token).json();raw=base64.b64decode(dd['content'])
    if dd['sha']!=DIM_BLOB or hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest()!=DIM_BLOB:raise RuntimeError('dimension_blob_mismatch')
    d=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))));by={key(x['municipality']):{'municipality':x['municipality'],'nuts3_code':x['nuts3_code'],'nuts3':x['nuts3']} for x in d}
    if len(d)!=86 or len(by)!=86:raise RuntimeError('dimension_mismatch')
    read,_=oldrelease(GRID_TAG)
    rows=[];cl=[];profile=[];missing=[]
    for lid in (167,168,171,172,176,177,180,181,186,187):
        src=list(csv.DictReader(io.StringIO(read(f'coverage-grid__{lid}__municipal-portrayal-shares.csv').decode())))
        match=[{**by[key(x['municipality_source_label'])],**x} for x in src if key(x['municipality_source_label']) in by]
        classrows=[x for x in match if x['legend_class'] not in ['TRANSPARENT_UNCLASSIFIED','OTHER_UNCLASSIFIED']]
        concordant=[x for x in classrows if x['status']=='TWO_RESOLUTION_CONCORDANT']
        names={x['municipality'] for x in match};absent=[v['municipality'] for v in by.values() if v['municipality'] not in names]
        profile.append({'layer_id':lid,'municipalities':len(names),'class_rows':len(classrows),'concordant':len(concordant),'all_rows':len(match),'missing_municipalities':absent,'classes':sorted(set(x['legend_class'] for x in classrows))})
        rows.extend(match);cl.extend(concordant)
        for k in absent:missing.append({'layer_id':lid,'municipality':k,'state':'NO_ACQUIRED_MUNICIPAL_PORTRAYAL_ROW'})
    info={'producer':'ANACOM','source_period':'2026Q3','dimension_path':DIM_PATH,'dimension_git_blob_sha':DIM_BLOB,'dimension_pin':DIM_PIN,'scope':'Strict Norte dimension match, 86 expected municipalities. Published display class fractions, not exact raster or population coverage; no imputation of non-calibrated classes.','layers':profile,'municipalities':len(set(x['municipality'] for x in rows)),'nuts3_count':len(set(x['nuts3_code'] for x in rows)),'rows':len(rows),'class_rows':sum(x['class_rows'] for x in profile),'concordant_class_rows':len(cl),'unclassified_diagnostic_rows':len(rows)-sum(x['class_rows'] for x in profile),'missing_municipality_layer_rows':len(missing),'state':'VERIFIED_NORTE_COVERAGE_PORTRAYAL_JOIN'}
    a.append(writecsv(work,'F311__norte-municipal-4g-5g-portrayal-shares.csv',rows,COV,'source_portrayal_area_share_norte_municipality_nuts3_join',info))
    if missing:a.append(writecsv(work,'F311__norte-missing-municipal-layer-rows.csv',missing,COV,'explicit_missing_data_not_no_coverage',{'rows':len(missing)}))
    a.append(receipt(work,'anacom-norte-mobile-portrayal-join',info,COV));return a,info
if __name__=='__main__':
    result={}
    def f(work):
        a,i=run(work);sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-anacom-grid-norte-join-'+sig[:20]
        return a,i
    preserve('anacom-grid-norte-join',f);stage(result['tag'])

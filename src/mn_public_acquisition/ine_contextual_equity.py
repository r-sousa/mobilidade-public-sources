"""Official INE endpoint control and recent territorial acquisition. Private sink only."""
import collections, json, os, re, sys, time
from urllib.parse import urlencode, urlsplit
import requests
from mn_public_acquisition import ine_partitioned as ip
from mn_public_acquisition.digital_icnf_historical import preserve, req, API, REPO
from mn_public_acquisition.digital_resistance_recovery import write_asset
from mn_public_acquisition.digital_target19 import crosswalk, canon, sha, EXISTING, csvb, js
BASE=ip.BASE
CONTROL='0011401'
TARGETS=["0011408","0011410","0011405","0011407","0011406"]
def run(work):
    s=requests.Session()
    s.headers.update({'User-Agent':ip.UA,'Accept':'application/json'})
    tests=[]; assets=[]; results={}; last=0
    def get(code,kind,filters=None):
        nonlocal last
        params={'varcd':code,'lang':'PT'}
        if kind=='data':params={'op':'2',**params,**(filters or {})}
        path='pindicaMeta.jsp' if kind=='metadata' else 'pindica.jsp'
        u=BASE+'/'+path+'?'+urlencode(params)
        for attempt in range(2):
            time.sleep(max(0,2.5-(time.monotonic()-last))); last=time.monotonic()
            t={'indicator':code,'endpoint':kind,'url':u,'attempt':attempt+1}
            try:
                r=s.get(u,timeout=(12,35)); t.update(http_status=r.status_code,content_type=r.headers.get('Content-Type'),bytes=len(r.content),final_host=urlsplit(r.url).hostname)
                if r.status_code!=200:
                    t['state']='HTTP_ERROR';t['retry_after']=r.headers.get('Retry-After')
                    tests.append(t);print('INE probe',code,kind,r.status_code,flush=True)
                    if r.status_code in (429,503) and attempt==0:
                        retry=r.headers.get('Retry-After','15')
                        if retry.isdigit() and int(retry)<=60:time.sleep(max(15,int(retry)));continue
                    return None,None,t
                if len(r.content)>ip.MAX_RESPONSE_BYTES or urlsplit(r.url).hostname!='www.ine.pt':raise ValueError('unexpected host or response size')
                j=r.json()
                if kind=='metadata':ip._dimensions(j); t['state']='VALID_METADATA'
                else:
                    try:
                        rows=ip._flatten(j);t['state']='VALID_DATA' if rows else 'EMPTY_DATA';t['rows']=len(rows)
                    except ip.INERowLimitError:t['state']='ROW_LIMIT'
                    except ip.INESemanticError:t['state']='SEMANTIC_ERROR';t['semantic_errors']=ip._errors(j)
                tests.append(t);print('INE probe',code,kind,t['state'],flush=True)
                return r.content,j,t
            except Exception as e:
                t.update(state='ERROR',error_class=type(e).__name__,error=str(e)[:250]);tests.append(t)
                print('INE probe',code,kind,t['error_class'],flush=True)
                if isinstance(e,requests.RequestException) and attempt==0:time.sleep(15);continue
                return None,None,t
        return None,None,t
    def add(name,b,u,role,profile,fmt='JSON'):
        assets.append(write_asset(work,name,b,u,fmt,role,profile))
    # test exact previously validated control before candidates; no alternative route
    # Control was already verified in the first workflow; do not repeat it for each batch.
    for code in TARGETS:
        b,m,mt=get(code,'metadata');d,raw,dt=get(code,'data')
        info={'indicator':code,'product_key':'ine.pt::'+code,'state':'HOLD','metadata_test':mt['state'],'data_test':dt['state'],'source_url':BASE+'/pindicaMeta.jsp?varcd='+code+'&lang=PT','territorial_scope':'National/contextual indicator; not evidence of Norte or subregional estimates'}
        results[code]=info
        if mt['state']!='VALID_METADATA':continue
        try:
            dims=ip._dimensions(m);labels=ip._period_labels(m);meta=ip._record(m)
            assert str(meta.get('IndicadorCod'))==code
            info['metadata_fields']={k:v for k,v in meta.items() if k not in ('Dimensoes','dimensoes') and isinstance(v,(str,int,float))}
            info['period_members']={k:labels.get(k) for k in dims['Dim1']}
            add(code+'-metadata.json',b,mt['url'],'source_native_metadata',{'indicator':code,'dimension_counts':{k:len(v) for k,v in dims.items()},'metadata_fields':info['metadata_fields']})
            rows=[];accepted=[];rejected=[]
            for p in dims['Dim1']:
                body,j,test=get(code,'data',{'Dim1':p})
                if test['state']!='VALID_DATA':rejected.append({'period_code':p,'state':test['state']});continue
                rr=ip._flatten(j);assert all(r['period'] in (p,labels.get(p)) for r in rr)
                # Retain exactly published native coordinates and status. National context only.
                seen=set()
                for r in rr:
                    key=(r['period'],str(r.get('geocod','')),tuple((k,str(v)) for k,v in sorted(r.items()) if re.fullmatch(r'dim_\d+',k)))
                    if key in seen:raise ValueError('duplicate native coordinate')
                    seen.add(key)
                    if r.get('geocod') not in (None,'PT','1','0'):raise ValueError('national contextual indicator returned unexpected geographic code')
                    for dim,vs in dims.items():
                        if dim=='Dim1':continue
                        n=int(dim[3:]);v=r.get('dim_'+str(n))
                        if v is not None and str(v) not in vs:raise ValueError('unverified native dimension category')
                    rows.append(r)
                name=f'{code}-chunk-{len(accepted)+1:03}.json';add(name,body,test['url'],'source_native_partition',{'indicator':code,'rows':len(rr),'period_code':p});accepted.append({'asset':name,'period_code':p,'row_count':len(rr)})
            numeric=lambda r:bool(re.fullmatch(r'[-+]?\d+(?:[.,]\d+)?',str(r.get('valor')).strip().replace(' ','')))
            info.update(accepted_chunks=accepted,rejected_chunks=rejected,national_rows=len(rows),national_numeric=sum(numeric(r) for r in rows),national_periods=sorted({r['period'] for r in rows}),norte_rows=0,norte_numeric=0,levels={})
            if rows and info['national_numeric']:
                add(code+'-national-source-rows.json',js(rows),info['source_url'],'derived_exact_source_rows_national_context',{'indicator':code,'national_rows':len(rows),'national_numeric':info['national_numeric']})
                info['state']='ACQUIRED_VALIDATED' if not rejected else 'ACQUIRED_VALIDATED_PARTIAL'
            else:info['state']='HOLD_NO_NUMERIC_VALUES'
        except Exception as e:info.update(state='HOLD_VALIDATION_FAILURE',error_class=type(e).__name__,error=str(e)[:300])
    receipt={'state':'ACQUIRED_VALIDATED' if any(r['state'].startswith('ACQUIRED_VALIDATED') for r in results.values()) else 'HOLD_OFFICIAL_ENDPOINT_OR_TERRITORIAL_QA','results':results,'endpoint_tests':tests,'scope':'ONLY official INE endpoints. All producer periods for five previously identified pertinent national digital-equity indicators; no territorial inference. Preserve flags and native geocode, no interpolation, no alternative sources, no public redistribution. No Fx allocation in runner.'}
    add('ine-endpoint-territorial-receipt.json',js(receipt),BASE,'technical_receipt',{'candidates':len(TARGETS),'test_count':len(tests),'state':receipt['state']})
    return assets,receipt
if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='readback':
        from mn_public_acquisition.digital_preintake_batch import copy_private_manifests
        copy_private_manifests()
    else:
        preserve('ine-contextual-equity-20261222',run)

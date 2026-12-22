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
GROUPS={"priority":["0013424","0013135","0013140","0012611","0012612"],"regional1":["0013825","0013910","0013911","0013821","0013818","0013824","0013817"],"regional2":["0013820","0013819","0013827","0013826","0014598","0013822","0013823"]}
TARGETS=GROUPS.get(sys.argv[1] if len(sys.argv)>1 else '',[])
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
    cross=None
    def cw():
        nonlocal cross
        if cross is None:
            i,h=EXISTING['crosswalk.xlsx']; b=req('GET',f'{API}/repos/{REPO}/releases/assets/{i}',os.environ['MN_PRIVATE_SINK_TOKEN'],headers={'Accept':'application/octet-stream'}).content
            assert sha(b)==h;cross=crosswalk(b)
        return cross
    for code in TARGETS:
        b,m,mt=get(code,'metadata');d,raw,dt=get(code,'data')
        info={'indicator':code,'product_key':'ine.pt::'+code,'state':'HOLD','metadata_test':mt['state'],'data_test':dt['state'],'source_url':BASE+'/pindicaMeta.jsp?varcd='+code+'&lang=PT'}
        results[code]=info
        if mt['state']!='VALID_METADATA':continue
        try:
            dims=ip._dimensions(m);labels=ip._period_labels(m); member=ip._member_label_map(m)
            meta=ip._record(m); info['metadata_fields']={k:v for k,v in meta.items() if k not in ('Dimensoes','dimensoes') and isinstance(v,(str,int,float))}
            info['period_members']={k:labels.get(k) for k in dims['Dim1']}
            # Years from exact producer members, not update dates; preserve 2024+.
            recent=[k for k in dims['Dim1'] if any(2024<=int(y)<=2026 for y in re.findall(r'(?:19|20)\d{2}',k+' '+labels.get(k,'')))]
            periods=[k for k in dims['Dim1'] if k not in recent]
            info['recent_period_codes']=recent
            info['historical_period_codes']=periods

            geo=ip._dimension_items(m,2); info['geography_members']=len(geo)
            # Metadata level + exact producer labels against the verified national crosswalk.
            mm=cw(); nn={k:v for k,v in mm.items() if v['nuts2']=='PT11'}
            nuts={canon(v['nuts3_name']):v['nuts3'] for v in nn.values()}
            municipios={canon(v['name']):v for v in nn.values()}
            # Classify a geography level only after comparing its members to the national municipality and NUTS III universes.
            national_municipal_labels={canon(v['name']) for v in mm.values()}
            national_nuts3_labels={canon(v['nuts3_name']) for v in mm.values()}
            level_labels=collections.defaultdict(set)
            for k,v in geo.items():
                label=str(v.get('categ_dsg') or v.get('Designacao') or v.get('Descricao') or '')
                level_labels[str(v.get('categ_nivel',''))].add(canon(label))
            municipality_levels={l for l,ls in level_labels.items() if len(ls & national_municipal_labels)>=290}
            nuts3_levels={l for l,ls in level_labels.items() if len(ls & national_nuts3_labels)>=20 and len(ls)<=40}
            info['metadata_level_diagnostics']={l:{'unique_labels':len(ls),'municipality_label_matches':len(ls & national_municipal_labels),'nuts3_label_matches':len(ls & national_nuts3_labels)} for l,ls in level_labels.items()}
            gl={}
            for k,v in geo.items():
                label=str(v.get('categ_dsg') or v.get('Designacao') or v.get('Descricao') or '')
                norm=canon(label); level=str(v.get('categ_nivel',''))
                # INE native code can include geographic hierarchy prefix; label is authoritative
                # only if unambiguous in exact Norte crosswalk and metadata hierarchy.
                if norm in municipios and (level in municipality_levels or k[-4:]==municipios[norm]['dico']):
                    v2=municipios[norm];gl[k]={'level':'municipality','norte_code':v2['dico'],'nuts3_2024_context':v2['nuts3'],'label':label,'native_level':level}
                elif norm in nuts and (level in nuts3_levels or k.upper().removeprefix('PT')==nuts[norm].removeprefix('PT')):gl[k]={'level':'NUTS3','norte_code':nuts[norm],'label':label,'native_level':level}
                elif norm=='norte':gl[k]={'level':'NUTS2','norte_code':'PT11','label':label,'native_level':level}
            info['metadata_norte_level_counts']=dict(collections.Counter(v['level'] for v in gl.values()))
            info['geography_metadata_sample']=[{'code':k,**v} for k,v in list(geo.items())[:12]]
            info['native_geography_vintage']='Refer to original indicator metadata; NUTS2024 crosswalk labels are context, not reclassification or time-series harmonization.'
            add(code+'-metadata.json',b,mt['url'],'source_native_metadata',{'indicator':code,'dimension_counts':{k:len(v) for k,v in dims.items()},'metadata_fields':info['metadata_fields'],'geography_members':len(geo)})
            if not recent:info['state']='HOLD_ONLY_HISTORICAL';continue
            if not periods:info['state']='NO_ADDITIONAL_PERIODS';continue
            if not gl:info['state']='HOLD_NO_VALIDATED_NORTE_GEOGRAPHY';continue
            # Query one recent period at a time; split only on documented row limit; all native dimensions retained.
            sel={**dims,'Dim1':periods}
            plan=ip._plan(code,sel,full_dimensions=dims,max_cells=10000)
            pending=list(plan); rawrows=[]; accepted=[]; rejected=[]; guard=0
            while pending and guard<60:
                guard+=1; q=pending.pop(0)
                url=ip._request_url(code,q,dims,explicit=False)
                from urllib.parse import parse_qs
                f={k:v[0] for k,v in parse_qs(urlsplit(url).query).items() if k.startswith('Dim')}
                body,j,test=get(code,'data',f)
                if test['state']=='ROW_LIMIT':
                    if any(len(v)>1 for v in q.values()):pending=ip._split(q)+pending;continue
                if test['state']!='VALID_DATA':
                    rejected.append({'selection':q,'state':test['state']});continue
                rr=ip._flatten(j)
                try:rr,observed=ip._validate_rows(rr,q,labels,member)
                except ip.INESemanticError as e:
                    rejected.append({'selection':q,'state':'SEMANTIC_FILTER_VALIDATION_FAILED','error':str(e)[:300]});continue
                k=len(accepted)+1;name=f'{code}-chunk-{k:03}.json'
                add(name,body,test['url'],'source_native_partition',{'indicator':code,'rows':len(rr),'selection_periods':q['Dim1'],'observed_geography_count':len(observed.get('Dim2',[]))})
                accepted.append({'asset':name,'selection':q,'observed':observed,'rows':len(rr)})
                for row in rr:
                    try:gc=ip._coordinate(row,'Dim2',labels,q['Dim2'],member)
                    except ip.INESemanticError:continue
                    if gc in gl:rawrows.append({'indicator':code,'native_geocode':gc,**gl[gc],'producer_period':row['period'],'producer_value':row.get('valor'),'status':row.get('sinal_conv'),'row':row})
            # Duplicated native coordinates cannot be silently merged.
            seen={}; conflicts=0
            for r in rawrows:
                row=r['row']; key=(r['producer_period'],r['native_geocode'],tuple((k,str(v)) for k,v in sorted(row.items()) if re.fullmatch(r'dim_\d+',k)))
                if key in seen and seen[key]!=r:conflicts+=1
                seen[key]=r
            if conflicts:raise RuntimeError('conflicting duplicate coordinates')
            rr=list(seen.values()); numeric=lambda r:bool(re.fullmatch(r'[-+]?\d+(?:[.,]\d+)?',str(r['producer_value']).strip().replace(' ','')))
            lev={}
            for l in ['municipality','NUTS3','NUTS2']:
                rows=[r for r in rr if r['level']==l];lev[l]={'rows':len(rows),'numeric':sum(numeric(r) for r in rows),'native_codes':sorted({r['native_geocode'] for r in rows}),'norte_codes':sorted({r['norte_code'] for r in rows}),'periods':sorted({r['producer_period'] for r in rows}),'by_period':{p:{'rows':sum(r['producer_period']==p for r in rows),'numeric':sum(r['producer_period']==p and numeric(r) for r in rows),'geographies':len({r['norte_code'] for r in rows if r['producer_period']==p})} for p in sorted({r['producer_period'] for r in rows})}}
            info.update(levels=lev,accepted_chunks=accepted,rejected_chunks=rejected,unattempted_chunks=len(pending),norte_rows=len(rr),norte_numeric=sum(numeric(r) for r in rr))
            if rr and info['norte_numeric']:
                add(code+'-norte-source-rows.json',js(rr),info['source_url'],'derived_exact_source_rows_with_territorial_labels',{'indicator':code,'norte_rows':len(rr),'levels':lev})
                flat=[{k:v for k,v in r.items() if k!='row'}|{'native_observation_json':json.dumps(r['row'],ensure_ascii=False)} for r in rr]
                cols=list(dict.fromkeys(k for r in flat for k in r));flat=[{k:r.get(k) for k in cols} for r in flat]
                add(code+'-norte-source-rows.csv',csvb(flat),info['source_url'],'derived_exact_source_rows_with_territorial_labels',{'indicator':code,'norte_rows':len(rr)},'CSV')
                info['state']='ACQUIRED_VALIDATED' if not rejected and not pending and all(all(set(a['observed'].get(k,[]))==set(v) for k,v in a['selection'].items()) for a in accepted) else 'ACQUIRED_VALIDATED_PARTIAL'
            else:info['state']='HOLD_NO_HISTORICAL_NORTE_NUMERIC_VALUES'
        except Exception as e:info.update(state='HOLD_VALIDATION_FAILURE',error_class=type(e).__name__,error=str(e)[:300])
    receipt={'state':'ACQUIRED_VALIDATED' if any(r['state'].startswith('ACQUIRED_VALIDATED') for r in results.values()) else 'HOLD_OFFICIAL_ENDPOINT_OR_TERRITORIAL_QA','results':results,'endpoint_tests':tests,'scope':'ONLY official INE endpoints. Earlier reference periods in series with verified 2024–2026 observations; no historical-only products. Preserve flags and native geocode, no interpolation, no alternative sources, no public redistribution. No Fx allocation in runner.'}
    add('ine-endpoint-territorial-receipt.json',js(receipt),BASE,'technical_receipt',{'candidates':len(TARGETS),'test_count':len(tests),'state':receipt['state']})
    return assets,receipt
if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='readback':
        from mn_public_acquisition.digital_preintake_batch import copy_private_manifests
        copy_private_manifests()
    else:
        if not TARGETS:raise SystemExit('Unknown territorial group')
        preserve('ine-history-'+sys.argv[1]+'-20261222',run)

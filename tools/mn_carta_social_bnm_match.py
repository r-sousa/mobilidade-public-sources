#!/usr/bin/env python3
"""Independent Carta Social facility-address QA using an INE-derived secondary address conversion.
Original INE reference date is not verified: no replacement or accessibility admission.
Only institutional candidate matches persisted; never publish the residential address index.
"""
import csv,collections,hashlib,io,json,math,os,pathlib,re,subprocess,unicodedata,urllib.request,zipfile,difflib,functools
from shapely import make_valid
from shapely.geometry import shape,Point
from shapely.strtree import STRtree
from pyproj import Transformer
R='r-sousa/EU-transp-weekly';BR='mobilidade-norte-recovery-20260919';RUN=os.environ['GITHUB_RUN_ID']
P=pathlib.Path('bnm-match');P.mkdir(exist_ok=True)
URL='https://data.openaddresses.io/cache/uploads/jeffdefacto/2026-02-23-921i3/pt_addresses.csv.zip'
def gh(*a):return subprocess.check_output(['gh',*a])
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def js(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def norm(s):
    s=''.join(c for c in unicodedata.normalize('NFKD',str(s or '')) if not unicodedata.combining(c)).lower()
    return ' '.join(re.findall(r'[a-z0-9]+',s))
prefix={'r':'rua','av':'avenida','avd':'avenida','trv':'travessa','trav':'travessa','tv':'travessa','lg':'largo','lgo':'largo','lug':'lugar','estr':'estrada','est':'estrada','pct':'praceta','prc':'praca','bc':'beco','al':'alameda','cam':'caminho','c':'caminho','arrm':'arruamento','acss':'acesso','qta':'quinta','urb':'urbanizacao'}
def street(s):
    a=norm(s).split()
    if a:a[0]=prefix.get(a[0],a[0])
    return ' '.join(a)
# Conservative normalisation of abbreviations; fuzzy results never admitted automatically.
titles={'dr':'doutor','dra':'doutora','prof':'professor','profa':'professora','eng':'engenheiro','sta':'santa','sto':'santo','s':'sao','nsa':'nossa','sr':'senhor','sra':'senhora','gen':'general','cap':'capitao','cel':'coronel','alm':'almirante','pe':'padre','pres':'presidente','cmte':'comandante','com':'comandante'}
articles={'de','do','da','dos','das','e'}
roadtypes={'rua','avenida','travessa','largo','lugar','estrada','praceta','praca','beco','alameda','caminho','arruamento','acesso','quinta','urbanizacao'}
def core(s):
    a=street(s).split()
    if a and a[0] in roadtypes:a=a[1:]
    return ' '.join(titles.get(w,w) for w in a if w not in articles)
@functools.lru_cache(maxsize=16384)
def score(a,b):
    a,b=core(a),core(b)
    if not a or not b:return 0
    if a==b:return 100
    if min(len(a),len(b))<5:return 0
    normal=difflib.SequenceMatcher(None,a,b).ratio()
    ordered=difflib.SequenceMatcher(None,' '.join(sorted(a.split())),' '.join(sorted(b.split()))).ratio()
    return round(100*max(normal,ordered),2)
def house(s):return ''.join(re.findall(r'[a-z0-9]+',norm(s)))
def postal(s):
    r=re.search(r'(?<!\d)(\d{4})[- ]?(\d{3})(?!\d)',str(s or ''))
    return '-'.join(r.groups()) if r else ''
def parse_addr(m,p):
    m=str(m or '').strip();pc=postal(p) or postal(m)
    if pc:m=re.sub(r'(?<!\d)'+pc[:4]+r'[- ]?'+pc[5:]+r'(?!\d).*$', '',m).strip(' ,;-')
    # Explicit door number has priority. Otherwise trailing number only, no ambiguous road number.
    if re.search(r'\b(?:s\s*/\s*n|sem número|sem numero)\b',m,re.I):return street(re.split(r'\b(?:s\s*/\s*n|sem número|sem numero)\b',m,flags=re.I)[0]),'',pc,'NO_DOOR_NUMBER'
    ma=re.search(r'(?i)\b(?:n\s*\.?\s*[º°o]\.?|número|numero|nr\.?)\s*([0-9]+\s*[a-z]?)\b',m)
    if ma:return street(m[:ma.start()]),house(ma.group(1)),pc,'EXPLICIT_NUMBER'
    ma=re.search(r'[, ]+([0-9]+\s*[A-Za-z]?)\s*$',m)
    if ma and len(street(m[:ma.start()]).split())>=2:
        return street(m[:ma.start()]),house(ma.group(1)),pc,'TRAILING_NUMBER'
    return street(m),'',pc,'NO_DOOR_NUMBER'
z=P/'carta.zip';gh('release','download','mn-carta-social-candidate-50543487957','--repo',R,'--pattern','MN-CARTA-SOCIAL-CHECKPOINT.zip','--output',str(z))
assert sha(z)=='b4d6654363a6e3bb0d581ff6fd4d8f6449a5f0648a61c82096493b58b0f4a890'
with zipfile.ZipFile(z) as f:d={n:json.loads(f.read(n+'.json')) for n in ('membership','detail','markers')}
members=collections.defaultdict(list)
for r in d['membership']:members[r['equipment_id']].append(r)
detail={r['equipment_id']:r for r in d['detail']};mark={r['equipment_id']:r for r in d['markers']}
assert len(members)==1889
# Completed additive address recovery required. No interim snapshots admitted.
rfile=P/'retry.zip'
gh('release','download','mn-carta-social-address-recovery-50574069045','--repo',R,'--pattern','MN-CARTA-SOCIAL-ADDRESS-RECOVERY.zip','--output',str(rfile))
retry_sha=sha(rfile)
with zipfile.ZipFile(rfile) as f:
    retry={r['equipment_id']:r for r in json.loads(f.read('detail-retry.json'))}
assert len(retry)==352 and all(r.get('fields',{}).get('Morada') for r in retry.values()),'Final recovery checkpoint not complete'
print('Confirmed final address recovery',len(retry),retry_sha,flush=True)
# Exact official municipality polygons, not OSM nor approximate centroid.
caop=P/'caop.geojson';gh('release','download','mn-src-f66-739d9b5aa830c8e6d9d8','--repo',R,'--pattern','features.geojson','--output',str(caop))
assert sha(caop)=='892c5d7ea10d5d488c21223f74e6b98377d52ae4c6255baca21673e6b0064d38'
mm=json.loads(pathlib.Path(__file__).with_name('mn_carta_norte_municipalities.json').read_text())
muns={str(m['municipality_code']) for m in mm};geom=[];codes=[]
for f in json.loads(caop.read_bytes())['features']:
    c=str(f['properties']['dico']).zfill(4)
    if c in muns:geom.append(make_valid(shape(f['geometry'])));codes.append(c)
assert len(set(codes))==86
tree=STRtree(geom);tr=Transformer.from_crs(4326,3763,always_xy=True)
def municipality(lon,lat):
    ix=tree.query(Point(lon,lat),predicate='covered_by')
    return {codes[int(i)] for i in ix}
targets={};bykey=collections.defaultdict(list);bypostalstreet=collections.defaultdict(list);postcode_targets=collections.defaultdict(list);bypostalhouse=collections.defaultdict(list)
for k,ml in members.items():
    old=detail[k];rr=retry.get(k,{}); fs=rr.get('fields',{}) if rr.get('fields',{}).get('Morada') else old.get('fields',{})
    adj=bool(rr.get('fields',{}).get('Morada'))
    st,num,pc,ps=parse_addr(fs.get('Morada',''),fs.get('Código Postal',''))
    m=mark.get(k,{})
    t=dict(equipment_id=k,name=ml[0]['name'],location_label=ml[0]['location_label'],declared_municipality_codes=sorted({x['municipality_code'] for x in ml}),carta_address=fs.get('Morada',''),carta_postcode_raw=fs.get('Código Postal',''),address_source='CARTA_SOCIAL_TEXT_RETRY' if adj else 'CARTA_SOCIAL_ORIGINAL',normalized_street=st,door_number=num,postcode7=pc,address_parse=ps,official_marker_latitude=m.get('latitude'),official_marker_longitude=m.get('longitude'))
    targets[k]=t
    if st and num:bykey[st,num].append(k)
    if pc and st:bypostalstreet[pc,st].append(k)
    if pc and num and st:bypostalhouse[pc,num].append(k)
    if pc:postcode_targets[pc].append(k)
assert sum(bool(t['carta_address']) for t in targets.values())==1889
print('Institution targets',len(targets),'parsed addresses',sum(bool(t['carta_address']) for t in targets.values()),'street-door keys',len(bykey),flush=True)
# Public secondary conversion of official INE BNM, not OpenStreetMap. Download once, stream data,
# persist only matched institutional candidates and aggregate schema/quality evidence.
src=P/'bnm-conversion.zip'
req=urllib.request.Request(URL,headers={'User-Agent':'MobilidadeNorte institutional address concordance research','Accept':'application/zip'})
with urllib.request.urlopen(req,timeout=60) as f,src.open('wb') as o:
    headers={k:f.headers.get(k) for k in ('Content-Length','Last-Modified','ETag','Content-Type')}
    assert f.status==200
    while True:
        b=f.read(1024*1024)
        if not b:break
        o.write(b)
assert src.stat().st_size==132922468,src.stat().st_size
sourcehash=sha(src);assert sourcehash=='6fe01d52f3bff30979b66c8b3013f108b262c0473cf562940c5571f3fc65f743';print('Secondary conversion verified size',src.stat().st_size,sourcehash,flush=True)
exact=collections.defaultdict(set);conflict=collections.defaultdict(set);street_hits=collections.Counter();postcode_hits=collections.Counter();scanned=0;bad=0;source_fields=[];fuzzy=collections.defaultdict(dict)
with zipfile.ZipFile(src) as f:
    files=[n for n in f.namelist() if n.rsplit('/',1)[-1]=='pt_addresses.csv' and not n.startswith('__MACOSX/')];assert len(files)==1,files
    with f.open(files[0]) as p:
        reader=csv.DictReader(io.TextIOWrapper(p,encoding='utf-8-sig',newline=''));source_fields=reader.fieldnames
        fieldmap={k.lower():k for k in source_fields};assert {'street','house','postcode','lat','lon'}<=set(fieldmap),source_fields
        for row in reader:
            scanned+=1
            pc=postal(row[fieldmap['postcode']]); st=street(row[fieldmap['street']]);num=house(row[fieldmap['house']])
            if pc in postcode_targets:
                for k in postcode_targets[pc]:postcode_hits[k]+=1
            for k in bypostalstreet.get((pc,st),[]):street_hits[k]+=1
            hits=bykey.get((st,num),())
            fzh=[(k,score(targets[k]['normalized_street'],st)) for k in bypostalhouse.get((pc,num),()) if st!=targets[k]['normalized_street']]
            fzh=[(k,v) for k,v in fzh if v>=65]
            if not hits and not fzh:continue
            try:
                lon=float(row[fieldmap['lon']]);lat=float(row[fieldmap['lat']])
                if not (-10<=lon<=-6 and 36<=lat<=43):bad+=1;continue
            except (ValueError,TypeError):bad+=1;continue
            mos=municipality(lon,lat)
            if not mos:continue
            city=row.get(fieldmap.get('city',''),'')
            for k in hits:
                t=targets[k]
                if not mos.intersection(t['declared_municipality_codes']):continue
                q=(round(lon,7),round(lat,7),pc,city)
                if t['postcode7'] and pc!=t['postcode7']:
                    if len(conflict[k])<200:conflict[k].add(q)
                else:
                    if len(exact[k])<200:exact[k].add(q)
            for k,v in fzh:
                t=targets[k]
                if not mos.intersection(t['declared_municipality_codes']):continue
                q=(round(lon,7),round(lat,7),pc,city)
                x=fuzzy[k].setdefault(st,[v,set()])
                if len(x[1])<200:x[1].add(q)
print('Address conversion rows scanned',scanned,'exact street/door candidates',len(exact),flush=True)
output=[]
def distance(a,b):
    x,y=tr.transform(*a);u,v=tr.transform(*b);return math.hypot(x-u,y-v)
for k,t in targets.items():
    q=sorted(exact[k]);xy=sorted({(a[0],a[1]) for a in q});t.update(qualified_candidate_points=len(xy),postcode_mismatch_candidate_points=len({(c[0],c[1]) for c in conflict[k]}),postcode_street_source_rows=street_hits[k],postcode_source_rows=postcode_hits[k],coordinate_replacement_authorized=False)
    if not t['carta_address']:status='NO_OFFICIAL_ADDRESS'
    elif not t['door_number']:status='STREET_OR_POSTCODE_ONLY' if street_hits[k] or postcode_hits[k] else 'NO_NUMBER_UNMATCHED'
    elif not xy:
        status='POSTCODE_CONFLICT' if conflict[k] else 'EXACT_STREET_DOOR_NO_MATCH'
        ranked=sorted(fuzzy[k].items(),key=lambda x:(-x[1][0],x[0]))
        if ranked:
            top,(v,qq)=ranked[0]
            nxt=next((x[1][0] for x in ranked[1:] if core(x[0])!=core(top)),0)
            t.update(fuzzy_best_street=top,fuzzy_street_score=v,fuzzy_distinct_runnerup_score=nxt)
            # Merge only aliases with identical normalised substantive street name.
            qq=set(qq)
            for ss,(sv,sq) in ranked[1:]:
                if core(ss)==core(top):qq.update(sq)
            fxy=sorted({(x[0],x[1]) for x in qq})
            if len(fxy)>100 or not fxy:
                status='FUZZY_STREET_AMBIGUOUS'
            else:
                span=max((distance(a,b) for a in fxy for b in fxy),default=0)
                t.update(fuzzy_candidate_points=len(fxy),fuzzy_candidate_cluster_span_m=round(span,2))
                if v>=85 and v-nxt>=8 and span<=25:
                    c=min(fxy,key=lambda a:sum(distance(a,b) for b in fxy));status='FUZZY_STREET_ADDRESS_POINT_CANDIDATE'
                    t.update(candidate_longitude=c[0],candidate_latitude=c[1],candidate_city_labels=sorted({a[3] for a in qq}),candidate_source='INE_BNM_SECONDARY_CONVERSION_POSTCODE_DOOR_MUNICIPALITY_EXACT_STREET_FUZZY_REFERENCE_DATE_UNVERIFIED')
                    if t['official_marker_longitude'] is not None and t['official_marker_latitude'] is not None:
                        dist=distance((float(t['official_marker_longitude']),float(t['official_marker_latitude'])),c);t['distance_to_official_marker_m']=round(dist,2)
                        t['marker_concordance']='WITHIN_100M' if dist<=100 else '100_TO_1000M_REVIEW' if dist<=1000 else 'OVER_1KM_CONFLICT'
                    else:t['marker_concordance']='NO_OFFICIAL_MARKER'
                else:status='FUZZY_STREET_AMBIGUOUS_OR_LOW_SCORE'
    elif len(xy)>100:status='AMBIGUOUS_MULTIPLE_POINTS'
    else:
        span=max((distance(a,b) for a in xy for b in xy),default=0)
        t['candidate_cluster_span_m']=round(span,2)
        if span>25:status='AMBIGUOUS_MULTIPLE_POINTS'
        else:
            c=min(xy,key=lambda a:sum(distance(a,b) for b in xy));status='ADDRESS_POINT_CANDIDATE_EXACT_POSTCODE' if t['postcode7'] else 'ADDRESS_POINT_CANDIDATE_NO_POSTCODE'
            t.update(candidate_longitude=c[0],candidate_latitude=c[1],candidate_city_labels=sorted({a[3] for a in q}),candidate_source='INE_BNM_SECONDARY_CONVERSION_OPENADDRESSES_2026_02_23_REFERENCE_DATE_UNVERIFIED')
            if t['official_marker_longitude'] is not None and t['official_marker_latitude'] is not None:
                dist=distance((float(t['official_marker_longitude']),float(t['official_marker_latitude'])),c);t['distance_to_official_marker_m']=round(dist,2)
                t['marker_concordance']='WITHIN_100M' if dist<=100 else '100_TO_1000M_REVIEW' if dist<=1000 else 'OVER_1KM_CONFLICT'
            else:t['marker_concordance']='NO_OFFICIAL_MARKER'
    t['match_status']=status;output.append(t)
s=dict(state='SECONDARY_ADDRESS_MATCH_QA_CANDIDATE_ONLY',fuzzy_method='Exact postcode, door number, CAOP municipality; street score >=85, next distinct street margin >=8 and candidate cluster diameter <=25m; review only',equipment=len(targets),addresses=sum(bool(t['carta_address']) for t in output),parsed_door_numbers=sum(bool(t['door_number']) for t in output),match_status=dict(collections.Counter(t['match_status'] for t in output)),marker_concordance=dict(collections.Counter(t.get('marker_concordance','NO_POINT_MATCH') for t in output)),converted_source_url=URL,converted_source_retrieved_bytes=src.stat().st_size,converted_source_sha256=sourcehash,converted_source_headers=headers,converted_source_metadata='https://github.com/openaddresses/openaddresses/blob/master/sources/pt/countrywide.json',primary_producer='INE Base Nacional de Moradas CC BY 4.0',primary_reference_date_verified=False,conversion_date='2026-02-23 (hosted object date; not source reference date)',address_rows_scanned=scanned,source_fields=source_fields,malformed_matched_coordinate_rows=bad,carta_original_tag='mn-carta-social-candidate-50543487957',address_retry_snapshot_sha256=retry_sha,official_coordinates_replaced=False,routing_admission=False,publication_authorized=False)
js(P/'summary.json',s);js(P/'institutional-address-candidates.json',output)
bundle=P/'MN-CARTA-SOCIAL-BNM-MATCH.zip'
with zipfile.ZipFile(bundle,'w',zipfile.ZIP_DEFLATED) as z:
    for name in ('summary.json','institutional-address-candidates.json'):z.write(P/name,name)
tag='mn-carta-social-bnm-match-'+RUN
gh('release','create',tag,str(bundle),str(P/'summary.json'),'--repo',R,'--target',BR,'--prerelease','--title','Carta Social institutional address corroboration — secondary INE conversion','--notes','Private candidate point review; source date unverified; not OSM; no replacement, public release, or routing admission.')
print(json.dumps(s,ensure_ascii=False),flush=True)

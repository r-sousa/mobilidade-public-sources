#!/usr/bin/env python3
"""Second independent BNM conversion pass: explicit address variants, tighter postcode scope,
locality-aware postal conflict clues and street-level review. No automatic location replacement."""
import collections,csv,difflib,functools,hashlib,io,json,math,os,pathlib,re,subprocess,time,unicodedata,urllib.request,zipfile
from shapely import make_valid
from shapely.geometry import shape,Point
from shapely.strtree import STRtree
from pyproj import Transformer
from mn_carta_social_crosswalk import inputs,get,gh,sha,P,publish,write,R
q,b,h=inputs()
o,ho=get('mn-carta-social-osm-qa-50610524841','mn-carta-social-osm-qa-50610524841.zip','osm-candidates.json')
assert set(q)==set(b)==set(o);h['osm_qa_zip']=ho
caop=P/'caop.geojson';gh('release','download','mn-src-f66-739d9b5aa830c8e6d9d8','--repo',R,'--pattern','features.geojson','--output',str(caop))
assert sha(caop)=='892c5d7ea10d5d488c21223f74e6b98377d52ae4c6255baca21673e6b0064d38'
mm=json.loads(pathlib.Path(__file__).with_name('mn_carta_norte_municipalities.json').read_text())
muns={str(m['municipality_code']) for m in mm};geom=[];codes=[]
for f in json.loads(caop.read_bytes())['features']:
    c=str(f['properties']['dico']).zfill(4)
    if c in muns:geom.append(make_valid(shape(f['geometry'])));codes.append(c)
assert len(set(codes))==86
tree=STRtree(geom);tr=Transformer.from_crs(4326,3763,always_xy=True)
def mos(p):return {codes[int(i)] for i in tree.query(Point(*p),predicate='covered_by')}
def distance(a,b):
    if not a or not b:return None
    x,y=tr.transform(*a);u,v=tr.transform(*b);d=math.hypot(x-u,y-v)
    return round(d,2) if math.isfinite(d) else None
def point(lon,lat):
    try:
        x,y=float(lon),float(lat)
        if -10<=x<=-6 and 40<=y<=43:return round(x,7),round(y,7)
    except (ValueError,TypeError):pass
    return None
def norm(s):
    s=''.join(c for c in unicodedata.normalize('NFKD',str(s or '')) if not unicodedata.combining(c)).lower()
    return ' '.join(re.findall('[a-z0-9]+',s))
prefix={'r':'rua','av':'avenida','avd':'avenida','trv':'travessa','trav':'travessa','tv':'travessa','lg':'largo','lgo':'largo','lug':'lugar','estr':'estrada','est':'estrada','pct':'praceta','prc':'praca','bc':'beco','al':'alameda','cam':'caminho','c':'caminho','qta':'quinta','urb':'urbanizacao'}
titles={'dr':'doutor','dra':'doutora','prof':'professor','profa':'professora','eng':'engenheiro','sta':'santa','sto':'santo','s':'sao','nsa':'nossa','sr':'senhor','sra':'senhora','pe':'padre','gen':'general','cap':'capitao','cel':'coronel','alm':'almirante','pres':'presidente','com':'comandante','cmte':'comandante','inf':'infante','reg':'regimento','esc':'escola','nac':'nacional'}
arts={'de','do','da','dos','das','e','a','o'}
road={'rua','avenida','travessa','largo','lugar','estrada','praceta','praca','beco','alameda','caminho','arruamento','acesso','quinta','urbanizacao'}
generic={'principal','central','nova','velha','igreja','escola','centro','bairro','municipal','nacional','local','mata','campo'}
@functools.lru_cache(maxsize=131072)
def core(s):
    a=norm(s).split()
    if a:a[0]=prefix.get(a[0],a[0])
    if a and a[0] in road:a=a[1:]
    return ' '.join(titles.get(x,x) for x in a if x not in arts)
def tokens(s):return {x for x in s.split() if len(x)>=4 and x not in generic}
@functools.lru_cache(maxsize=131072)
def street_score(a,b):
    if not a or not b:return 0
    if a==b:return 100
    common=tokens(a)&tokens(b)
    if not common:return 0
    if len(common)>=2 and ((' '+a+' ') in (' '+b+' ') or (' '+b+' ') in (' '+a+' ')):return 97
    return round(100*max(difflib.SequenceMatcher(None,a,b).ratio(),difflib.SequenceMatcher(None,' '.join(sorted(a.split())),' '.join(sorted(b.split()))).ratio()),2)
def house(s):return ''.join(re.findall('[a-z0-9]+',norm(s)))
def postal(s):
    m=re.search(r'(?<!\d)(\d{4})[- ]?(\d{3})(?!\d)',str(s or ''))
    return '-'.join(m.groups()) if m else ''
def variants(t):
    raw=str(t['carta_address'] or '');pc=postal(t['postcode7']) or postal(raw)
    if pc:raw=re.sub(r'(?<!\d)'+pc[:4]+r'[- ]?'+pc[5:]+r'(?!\d).*$', '',raw).strip(' ,;-')
    # Preserve exact previous parsed door; add only explicit labelled door numbers or comma-separated address numbers.
    vv=set();st=core(t['normalized_street']);num=house(t['door_number'])
    no_number=bool(re.search(r'\b(?:s\s*/\s*n|sem n[uú]mero)\b',raw,re.I))
    if st and num and not no_number:vv.add((st,num))
    if not no_number:
        for m in re.finditer(r'(?i)(?:^|[\s,;])(?:n\s*\.?\s*[º°o]\.?|n[uú]mero|nr\.?|n\.)\s*([0-9]+\s*[a-z]?)(?=\s*(?:[,;/\-]|$|\b(?:r/c|andar|dto|esq)\b))',raw):
            a=core(raw[:m.start()]);n=house(m.group(1))
            if a and n:vv.add((a,n))
        # A comma separating a street from its explicit number, potentially followed by an apartment/floor.
        for m in re.finditer(r'(?i),\s*(\d{1,5}[a-z]?)\s*(?=,|$|(?:\s+(?:r/c|andar|dto|esq)))',raw):
            a=core(raw[:m.start()]);n=house(m.group(1))
            if a and n and not re.fullmatch(r'(?:en|em|nacional|municipal)\s*\d*',a):vv.add((a,n))
    streets={a for a,n in vv}
    if st:streets.add(st)
    # The stated locality is only supporting evidence; no centroid imputation.
    return vv,streets,pc,norm(t.get('location_label',''))
targets={};by_pcdoor=collections.defaultdict(set);by_cp4door=collections.defaultdict(set);by_stdoor=collections.defaultdict(set);by_pcstreet=collections.defaultdict(set)
for k,t in b.items():
    # Keep prior accepted BNM matches unchanged; search all 1,653 unmatched records.
    if t.get('candidate_longitude') is not None:continue
    vv,streets,pc,loc=variants(t)
    targets[k]=(vv,streets,pc,loc,set(t['declared_municipality_codes']))
    for st,n in vv:
        by_stdoor[st,n].add(k)
        if pc:by_pcdoor[pc,n].add(k);by_cp4door[pc[:4],n].add(k)
    if pc and streets:by_pcstreet[pc].add(k)
assert len(targets)==1653
print('Second BNM pass targets',len(targets),'parsed variant doors',sum(bool(v[0]) for v in targets.values()),flush=True)
url='https://data.openaddresses.io/cache/uploads/jeffdefacto/2026-02-23-921i3/pt_addresses.csv.zip'
src=P/'bnm-second-pass.zip'
for i in range(3):
    try:
        with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'MobilidadeNorte institutional coordinate QA'}),timeout=120) as f,src.open('wb') as out:
            assert f.status==200
            while True:
                block=f.read(1024*1024)
                if not block:break
                out.write(block)
        assert src.stat().st_size==132922468 and sha(src)=='6fe01d52f3bff30979b66c8b3013f108b262c0473cf562940c5571f3fc65f743'
        break
    except Exception:
        if i==2:raise
        time.sleep(10*(i+1))
hit=collections.defaultdict(lambda:collections.defaultdict(set));overflow=set();scanned=0;bad=0;diag=collections.Counter()
def add(k,tier,p):
    x=hit[k][tier]
    if len(x)>=200:
        overflow.add((k,tier));return
    x.add(p)
with zipfile.ZipFile(src) as z:
    names=[n for n in z.namelist() if n.rsplit('/',1)[-1]=='pt_addresses.csv' and not n.startswith('__MACOSX/')];assert len(names)==1
    with z.open(names[0]) as f:
        reader=csv.DictReader(io.TextIOWrapper(f,encoding='utf-8-sig',newline=''))
        for r in reader:
            scanned+=1;pc=postal(r.get('postcode'));n=house(r.get('house'));st=core(r.get('street',''));city=norm(r.get('city'))
            keys=set(by_pcdoor.get((pc,n),()))|set(by_stdoor.get((st,n),()))|set(by_cp4door.get((pc[:4],n),()))
            # Street-only candidates are non-precise and limited to the exact CP7.
            keys.update(by_pcstreet.get(pc,()))
            if not keys:continue
            pp=point(r.get('lon'),r.get('lat'))
            if not pp:bad+=1;continue
            muni=None
            for k in keys:
                vv,streets,tpc,loc,decl=targets[k]
                samepc=bool(pc and pc==tpc)
                exact=bool(st and n and (st,n) in vv)
                door=bool(n and any(n==v for a,v in vv))
                score=max((street_score(a,st) for a,v in vv if n==v),default=0)
                shared=max((len(tokens(a)&tokens(st)) for a,v in vv if n==v),default=0)
                ss=max((street_score(a,st) for a in streets),default=0)
                tier=0
                if exact and samepc:tier=6
                elif samepc and door and score>=95 and shared>=2:tier=5
                elif exact and not tpc:tier=4
                elif exact and pc and tpc and pc[:4]==tpc[:4] and city and loc and (city==loc or (' '+city+' ') in (' '+loc+' ')):tier=3
                elif samepc and door:tier=2
                elif samepc and not vv and ss==100:tier=1
                if not tier:continue
                if muni is None:muni=mos(pp)
                if not muni.intersection(decl):continue
                add(k,tier,pp)
print('Rows scanned',scanned,'targets with candidate evidence',len(hit),flush=True)
results=[];byprior=collections.defaultdict(collections.Counter);byosm=collections.defaultdict(collections.Counter)
for k in sorted(targets,key=lambda k:(0 if q[k]['geographic_qa']=='COORDINATE_CONFLICT' else 1 if q[k]['geographic_qa']!='DECLARED_MUNICIPALITY_MATCH' else 2,k)):
    d=hit[k];status='NO_NEW_CANDIDATE';row={'equipment_id':k,'prior_geographic_qa':q[k]['geographic_qa'],'prior_osm_status':o[k]['osm_status'],'address_variant_count':len(targets[k][0])}
    if d:
        tier=max(d);pts=sorted(d[tier]);span=max((distance(a,b) for a in pts for b in pts),default=0)
        row.update(candidate_count=len(pts),cluster_span_m=span,evidence_tier=tier)
        if (k,tier) in overflow or span>(25 if tier>=2 else 50):status='AMBIGUOUS_OR_BROAD_CLUSTER_REVIEW'
        else:
            c=min(pts,key=lambda a:sum(distance(a,b) for b in pts))
            status={6:'EXACT_EXPANDED_STREET_DOOR_POSTCODE_CANDIDATE',5:'HIGH_SIMILARITY_EXPANDED_STREET_DOOR_POSTCODE_CANDIDATE',4:'EXACT_EXPANDED_STREET_DOOR_NO_POSTCODE_CANDIDATE',3:'POSTCODE_CONFLICT_LOCALITY_REVIEW',2:'POSTCODE_DOOR_ONLY_REVIEW',1:'STREET_POSTCODE_CLUSTER_REVIEW'}[tier]
            row['candidate_wgs84']=c
            op=o[k].get('osm_selected_candidate',{})
            row['distance_to_osm_candidate_m']=distance(c,point(op.get('longitude'),op.get('latitude')))
            row['distance_to_original_marker_m']=distance(c,point(b[k].get('official_marker_longitude'),b[k].get('official_marker_latitude')))
    row['status']=status
    row['address_candidate_only']=status in {'EXACT_EXPANDED_STREET_DOOR_POSTCODE_CANDIDATE','HIGH_SIMILARITY_EXPANDED_STREET_DOOR_POSTCODE_CANDIDATE','EXACT_EXPANDED_STREET_DOOR_NO_POSTCODE_CANDIDATE'} and row.get('candidate_wgs84') is not None
    row['official_coordinates_replaced']=False
    byprior[row['prior_geographic_qa']][status]+=1;byosm[row['prior_osm_status']][status]+=1
    results.append(row)
assert len(results)==1653
strong=[r for r in results if r['address_candidate_only']]
assert all(r.get('candidate_wgs84') for r in strong) and not any(r['address_candidate_only'] for r in results if r['status']=='NO_NEW_CANDIDATE')
summary={'state':'BNM_EXPANDED_CANDIDATE_QA_COMPLETE','targets':len(results),'original_BNM_candidates_unchanged':236,'source_sha256':sha(src),'source_reference_date_verified':False,'rows_scanned':scanned,'malformed_candidate_rows':bad,'status':dict(collections.Counter(r['status'] for r in results)),'by_original_geographic_qa':{k:dict(v) for k,v in byprior.items()},'by_previous_osm_status':{k:dict(v) for k,v in byosm.items()},'new_strict_address_candidates':len(strong),'new_strict_candidates_previously_no_strong_osm':sum(r['prior_osm_status']!='ADDRESS_OR_NAME_ADDRESS_CANDIDATE' for r in strong),'new_strict_candidates_osm_corrob_within100m':sum(r['prior_osm_status']=='ADDRESS_OR_NAME_ADDRESS_CANDIDATE' and r.get('distance_to_osm_candidate_m') is not None and r['distance_to_osm_candidate_m']<=100 for r in strong),'inputs_sha256':h,'official_coordinates_replaced':False,'routing_admission':False,'note':'Postcode-door-only, conflicting postcode, and street-only clusters are review clues, not precise geocodes.'}
write('expanded-bnm-candidates.json',results);write('summary.json',summary)
print(json.dumps(summary,ensure_ascii=False),flush=True)
publish('mn-carta-social-bnm-expanded-'+os.environ['GITHUB_RUN_ID'],'Carta Social expanded BNM address candidate review',['expanded-bnm-candidates.json','summary.json'],'Supersedes run 50613052821 (invalid summary/row flag due NO_NEW_CANDIDATE suffix classification; do not use that output). Private: same pinned secondary INE conversion; candidate-only, no OSM mixing, no source modification or routing admission.')

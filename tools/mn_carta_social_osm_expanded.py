#!/usr/bin/env python3
"""Offline OSM geocoding corroboration for the entire Carta Social inventory.
No official coordinates are modified. OSM data remains a separate candidate-only product.
No facility addresses are submitted to a third-party geocoding API.
"""
import collections, difflib, functools, hashlib, json, math, os, pathlib, re, subprocess, time, unicodedata, urllib.request
import osmium
from shapely import make_valid, wkb
from shapely.geometry import shape, Point
from shapely.strtree import STRtree
from pyproj import Transformer
from mn_carta_social_crosswalk import inputs, get, gh, sha, P, publish, write, R
URL='https://download.geofabrik.de/europe/portugal-latest.osm.pbf'
q,b,h=inputs()
old_osm,ho=get('mn-carta-social-osm-qa-50610524841','mn-carta-social-osm-qa-50610524841.zip','osm-candidates.json')
assert set(q)==set(b)==set(old_osm)
h['prior_osm_qa_zip']=ho
rp=P/'address-recovery.zip'
gh('release','download','mn-carta-social-address-recovery-50574069045','--repo',R,'--pattern','MN-CARTA-SOCIAL-ADDRESS-RECOVERY.zip','--output',str(rp))
assert sha(rp)=='86d8c70de6d2fc6bdd5dc88af317269ba39856d2b2e45d7805374a14fb6d7f87'
import zipfile
with zipfile.ZipFile(rp) as rz:retry={r['equipment_id']:r.get('fields',{}) for r in json.loads(rz.read('detail-retry.json'))}
assert len(retry)==352
caop=P/'caop.geojson'
gh('release','download','mn-src-f66-739d9b5aa830c8e6d9d8','--repo',R,'--pattern','features.geojson','--output',str(caop))
assert sha(caop)=='892c5d7ea10d5d488c21223f74e6b98377d52ae4c6255baca21673e6b0064d38'
mm=json.loads(pathlib.Path(__file__).with_name('mn_carta_norte_municipalities.json').read_text())
muns={str(m['municipality_code']) for m in mm}; geom=[]; codes=[]
for f in json.loads(caop.read_bytes())['features']:
    c=str(f['properties']['dico']).zfill(4)
    if c in muns:geom.append(make_valid(shape(f['geometry'])));codes.append(c)
assert len(set(codes))==86
tree=STRtree(geom);tr=Transformer.from_crs(4326,3763,always_xy=True)
def municipality(lon,lat):
    return {codes[int(i)] for i in tree.query(Point(lon,lat),predicate='covered_by')}
def distance(a,b):
    x,y=tr.transform(*a);u,v=tr.transform(*b);return math.hypot(x-u,y-v)
def norm(s):
    s=''.join(c for c in unicodedata.normalize('NFKD',str(s or '')) if not unicodedata.combining(c)).lower()
    return ' '.join(re.findall(r'[a-z0-9]+',s))
prefix={'r':'rua','av':'avenida','avd':'avenida','trv':'travessa','trav':'travessa','tv':'travessa','lg':'largo','lgo':'largo','lug':'lugar','estr':'estrada','est':'estrada','pct':'praceta','prc':'praca','bc':'beco','al':'alameda','cam':'caminho','c':'caminho','qta':'quinta','urb':'urbanizacao'}
titles={'dr':'doutor','dra':'doutora','prof':'professor','profa':'professora','eng':'engenheiro','sta':'santa','sto':'santo','s':'sao','nsa':'nossa','sr':'senhor','sra':'senhora','pe':'padre','gen':'general','cap':'capitao'}
articles={'de','do','da','dos','das','e','a','o'}
def street(s):
    a=norm(s).split()
    if a:a[0]=prefix.get(a[0],a[0])
    return ' '.join(titles.get(x,x) for x in a if x not in articles)
def house(s):return ''.join(re.findall(r'[a-z0-9]+',norm(s)))
def postal(s):
    r=re.search(r'(?<!\d)(\d{4})[- ]?(\d{3})(?!\d)',str(s or ''))
    return '-'.join(r.groups()) if r else ''
def variants(t):
    out=set()
    st=street(t['normalized_street']); num=house(t['door_number'])
    if st and num:out.add((st,num))
    # Add an explicit-number parse only, never infer a missing number from postcode or locality.
    raw=t['carta_address']; m=re.search(r'(?i)(?:^|[\s,;])n(?:[.\s]*[º°o])?\.?\s*([0-9]+\s*[a-z]?)(?=\s*[,;/]|\s*$|\s+(?:r/c|andar|dto|esq)\b)',raw)
    if m:
        st=street(raw[:m.start()]);num=house(m.group(1))
        if len(st.split())>=2 and num:out.add((st,num))
    for ma in re.finditer(r'(?i),\s*(\d{1,5}[a-z]?)\s*(?=,|$|(?:\s+(?:r/c|andar|dto|esq)))',raw):
        st=street(raw[:ma.start()]);num=house(ma.group(1))
        if len(st.split())>=2 and num and not re.fullmatch(r'(?:en|em|estrada nacional|estrada municipal)\s*\d*',st):out.add((st,num))
    return out
generic={'centro','social','paroquial','associacao','associacao','solidariedade','lar','idosos','casa','santa','santo','sao','misericordia','instituicao','apoio','infancia','infantil','dia','creche','jardim','residencial','estrutura','resposta','servico','fundacao','cooperativa','liga','desenvolvimento','comunitario','comunidade','escolar','escola','nossa','senhora','ipss','unipessoal','lda','espaco','educacao','integrado','integrada','acolhimento','residencia','residencias','particular'}
def name(s):return ' '.join(titles.get(x,x) for x in norm(s).split() if x not in articles)
def tokens(s):return {x for x in s.split() if len(x)>=4 and x not in generic and not x.isdigit()}
@functools.lru_cache(maxsize=16384)
def sim(a,b):
    if not a or not b:return 0
    return 100*max(difflib.SequenceMatcher(None,a,b).ratio(),difflib.SequenceMatcher(None,' '.join(sorted(a.split())),' '.join(sorted(b.split()))).ratio())
targets={}; addrindex=collections.defaultdict(set); postindex=collections.defaultdict(set); nameindex=collections.defaultdict(set); exactnameindex=collections.defaultdict(set)
for k,t in b.items():
    if old_osm[k]['osm_status']=='ADDRESS_OR_NAME_ADDRESS_CANDIDATE':continue
    vv=variants(t); ns={name(x) for x in q[k]['names']+[t['name']] if x}
    ns={x for x in ns if len(x)>=8 and tokens(x)}
    fields=retry.get(k) or q[k].get('fields',{})
    own=name(fields.get('Entidade proprietária',''))
    owners={own} if len(own)>=8 and tokens(own) else set()
    streets={street(t.get('normalized_street'))}|{a for a,n in vv}
    streets={v for v in streets if v}
    targets[k]=(vv,ns,postal(t['postcode7']),set(t['declared_municipality_codes']),owners,streets)
    for st,num in vv:
        addrindex[st,num].add(k)
        if t['postcode7']:postindex[t['postcode7'],num].add(k)
    for n in ns|owners:
        exactnameindex[n].add(k)
        for word in tokens(n):nameindex[word].add(k)
assert len(targets)==1620
print('Inventory targets:',len(targets),'address variants:',sum(len(v[0]) for v in targets.values()),'targets with distinctive names:',sum(bool(v[1]) for v in targets.values()),flush=True)
pbf=P/'portugal-latest.osm.pbf'
# Do not mix extracts: first complete valid snapshot wins. A failed transfer is discarded.
sources=[
    ('OpenStreetMap France','https://download.openstreetmap.fr/extracts/europe/portugal.osm.pbf','https://download.openstreetmap.fr/extracts/europe/portugal.osm.pbf.md5','https://download.openstreetmap.fr/extracts/europe/portugal.state.txt'),
    ('BBBike','https://data.bbbike.org/osm/pbf/region/europe/portugal.osm.pbf',None,None),
    ('Geofabrik','https://download.geofabrik.de/europe/portugal-latest.osm.pbf','https://download.geofabrik.de/europe/portugal-latest.osm.pbf.md5',None)
]
def curl(url,output,seconds,headerfile=None):
    cmd=['curl','--ipv4','--location','--fail','--silent','--show-error','--connect-timeout','20','--max-time',str(seconds),'--user-agent','MobilidadeNorte offline institutional geocoding research','--output',str(output)]
    if headerfile:cmd+=['--dump-header',str(headerfile)]
    subprocess.run(cmd+[url],check=True)
def hdr(p):
    blocks=re.split(r'\r?\n\r?\n',p.read_text(errors='replace'))
    last=next((x for x in reversed(blocks) if x.startswith('HTTP/')), '')
    return dict((key.lower().strip(),value.strip()) for key,value in (line.split(':',1) for line in last.splitlines()[1:] if ':' in line))
failures=[];source=None
for i,(provider,url,md5url,stateurl) in enumerate(sources):
    if i:time.sleep(5)
    print('Attempting single complete OSM snapshot from',provider,flush=True)
    hf=P/'download-headers.txt';mf=P/'producer-md5.txt';sf=P/'producer-state.txt'
    for temp in (pbf,hf,mf,sf):temp.unlink(missing_ok=True)
    try:
        # Metadata and acquisition requests are sequential, with a gap.
        expected=None
        if md5url:
            curl(md5url,mf,35)
            m=re.search(r'\b[0-9a-fA-F]{32}\b',mf.read_text())
            if not m:raise ValueError('invalid producer MD5 response')
            expected=m.group().lower();time.sleep(3)
        curl(url,pbf,420,hf)
        headers=hdr(hf)
        assert pbf.stat().st_size>100_000_000,'extract unexpectedly small'
        if headers.get('content-length'):assert pbf.stat().st_size==int(headers['content-length']),'incomplete extract'
        if expected:
            with pbf.open('rb') as fs:actual=hashlib.file_digest(fs,'md5').hexdigest()
            assert actual==expected,'producer MD5 mismatch, possibly rotating snapshot'
        rd=osmium.io.Reader(str(pbf))
        try:
            header=rd.header()
            snapshot=header.get('osmosis_replication_timestamp') or ''
        finally:rd.close()
        state=None
        if stateurl:
            time.sleep(3)
            try:
                curl(stateurl,sf,35)
                state=sf.read_text()[:1000]
            except subprocess.CalledProcessError:
                print('Source state lookup unavailable; retain extract header and HTTP date',flush=True)
        source={'provider':provider,'url':url,'sha256':sha(pbf),'bytes':pbf.stat().st_size,'http_headers':headers,'replication_timestamp':snapshot,'producer_md5_verified':expected,'producer_state_after_download':state,'attribution':'© OpenStreetMap contributors; ODbL 1.0; '+provider+' extract','prior_download_failures':failures}
        break
    except Exception as e:
        failures.append({'provider':provider,'error':str(e)[:250]})
        print('OSM snapshot attempt failed:',provider,type(e).__name__,str(e)[:250],flush=True)
        pbf.unlink(missing_ok=True)
if source is None:raise RuntimeError('No valid OSM snapshot acquired: '+json.dumps(failures))
print('OSM snapshot verified',json.dumps(source),flush=True)
candidates=collections.defaultdict(dict);seen=collections.Counter()
def lookup(tags):
    if not any(tags.get(k) for k in ('addr:housenumber','name','official_name','alt_name','short_name','operator','brand')):return '', '', '', set(), set()
    st=street(tags.get('addr:street') or tags.get('addr:place') or '')
    pc=postal(tags.get('addr:postcode',''))
    num=house(tags.get('addr:housenumber',''))
    ns={name(v) for key in ('name','official_name','alt_name','short_name','operator','brand') for v in (tags.get(key) or '').split(';') if len(v)>=8}
    ns={x for x in ns if tokens(x)}
    keys=set(addrindex.get((st,num),()))|set(postindex.get((pc,num),()))
    for n in ns:
        keys.update(exactnameindex.get(n,()))
        for w in tokens(n):keys.update(nameindex.get(w,()))
    return st,pc,num,ns,keys
def consider(tags,typ,oid,lon,lat,lookup_result):
    st,pc,num,ns,keys=lookup_result
    if not keys or not (-10<=lon<=-6 and 40<=lat<=43):return
    mos=municipality(lon,lat)
    if not mos:return
    social=(tags.get('amenity') in {'social_facility','nursing_home','childcare','kindergarten','community_centre'} or bool(tags.get('social_facility')) or tags.get('healthcare') in {'rehabilitation','nursing_home'})
    for k in keys:
        vv,tns,tpc,tm,owners,streets=targets[k]
        if not tm.intersection(mos):continue
        same_post=bool(pc and tpc and pc==tpc); postcode_conflict=bool(pc and tpc and pc!=tpc)
        exact_addr=bool(st and num and (st,num) in vv)
        street_score=max((sim(st,a) for a,n in vv if num and num==n),default=0)
        exact_name=bool(ns&tns)
        exact_owner=bool(ns&owners)
        exact_street=bool(st and st in streets)
        street_corroboration=bool(st and any(sim(st,a)>=95 for a in streets))
        name_score=0; shared=0
        for a in ns:
            for c in tns:
                common=len(tokens(a)&tokens(c))
                if common:
                    ss=sim(a,c)
                    if ss>name_score:name_score=ss;shared=common
        # Exact facility name or distinctive near-exact match needs independent evidence,
        # unless a mapped social amenity plus exact distinctive name warrants review.
        tier=0;reason=''
        if exact_addr and same_post:
            tier=4;reason='EXACT_STREET_DOOR_POSTCODE_CAOP'
        elif same_post and street_score>=92 and num:
            tier=3;reason='FUZZY_STREET_EXACT_DOOR_POSTCODE_CAOP'
        elif exact_addr and not postcode_conflict:
            tier=3;reason='EXACT_STREET_DOOR_CAOP_POSTCODE_ABSENT'
        elif (exact_name or (name_score>=93 and shared>=2)) and (same_post or (street_corroboration and social)) and not postcode_conflict:
            tier=3;reason='DISTINCTIVE_NAME_ADDRESS_CORROBORATION_CAOP'
        elif exact_owner and exact_street and same_post and social:
            tier=3;reason='EXACT_REGISTERED_OWNER_STREET_POSTCODE_SOCIAL_FACILITY_CAOP'
        elif exact_owner and (same_post or exact_street) and social and not postcode_conflict:
            tier=2;reason='REGISTERED_OWNER_ADDRESS_CLUE_SOCIAL_FACILITY_REVIEW'
        elif exact_name and social and not postcode_conflict:
            tier=2;reason='EXACT_DISTINCTIVE_SOCIAL_FACILITY_NAME_CAOP_REVIEW'
        elif name_score>=95 and shared>=2 and social and not postcode_conflict:
            tier=2;reason='NEAR_EXACT_DISTINCTIVE_SOCIAL_NAME_CAOP_REVIEW'
        if not tier:continue
        key=(typ,int(oid))
        rec={'osm_type':typ,'osm_id':int(oid),'longitude':round(lon,7),'latitude':round(lat,7),'method':reason,'tier':tier,'street_score':round(street_score,2),'name_score':round(name_score,2),'same_postcode':same_post,'name_exact':exact_name,'registered_owner_exact':exact_owner,'social_tag':social,'municipality_codes':sorted(tm&mos)}
        candidates[k][key]=rec
class Handler(osmium.SimpleHandler):
    def __init__(self):
        super().__init__();self.factory=osmium.geom.WKBFactory()
    def node(self,n):
        seen['nodes']+=1
        if not n.location.valid():return
        l=lookup(n.tags)
        if l[-1]:consider(n.tags,'node',n.id,n.location.lon,n.location.lat,l)
    def area(self,a):
        seen['areas']+=1
        l=lookup(a.tags)
        if not l[-1]:return
        try:
            g=wkb.loads(self.factory.create_multipolygon(a),hex=True)
            if g.is_empty:return
            pt=g.representative_point()
        except Exception:
            seen['candidate_invalid_geometry']+=1;return
        consider(a.tags,'way' if a.from_way() else 'relation',a.orig_id(),pt.x,pt.y,l)
handler=Handler();handler.apply_file(str(pbf),locations=True,idx='flex_mem')
print('OSM scan finished',dict(seen),flush=True)
matrix=collections.defaultdict(collections.Counter); priority_matrix=collections.defaultdict(collections.Counter); combined=collections.Counter(); result=[]
order=sorted(targets,key=lambda k:(0 if q[k]['geographic_qa']=='COORDINATE_CONFLICT' else 1 if q[k]['geographic_qa']!='DECLARED_MUNICIPALITY_MATCH' or b[k].get('marker_concordance')=='OVER_1KM_CONFLICT' else 2,k))
for k in order:
    t=b[k];orig=q[k]['geographic_qa'];bnm=t.get('marker_concordance','NO_POINT_MATCH')
    cc=sorted(candidates[k].values(),key=lambda x:(-x['tier'],-x['name_score'],-x['street_score'],x['osm_type'],x['osm_id']))
    row={'equipment_id':k,'prior_geographic_qa':orig,'bnm_concordance':bnm,'prior_osm_status':old_osm[k]['osm_status'],'osm_candidate_count':len(cc),'osm_status':'NO_CANDIDATE'}
    if cc:
        best=cc[0]['tier']; top=[c for c in cc if c['tier']>=best-1 and (c['tier']>=3 if best>=3 else True)]
        pts=sorted({(c['longitude'],c['latitude']) for c in top})
        span=max((distance(a,b) for a in pts for b in pts),default=0) if len(pts)<=100 else None
        row.update(osm_candidate_cluster_span_m=round(span,2) if span is not None else None,osm_top_candidates=top[:30],osm_top_candidates_truncated=len(top)>30)
        if span is None or span>100:
            row['osm_status']='AMBIGUOUS_SPATIAL_CANDIDATES'
        else:
            c=min((v for v in top if v['tier']==best),key=lambda v:(sum(distance((v['longitude'],v['latitude']),a) for a in pts),-v['name_score'],v['osm_id']))
            row.update(osm_status='ADDRESS_OR_NAME_ADDRESS_CANDIDATE' if best>=3 else 'SOCIAL_NAME_ONLY_REVIEW_CANDIDATE',osm_selected_candidate=c)
            p=(c['longitude'],c['latitude'])
            for label,lon,lat in [('official',t.get('official_marker_longitude'),t.get('official_marker_latitude')),('bnm',t.get('candidate_longitude'),t.get('candidate_latitude'))]:
                if lon is None or lat is None:continue
                try:dist=distance(p,(float(lon),float(lat)))
                except (TypeError,ValueError):continue
                if math.isfinite(dist):
                    row['distance_osm_to_'+label+'_m']=round(dist,2)
                    row['osm_vs_'+label]='WITHIN_100M' if dist<=100 else '100_TO_1000M_REVIEW' if dist<=1000 else 'OVER_1KM_CONFLICT'
    status=row['osm_status'];matrix[orig][status]+=1;priority_matrix[bnm][status]+=1
    has_bnm=bnm!='NO_POINT_MATCH';has_osm=status=='ADDRESS_OR_NAME_ADDRESS_CANDIDATE';name_review=status=='SOCIAL_NAME_ONLY_REVIEW_CANDIDATE'
    combined[('BNM' if has_bnm else 'NO_BNM')+'_'+('OSM_ADDRESS' if has_osm else 'OSM_NAME_REVIEW' if name_review else 'NO_QUALIFIED_OSM')]+=1
    result.append(row)
assert len(result)==1620
summary={'state':'OSM_EXPANDED_OWNER_ADDRESS_CANDIDATE_QA_COMPLETE','inventory':1889,'prior_unqualified_osm_targets':len(result),'prior_osm_candidates_unchanged':269,'snapshot':source,'inputs_sha256':h,'scan_counts':dict(seen),'osm_status':dict(collections.Counter(x['osm_status'] for x in result)),'by_original_geographic_qa':{k:dict(v) for k,v in matrix.items()},'by_bnm_marker_concordance':{k:dict(v) for k,v in priority_matrix.items()},'combined_coverage_nonmerged':dict(combined),'osm_vs_official':dict(collections.Counter(x.get('osm_vs_official','NO_COMPARISON') for x in result)),'osm_vs_bnm':dict(collections.Counter(x.get('osm_vs_bnm','NO_COMPARISON') for x in result)),'new_strict_osm_candidates':sum(r['osm_status']=='ADDRESS_OR_NAME_ADDRESS_CANDIDATE' for r in result),'new_strict_osm_candidates_previously_no_bnm':sum(r['osm_status']=='ADDRESS_OR_NAME_ADDRESS_CANDIDATE' and r['bnm_concordance']=='NO_POINT_MATCH' for r in result),'same_snapshot_as_original':source['sha256']=='8f6eac508067c670e8804027eb6d27e7207c95dbe55fe7501537c24308521b5a','official_coordinates_replaced':False,'routing_admission':False,'publication_authorized':False,'notes':'OSM name-only review not treated as an address match; official, BNM and OSM coordinates remain separate. Object geometry location is not necessarily the entrance.'}
write('osm-candidates.json',result);write('summary.json',summary)
print(json.dumps(summary,ensure_ascii=False),flush=True)
publish('mn-carta-social-osm-expanded-'+os.environ['GITHUB_RUN_ID'],'Carta Social expanded OSM owner and address candidate QA',['osm-candidates.json','summary.json'],'Private corroboration only. © OpenStreetMap contributors, ODbL 1.0. No official coordinate replacement or routing admission.')

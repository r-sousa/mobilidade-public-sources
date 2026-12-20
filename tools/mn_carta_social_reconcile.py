#!/usr/bin/env python3
"""Independent three-source coordinate reconciliation, never substitute official source points."""
import collections, json, math, os, pathlib, zipfile
from shapely import make_valid
from shapely.geometry import shape, Point
from shapely.strtree import STRtree
from pyproj import Transformer
from mn_carta_social_crosswalk import inputs, get, gh, sha, P, publish, write, R
OSM_TAG='mn-carta-social-osm-qa-50610524841'
q,b,h=inputs()
o,ho=get(OSM_TAG,OSM_TAG+'.zip','osm-candidates.json')
assert set(q)==set(b)==set(o)
h['osm_qa_zip']=ho
caop=P/'caop.geojson';gh('release','download','mn-src-f66-739d9b5aa830c8e6d9d8','--repo',R,'--pattern','features.geojson','--output',str(caop))
assert sha(caop)=='892c5d7ea10d5d488c21223f74e6b98377d52ae4c6255baca21673e6b0064d38'
mm=json.loads(pathlib.Path(__file__).with_name('mn_carta_norte_municipalities.json').read_text())
muns={str(m['municipality_code']) for m in mm}; geom=[];codes=[]
for f in json.loads(caop.read_bytes())['features']:
    c=str(f['properties']['dico']).zfill(4)
    if c in muns:geom.append(make_valid(shape(f['geometry'])));codes.append(c)
assert len(set(codes))==86
tree=STRtree(geom);tr=Transformer.from_crs(4326,3763,always_xy=True)
def pt(lon,lat):
    try:
        x,y=float(lon),float(lat)
        if -180<=x<=180 and -90<=y<=90 and math.isfinite(x) and math.isfinite(y):return x,y
    except (ValueError,TypeError):pass
    return None
def mos(p):return {codes[int(i)] for i in tree.query(Point(*p),predicate='covered_by')} if p else set()
def dist(a,b):
    if not a or not b:return None
    x,y=tr.transform(*a);u,v=tr.transform(*b)
    d=math.hypot(x-u,y-v);return round(d,2) if math.isfinite(d) else None
def near(x,threshold=100):return x is not None and x<=threshold
def far(x,threshold=1000):return x is not None and x>threshold
out=[];matrix=collections.defaultdict(collections.Counter);caopmatrix=collections.defaultdict(collections.Counter)
priority=collections.defaultdict(collections.Counter)
fieldcounts=collections.Counter()
originals=collections.Counter()
for k,x in q.items():
    y=b[k];w=o[k];declared=set(x['municipality_codes'])
    fieldcounts.update(x.get('fields',{}).keys())
    orig=pt(x.get('longitude'),x.get('latitude'))
    bp=pt(y.get('candidate_longitude'),y.get('candidate_latitude'))
    ow=w.get('osm_selected_candidate',{});op=pt(ow.get('longitude'),ow.get('latitude'))
    orig_mos=mos(orig);bm=mos(bp);om=mos(op)
    old=x['geographic_qa'];caopstate='NO_VALID_ORIGINAL_POINT' if not orig else ('CAOP_MATCH' if declared&orig_mos else 'CAOP_CONFLICT')
    caopmatrix[old][caopstate]+=1
    b_ok=bp is not None and bool(declared&bm)
    osm_strong=op is not None and bool(declared&om) and w['osm_status']=='ADDRESS_OR_NAME_ADDRESS_CANDIDATE'
    osm_review=op is not None and bool(declared&om) and w['osm_status']=='SOCIAL_NAME_ONLY_REVIEW_CANDIDATE'
    db=dist(orig,bp) if b_ok else None
    do=dist(orig,op) if osm_strong else None
    bo=dist(bp,op) if b_ok and osm_strong else None
    alt_agree=near(bo)
    qualified=caopstate=='CAOP_MATCH' and x['marker_status']=='SOURCE_MARKER_ONLY_QA_REQUIRED'
    if qualified:
        originals[orig]+=1
        if b_ok and osm_strong and alt_agree and near(db) and near(do):
            decision='ORIGINAL_TWO_SOURCE_CORROBORATED_100M'
        elif (near(db) or near(do)) and not ((db is not None and db>100) or (do is not None and do>100)):
            decision='ORIGINAL_ONE_SOURCE_CORROBORATED_100M'
        elif alt_agree and far(db) and far(do):
            decision='ALTERNATIVE_TWO_SOURCE_AGREEMENT_ORIGINAL_OVER_1KM_REVIEW'
        elif alt_agree and not (near(db) and near(do)):
            decision='ALTERNATIVE_TWO_SOURCE_AGREEMENT_ORIGINAL_OFFSET_REVIEW'
        elif far(db) or far(do):
            decision='ORIGINAL_DISCREPANCY_OVER_1KM_REVIEW'
        elif b_ok and osm_strong and not alt_agree:
            decision='THREE_SOURCE_SPATIAL_DISAGREEMENT_REVIEW'
        elif b_ok or osm_strong:
            decision='ORIGINAL_100_TO_1000M_OFFSET_REVIEW'
        elif osm_review:decision='ORIGINAL_NAME_ONLY_OSM_REVIEW'
        else:decision='ORIGINAL_CAOP_MATCH_ONLY'
    else:
        if alt_agree:decision='TWO_SOURCE_ALTERNATIVE_AGREEMENT_REVIEW'
        elif b_ok and osm_strong:decision='TWO_ALTERNATIVE_SOURCES_DISAGREE_REVIEW'
        elif b_ok:decision='BNM_ALTERNATIVE_SINGLE_SOURCE_REVIEW'
        elif osm_strong:decision='OSM_ALTERNATIVE_SINGLE_SOURCE_REVIEW'
        elif osm_review:decision='OSM_NAME_ONLY_ALTERNATIVE_REVIEW'
        else:decision='NO_QUALIFIED_LOCATION_RESOLUTION'
    pri=0 if old=='COORDINATE_CONFLICT' else 1 if old!='DECLARED_MUNICIPALITY_MATCH' or caopstate!='CAOP_MATCH' or far(db) or far(do) else 2
    matrix[old][decision]+=1;priority[pri][decision]+=1
    row={'equipment_id':k,'priority':pri,'original_geographic_qa':old,'original_marker_status':x['marker_status'],'original_caop_status':caopstate,'declared_municipality_codes':sorted(declared),'original_point_wgs84':orig,'original_caop_codes':sorted(orig_mos),'bnm_candidate_wgs84':bp if b_ok else None,'bnm_status':y['match_status'],'bnm_reference_date_verified':False,'osm_candidate_wgs84':op if osm_strong or osm_review else None,'osm_status':w['osm_status'],'osm_object':{'type':ow.get('osm_type'),'id':ow.get('osm_id')},'distance_original_bnm_m':db,'distance_original_osm_strong_m':do,'distance_bnm_osm_strong_m':bo,'decision':decision,'official_coordinates_replaced':False,'routing_admission':False}
    out.append(row)
out.sort(key=lambda r:(r['priority'],r['decision'],r['equipment_id']))
assert len(out)==1889
summary={'state':'THREE_SOURCE_RECONCILIATION_COMPLETE_REVIEW_ONLY','inventory':len(out),'inputs_sha256':h,'method':'Exact CAOP F66; original official markers immutable; independent BNM secondary conversion date unverified and OSM snapshot 2026-12-19; 100m concordance; name-only OSM is review, never precise evidence. No correction automatically replaces official source.','by_prior_geographic_qa':{k:dict(v) for k,v in matrix.items()},'by_priority':{k:dict(v) for k,v in priority.items()},'original_caop_vs_prior_qa':{k:dict(v) for k,v in caopmatrix.items()},'decisions':dict(collections.Counter(r['decision'] for r in out)),'original_caop_valid_distinct_points':len(originals),'original_caop_valid_duplicate_point_records':sum(v for v in originals.values() if v>1),'source_field_presence_counts':dict(fieldcounts),'official_coordinates_replaced':False,'routing_admission':False}
write('reconciliation.json',out);write('summary.json',summary)
print(json.dumps(summary,ensure_ascii=False),flush=True)
publish('mn-carta-social-coordinate-reconciliation-'+os.environ['GITHUB_RUN_ID'],'Carta Social three-source coordinate reconciliation',['reconciliation.json','summary.json'],'Private QA: official coordinates unchanged; BNM and OSM separate; no automatic routing admission.')

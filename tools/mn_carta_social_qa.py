#!/usr/bin/env python3
"""Read back the immutable acquisition checkpoint, reconcile and geographically screen official Carta Social markers."""
import base64,gzip,hashlib,json,os,pathlib,subprocess,zipfile,collections,math
from shapely import make_valid
from shapely.geometry import shape,Point
from shapely.ops import unary_union
from pyproj import Transformer
R='r-sousa/EU-transp-weekly'; BR='mobilidade-norte-recovery-20260919'
TAG='mn-carta-social-candidate-50543487957'
PIN='94978e62c8ab604b0210ffd1e82f11ab7f478b7b'
F207='statistics/recovery-20260920/mn-intake/CP32-P008/gisco/LAU_RG_01M_2024_3035_PT.geojson.gz'
OUT=pathlib.Path('carta-qa');OUT.mkdir(exist_ok=True)
def gh(*args):return subprocess.check_output(['gh',*args])
def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
z=OUT/'source.zip'
gh('release','download',TAG,'--repo',R,'--pattern','MN-CARTA-SOCIAL-CHECKPOINT.zip','--output',str(z))
assert sha(z)=='b4d6654363a6e3bb0d581ff6fd4d8f6449a5f0648a61c82096493b58b0f4a890'
with zipfile.ZipFile(z) as f:
 assert f.testzip() is None
 data={n:json.loads(f.read(n+'.json')) for n in ('status','search-status','membership','detail','markers','attempts')}
st=data['status'];members=data['membership'];details=data['detail'];markers=data['markers']
assert st['stage']=='ACQUISITION_TERMINAL_QA_PENDING' and len(data['search-status'])==430 and all(x['status']=='OK' for x in data['search-status'])
municip=json.loads(pathlib.Path(__file__).with_name('mn_carta_norte_municipalities.json').read_text())
muns={m['municipality_code']:m for m in municip}; expected={(c,t) for c in muns for t in ('1103','2103','2107','2203','2205')}
queries={(x['municipality_code'],x['category_id']):x['reported_count'] for x in data['search-status']}
assert set(queries)==expected
mc=collections.Counter((x['municipality_code'],x['category_id']) for x in members)
assert all(mc[k]==v for k,v in queries.items()) and len(members)==2488
assert len(set((x['municipality_code'],x['category_id'],x['equipment_id']) for x in members))==len(members)
ix=collections.defaultdict(list)
for m in members:ix[m['equipment_id']].append(m)
assert len(ix)==1889
di={x['equipment_id']:x for x in details};mi={x['equipment_id']:x for x in markers}
assert len(di)==len(details)==len(ix) and set(di)==set(ix)
assert len(mi)==len(markers)==1537 and set(mi)<=set(ix)
g=collections.defaultdict(list)
b=base64.b64decode(gh('api',f'repos/{R}/contents/{F207}?ref={PIN}','--jq','.content'))
assert hashlib.sha256(b).hexdigest()=='c74ddefc467a3b356efcf96602661098991596d8008c2db600bb3e1757dbe473'
for f in json.loads(gzip.decompress(b))['features']:
 g[f['properties']['GISCO_ID'][3:7]].append(make_valid(shape(f['geometry'])))
zones={k:unary_union(g[k]) for k in muns};tx=Transformer.from_crs(4326,3035,always_xy=True)
geo=[];by_cat=collections.defaultdict(collections.Counter);issue=collections.Counter();dates=collections.Counter();markers_ok=0
for id,mm in ix.items():
 codes=sorted({x['municipality_code'] for x in mm});cats=sorted({x['category_id'] for x in mm});d=di[id];m=mi.get(id,{})
 rec={'equipment_id':id,'municipality_codes':codes,'categories':cats,'names':sorted({x['name'] for x in mm if x.get('name')}),'detail_status':d.get('status','OK'),'marker_status':m.get('status','NO_MARKER_RECORD'),'longitude':m.get('longitude'),'latitude':m.get('latitude'),'responses':d.get('responses',[]),'fields':d.get('fields',{})}
 if d.get('status')=='FAILED':status='DETAIL_FAILED'
 elif len(codes)!=1:status='MULTIPLE_DECLARED_MUNICIPALITIES'
 elif not m:status='NO_MARKER_RECORD'
 elif m.get('status')!='SOURCE_MARKER_ONLY_QA_REQUIRED':status=m.get('status','MARKER_UNVERIFIED')
 elif not isinstance(m.get('latitude'),(int,float)) or not isinstance(m.get('longitude'),(int,float)) or not(-90<=m['latitude']<=90 and -180<=m['longitude']<=180):status='INVALID_COORDINATES'
 else:
  markers_ok+=1;pt=Point(*tx.transform(m['longitude'],m['latitude']))
  dist=zones[codes[0]].distance(pt);rec['distance_to_declared_municipality_m']=dist
  status='DECLARED_MUNICIPALITY_MATCH' if zones[codes[0]].intersects(pt) else ('BOUNDARY_REVIEW' if dist<=1000 else 'COORDINATE_CONFLICT')
 rec['geographic_qa']=status;geo.append(rec);issue[status]+=1
 for cat in cats:by_cat[cat][status]+=1
 for res in d.get('responses',[]):
  dt=res.get('source_last_update','')
  dates[dt[:4] or 'UNKNOWN']+=1
summary={'stage':'SOURCE_RECONCILIATION_AND_GEOGRAPHIC_SCREEN_COMPLETE','source_checkpoint_sha256':sha(z),'source_run':50543487957,'municipality_queries':len(queries),'membership_rows':len(members),'distinct_equipment_ids':len(ix),'detail_attempt_rows':len(details),'detail_ok':sum(x.get('status')!='FAILED' for x in details),'marker_attempt_rows':len(markers),'marker_coordinate_rows_screened':markers_ok,'geographic_qa':dict(issue),'by_category':{k:dict(v) for k,v in by_cat.items()},'response_update_years':dict(dates),'matched_distinct_coordinate_pairs':len({(r['longitude'],r['latitude']) for r in geo if r['geographic_qa']=='DECLARED_MUNICIPALITY_MATCH'}),'boundary_reference':'F207 GISCO LAU 2024 1:1M; screening only','routing_admission':False,'publication_authorized':False,'no_imputation':True}
for nm,v in [('summary.json',summary),('equipment_geo_qa.json',geo)]:(OUT/nm).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
out=OUT/'MN-CARTA-SOCIAL-QA.zip'
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as f:
 for n in ['summary.json','equipment_geo_qa.json']:f.write(OUT/n,n)
rt='mn-carta-social-qa-'+os.environ['GITHUB_RUN_ID']
gh('release','create',rt,'--repo',R,'--target',BR,'--prerelease','--title','Carta Social geographic screening','--notes','Private non-routing candidate QA. No source promotion.')
gh('release','upload',rt,str(out),str(OUT/'summary.json'),'--repo',R)
a=json.loads(gh('api',f'repos/{R}/releases/tags/{rt}'))['assets']
assert any(x['name']==out.name and x.get('digest')=='sha256:'+sha(out) for x in a)
print(json.dumps(summary,ensure_ascii=False),flush=True)

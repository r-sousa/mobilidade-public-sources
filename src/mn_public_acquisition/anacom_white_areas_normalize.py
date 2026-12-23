"""Read-back and exact-code territorial validation of the acquired ANACOM white-area polygons.
Source geometry retained unmodified; no building/population coverage, no interpolation.
"""
import collections,csv,gzip,hashlib,io,json,os,re,sqlite3,sys,unicodedata,zipfile,math
from pathlib import Path
from mn_public_acquisition.digital_icnf_historical import preserve,req,API,REPO
from mn_public_acquisition.digital_resistance_recovery import write_asset
from openpyxl import load_workbook
from shapely.geometry import Polygon,MultiPolygon
from shapely.validation import explain_validity
from shapely.ops import transform
from pyproj import Transformer
import geopandas as gpd
TAG='mn-preintake-digital-resistance-anacom-white-areas-20261223-2162fce60d274f8885b4'
ROOT='https://geo.anacom.pt/server/rest/services/publico/CoberturaQoS_Pub/MapServer/35'
ASSETS={'native':(930216792,'29180bbaa9ecae4fba8d96182c021d86a6631c9f873a48d8d51fee8600aaf33c'), 'attributes':(930217529,'ecb88bb593497c15b2c15742723b616f80018a81fa8d4917d8b003151c2fc256'), 'receipt':(930218634,'37d240dc9819bdf4d403f17cbbb469e8015ba6b4cea6ae2c7423579fa857a76c'),'manifest':(930218764,'0d34ab042a1b296540d37c62f2f14a4cb40bd6426fe42afa815e7d2fd3cb6fce'),'BGRI':(589463486,'3eb49fb9e262e9d6ccb4b493811b7e21e2bbb31b0afe1431851ddd459ad7f171'),'crosswalk':(917585085,'6faf778704f1a71a9bc56755e59a92ea3aae682362b8c76b9fb2ba238f2ecfe8')}
def sha(b):return hashlib.sha256(b).hexdigest()
def get(key):
 i,h=ASSETS[key];b=req('GET',f'{API}/repos/{REPO}/releases/assets/{i}',os.environ['MN_PRIVATE_SINK_TOKEN'],headers={'Accept':'application/octet-stream'}).content
 if sha(b)!=h:raise RuntimeError('asset_hash_mismatch_'+key)
 return b
def canon(x):return ''.join(c for c in unicodedata.normalize('NFKD',str(x).lower()) if c.isalnum() and not unicodedata.combining(c))
def csvb(rows):
 f=io.StringIO();w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows);return f.getvalue().encode()
def ji(v):return (json.dumps(v,ensure_ascii=False,indent=2)+'\n').encode()
def area_signed(r):return sum(r[i][0]*r[i+1][1]-r[i+1][0]*r[i][1] for i in range(len(r)-1))/2

def polygon(g):
 rings=g.get('rings');assert rings and all(len(r)>=4 and r[0]==r[-1] for r in rings)
 # ArcGIS exterior rings clockwise and interior ccw, independently verify containment.
 shells=[];holes=[]
 for r in rings:
  a=area_signed(r)
  if a==0:raise ValueError('zero_area_ring')
  (shells if a<0 else holes).append(r)
 if not shells:raise ValueError('no_clockwise_shell')
 shellpoly=[Polygon(r) for r in shells];assigned=[[] for r in shells]
 for r in holes:
  h=Polygon(r);matches=[i for i,p in enumerate(shellpoly) if p.covers(h)]
  if not matches:raise ValueError('uncontained_hole')
  assigned[min(matches,key=lambda i:shellpoly[i].area)].append(r)
 ps=[Polygon(r,assigned[i]) for i,r in enumerate(shells)];return ps[0] if len(ps)==1 else MultiPolygon(ps)

def run(w):
 assets=[];info={'producer':'ANACOM','source_release':TAG,'input_hashes':ASSETS,'territory_geography':'BGRI 2021 codes; municipality to NUTS 2024 via previously verified ENTI crosswalk. Historical target-area baseline, not actual coverage.','limitations':['Source has no count of uncovered buildings/dwellings per subsection; do not infer them from BGRI buildings/population.','NUTS II labels published with original geography; NUTS 2024 explicit join separately. No inferred zero for non-target polygons.','Published 81 municipalities/803 parishes in Norte are a cross-check, not imposed on source counts.']}
 def add(n,b,u,role,profile={},fmt='JSON'):assets.append(write_asset(w,n,b,u,fmt,role,profile))
 # Persist small exact source receipt and manifest into this release for provenance.
 orig=get('receipt');manifest=get('manifest');add('original-acquisition-receipt.json',orig,ROOT,'verified_source_receipt');add('original-batch-manifest.json',manifest,ROOT,'verified_source_receipt');rec=json.loads(orig);assert rec['state']=='ACQUIRED_VALIDATED'
 raw=get('attributes');rows=[json.loads(l) for l in gzip.decompress(raw).splitlines()];assert len(rows)==35082 and len({r['objectid'] for r in rows})==35082
 codes=collections.Counter(str(r['bgri2021']) for r in rows);info['national_distinct_codes']=len(codes);info['national_duplicate_code_count']=sum(v-1 for v in codes.values());info['source_region_features']=dict(collections.Counter(r['nutsii'] for r in rows));info['code_length_counts']=dict(collections.Counter(len(k) for k in codes))
 x=get('crosswalk');wb=load_workbook(io.BytesIO(x),read_only=True,data_only=True);rr=list(wb.active.values);assert rr[0][12]=='Código do Concelho';cross={}
 for r in rr[1:]:
  if r[0]!=2024 or not re.fullmatch(r'\d{4}',str(r[12])):continue
  k=str(r[12]);v={'dico':k,'municipality':r[13],'nuts2_2024':r[6],'nuts3_2024':r[8],'nuts3_name':r[9]};assert k not in cross or cross[k]==v;cross[k]=v
 assert len(cross)==308 and sum(r['nuts2_2024']=='PT11' for r in cross.values())==86
 # The mainland BGRI 2021 asset is unchanged and hash pinned. Query the GeoPackage attribute table without loading geometry.
 b=get('BGRI');withzip=zipfile.ZipFile(io.BytesIO(b));member=next(n for n in withzip.namelist() if n.upper().endswith('.GPKG'));path=w/'ref-bgri.gpkg'
 with withzip.open(member) as fi,path.open('wb') as fo:
  import shutil;shutil.copyfileobj(fi,fo,1024*1024)
 del b;withzip.close()
 con=sqlite3.connect(path);tabs=con.execute("select table_name from gpkg_contents where data_type='features'").fetchall();info['bgri_tables']=[x[0] for x in tabs];reference=None
 for (t,) in tabs:
  schema=list(con.execute('pragma table_info("'+t.replace('"','""')+'")'));fs=[r[1] for r in schema];info.setdefault('bgri_fields',{})[t]=fs;qt='"'+t.replace('"','""')+'"';print('BGRI_SCHEMA '+json.dumps({'table':t,'fields':[(r[1],r[2]) for r in schema]},ensure_ascii=False),flush=True)
  for _,col,typ,*_ in schema:
   if any(x in str(typ).upper() for x in ('BLOB','GEOMETRY','POLYGON','POINT')):continue
   qc='"'+col.replace('"','""')+'"';v=[str(r[0]) for r in con.execute('select '+qc+' from '+qt+' where '+qc+' is not null limit 32')]
   if not v or not all(re.fullmatch(r'\d{9,11}',a) for a in v):continue
   vals=[str(r[0]).zfill(11) for r in con.execute('select '+qc+' from '+qt) if r[0] is not None];vv=set(vals);matches=len(vv&set(codes));print('BGRI_CODE_CAND '+json.dumps({'column':col,'rows':len(vals),'unique':len(vv),'matches':matches}),flush=True)
   if len(vals)>80000 and len(vv)==len(vals) and all(re.fullmatch(r'\d{11}',a) for a in vals) and matches>25000:reference=vv;info['bgri_code_field']=col;break
  if reference:break
 con.close();path.unlink();assert reference,'exact BGRI identifier field not found; see schema and candidate diagnostics';info['bgri_mainland_distinct_codes']=len(reference)
 out=[];unmatched=[];norte=[];national_geo_count=collections.Counter()
 for r in rows:
  c=str(r['bgri2021']);d=c[:4];p=c[:6];z=cross.get(d);region=canon(r['nutsii']);valid_code=bool(re.fullmatch(r'\d{11}',c));is_norte=z is not None and z['nuts2_2024']=='PT11';exact=c in reference
  if not valid_code or z is None or (is_norte and not exact) or (region=='norte')!=is_norte:
   unmatched.append({'objectid':r['objectid'],'code':c,'source_nutsii':r['nutsii'],'dico':d,'municipality_match':bool(z),'bgri_mainland_match':exact,'nuts2024_norte':is_norte});continue
  out.append({**r,'dico':d,'dicofre_2021':p,'bgri2021_exact_mainland_match':exact,**z,'period':2023,'territorial_reference':'BGRI 2021; NUTS 2024'});national_geo_count[z['nuts2_2024']]+=1
  if is_norte:norte.append(out[-1])
 # Duplicate source IDs would obscure source subsection counts; aggregate distinct codes only and report duplicate diagnostics.
 assert norte and all(r['bgri2021_exact_mainland_match'] for r in norte);info['national_code_join_rows']=len(out);info['unmatched_rows']=len(unmatched);info['norte_source_features']=sum(canon(r['nutsii'])=='norte' for r in rows);info['norte_exact_code_rows']=len(norte);info['norte_distinct_subsections']=len({r['bgri2021'] for r in norte});info['norte_distinct_parishes']=len({r['dicofre_2021'] for r in norte});info['norte_distinct_municipalities']=len({r['dico'] for r in norte});info['norte_distinct_nuts3']=len({r['nuts3_2024'] for r in norte});info['norte_report_anchor_comparison']={'published_2023_municipalities':81,'published_2023_parishes':803,'difference_municipalities':info['norte_distinct_municipalities']-81,'difference_parishes':info['norte_distinct_parishes']-803}
 # Internal use joins, no raw underlying address-level details (none in source). Numeric fields only distinct subsection counts.
 add('norte-subsections.csv.gz',gzip.compress(csvb(norte),mtime=0),ROOT,'derived_exact_bgri2021_geocode_join',{'rows':len(norte),'unique_subsections':info['norte_distinct_subsections']},'GZIP')
 if unmatched:add('national-join-unmatched.csv',csvb(unmatched),ROOT,'technical_unmatched_territorial_diagnostics',{'rows':len(unmatched)},'CSV')
 allsummary={}
 for level,k in [('parish','dicofre_2021'),('municipality','dico'),('nuts3','nuts3_2024'),('nuts2','nuts2_2024')]:
  groups=collections.defaultdict(list)
  for r in norte:groups[r[k]].append(r)
  outrows=[]
  for code,ls in sorted(groups.items()):
   z=ls[0];label='; '.join(sorted({str(r['freguesia']) for r in ls})) if level=='parish' else z['municipality'] if level=='municipality' else z['nuts3_name'] if level=='nuts3' else 'Norte';outrows.append({'geo_code':code,'geo_name':label,'geo_level':level,'period':2023,'nuts_vintage':2024 if level.startswith('nuts') else None,'bgri_vintage':2021,'target_subsections':len({r['bgri2021'] for r in ls}),'target_parishes':len({r['dicofre_2021'] for r in ls}),'target_municipalities':len({r['dico'] for r in ls}),'source_features':len(ls),'scope':'Target areas eligible in 2023, not present-day unserved buildings or resident population'})
  assert sum(r['target_subsections'] for r in outrows)==info['norte_distinct_subsections'];allsummary[level]=outrows;add('norte-'+level+'-target-areas.csv',csvb(outrows),ROOT,'derived_exact_code_territorial_summary',{'rows':len(outrows),'target_subsections':info['norte_distinct_subsections'],'level':level},'CSV')
 info['nuts3_summary']=allsummary['nuts3']
 # Decode and assess exact producer native polygon pages; no silent repair. GPKG only where geometry checks pass.
 zipb=get('native');z=zipfile.ZipFile(io.BytesIO(zipb));layer=next(x for x in rec['layers'] if x['id']==35);pm={p['page']:p for p in layer['pages']};assert set(z.namelist())==set(pm);geo_by_oid={r['objectid']:r for r in norte};geometry_good=[];geo_invalid=[];national_invalid=collections.Counter();national_oids=set();tr=Transformer.from_crs(4326,3763,always_xy=True).transform
 for filename in sorted(z.namelist()):
  b=z.read(filename);assert sha(b)==pm[filename]['sha256'];j=json.loads(b);assert j.get('spatialReference',{}).get('wkid')==4326 and len(j['features'])==pm[filename]['rows']
  for feat in j['features']:
   a=feat['attributes'];oid=a['objectid'];assert oid not in national_oids;national_oids.add(oid)
   try:
    g=polygon(feat['geometry'])
    if g.is_empty or not g.is_valid:raise ValueError(explain_validity(g))
    if oid in geo_by_oid:
     p=transform(tr,g)
     if p.is_empty or not p.is_valid or p.area<=0:raise ValueError('projected_geometry_invalid')
     r=geo_by_oid[oid];geometry_good.append({**r,'source_area_m2':p.area,'geometry':p})
   except Exception as e:
    national_invalid[str(e).split('[')[0][:80]]+=1
    if oid in geo_by_oid:geo_invalid.append({'objectid':oid,'bgri2021':a['bgri2021'],'reason':str(e)[:160]})
 assert national_oids=={x['objectid'] for x in rows};info['national_geometry_qa_valid']=len(national_oids)-sum(national_invalid.values());info['national_geometry_qa_invalid']=dict(national_invalid);info['norte_geometry_qa_valid']=len(geometry_good);info['norte_geometry_qa_invalid']=len(geo_invalid)
 if geo_invalid:add('norte-native-geometry-invalid.csv',csvb(geo_invalid),ROOT,'technical_geometry_diagnostics',{'rows':len(geo_invalid)},'CSV')
 if geometry_good:
  gf=gpd.GeoDataFrame(geometry_good,geometry='geometry',crs='EPSG:3763');p=w/'norte-target-areas-2023.gpkg';gf.to_file(p,layer='target_subsections',driver='GPKG',engine='pyogrio');g2=gpd.read_file(p,layer='target_subsections',engine='pyogrio');assert len(g2)==len(gf) and g2.crs.to_epsg()==3763 and g2.geometry.is_valid.all();add(p.name,p.read_bytes(),ROOT,'derived_verified_native_polygon_projection',{'rows':len(gf),'epsg':3763,'invalid_excluded':len(geo_invalid)},'GPKG')
 info['state']='ACQUIRED_VALIDATED';info['canonical_admission_delta']=0;info['public_delivery_authorized']=False
 print('WHITE_NORMALIZATION '+json.dumps({k:v for k,v in info.items() if k not in ('bgri_fields','input_hashes')},ensure_ascii=False),flush=True);add('white-areas-normalization-receipt.json',ji(info),ROOT,'technical_receipt');return assets,info
if __name__=='__main__':preserve('anacom-white-areas-normalized-20261223',run)

#!/usr/bin/env python3
"""User-authorized F68 edition refresh: official COS2025, private archival only."""
import os,sys,subprocess,pathlib,hashlib,zipfile,json,sqlite3,struct,datetime,base64,urllib.request,urllib.error,time,math,shutil
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-f68-cos2025';P.mkdir(exist_ok=True)
URL='https://geo2.dgterritorio.gov.pt/cos/S2/COS2025/COS2025v1-S2-gpkg.zip'
SIZE=876190334;SHA='220bbdc5a25fa2bf927de37479314eb082a9cffcc2f5a6d644702795493e3f04'
REPO='r-sousa/EU-transp-weekly'; BRANCH='mobilidade-norte-recovery-20260919'
TAG='mn-f68-cos2025-original-220bbdc5a25fa2bf'
RUN=os.environ['GITHUB_RUN_ID']; CODE=os.environ['GITHUB_SHA']; TOKEN=os.environ['MN_PRIVATE_SINK_TOKEN']
BASE='statistics/source-sets/F68/editions/COS2025v1-S2'
API='https://api.github.com/repos/'+REPO
DATE=lambda:datetime.datetime.now(datetime.timezone.utc).isoformat()
def sha(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 return h.hexdigest()
def js(obj):return (json.dumps(obj,indent=2,ensure_ascii=False)+'\n').encode()
def call(method,path,body=None):
 req=urllib.request.Request(API+path,method=method,headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'MN-F68-2025-private'},data=js(body) if body is not None else None)
 with urllib.request.urlopen(req,timeout=120) as r:return json.load(r)
def run(*a,**kw):return subprocess.run(a,check=True,**kw)
def gh(*a,**kw):
 env=os.environ.copy();env['GH_TOKEN']=TOKEN
 return run('gh',*a,env=env,**kw)
def info(p):
 with sqlite3.connect(f'file:{p}?mode=ro',uri=True) as db:
  qc=db.execute('PRAGMA quick_check').fetchone()[0];assert qc=='ok'
  rows=db.execute("select table_name,column_name,srs_id,geometry_type_name from gpkg_geometry_columns").fetchall()
  layer=[x for x in rows if x[0].lower()=='cos2025v1'];assert len(layer)==1;tbl,col,srs,geomtype=layer[0];assert srs==3763
  fields=[x[1] for x in db.execute(f'pragma table_info("{tbl}")')];fmap={x.lower():x for x in fields}
  req=['cos25v1_n1_c','cos25v1_n1_l','cos25v1_n4_c','cos25v1_n4_l'];assert all(x in fmap for x in req),fields
  n=db.execute(f'SELECT count(*) from "{tbl}"').fetchone()[0]
  assert n>0
  bad=empty=0;counts={}
  for (geom,) in db.execute(f'SELECT "{col}" from "{tbl}"'):
   if not geom or len(geom)<8 or geom[:2]!=b'GP' or struct.unpack('<i' if geom[3]&1 else '>i',geom[4:8])[0]!=3763:bad+=1
   elif geom[3]&16:empty+=1
  assert bad==0 and empty==0,(bad,empty)
  for key in ['cos25v1_n1_c','cos25v1_n4_c']:
   code=fmap[key];counts[key]={str(k):v for k,v in db.execute(f'SELECT "{code}",count(*) FROM "{tbl}" GROUP BY "{code}"')}
   assert 'None' not in counts[key]
  return dict(layer=tbl,crs='EPSG:3763',geometry_type=geomtype,features=n,fields=fields,quick_check=qc,invalid_geometry_headers=bad,empty_geometry_headers=empty,class_counts=counts,bytes=p.stat().st_size,sha256=sha(p))
def split(p,label):
 parts=[];off=0;partsize=320*1024*1024
 with open(p,'rb') as f:
  while True:
   b=f.read(partsize)
   if not b:break
   out=P/f'{label}.part{len(parts)+1:03}'
   out.write_bytes(b);parts.append(dict(name=out.name,bytes=len(b),sha256=hashlib.sha256(b).hexdigest(),offset=off));off+=len(b)
 assert off==p.stat().st_size
 return dict(filename=label,bytes=off,sha256=sha(p),parts=parts)
def contents(path,head):
 obj=call('GET','/contents/'+path+'?ref='+head)
 return json.loads(base64.b64decode(obj['content'])),obj['sha']
def publish_registry(receipt):
 # Atomic private metadata-only commit; preserve old exact edition manifest, no new F.
 head=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
 m,oldblob=contents('statistics/source-sets/F68/manifest.json',head)
 assert m['source_set_id']=='F68'
 if m.get('current_edition')=='COS2025v1-S2':
  assert m['preservation']['raw_member']['sha256']==SHA
  return head
 prior={'producer':m['producer'],'source':m['source'],'preservation':m['preservation'],'extraction':m.get('extraction'),'runtime_overlay':m.get('runtime_overlay'),'rights':m['rights'],'manifest_blob_sha':oldblob}
 editions=m.get('editions',{});editions.setdefault('COS2023v1-S2',prior)
 m['current_edition']='COS2025v1-S2'
 m['producer']={**m['producer'],'producer_title':'COS2025v1 — S2'}
 m['source']={**m['source'],'endpoints':[m['source']['landing_url'],URL],'confirmed_period':'COS2025v1-S2 (2025 reference); COS2023v1-S2 historical retained','variables':['native DGT land-use polygons and all COS2025v1-S2 attributes'],'acquisition_scope':'Complete Portugal mainland archive; source-native selection of polygons intersecting F18 Norte/Centro routing envelope + 2 km projected margin; not exact administrative Norte boundary.','limitations':'Different 2025 vs 2023 nomenclatures; review edition-specific codebook. Source structural QA does not prove full topological validity. Land use is not observed congestion or circulation speed.'}
 m['preservation']={'audit_date':receipt['completed_at'][:10],'audit_status':'PASS_EXACT_PRIVATE_COS2025_ARCHIVE_AND_ROUTING_HALO_EXTRACTION','private_preservation':True,'release_tags':[TAG],'release_urls':[receipt['release_url']],'release_assets':receipt['release_assets'],'raw_member':{'name':receipt['original']['filename'],'bytes':receipt['original']['bytes'],'sha256':receipt['original']['sha256'],'native_gpkg':receipt['native']},'routing_halo_extraction':receipt['extraction'],'receipt':BASE+'/acquisition-receipt.json','reassembly_manifest_asset':'F68-COS2025-reassembly.json','next_action':'Qualify version-specific COS class crosswalk and road context; compare F18 scenario methodology. No source-publication or canonical observation admission.'}
 m['extraction']={'state':'SOURCE_NATIVE_PRIVATE_PRESERVED_QA_PASS',**receipt['extraction'],'administrative_membership_claimed':False,'source_geometries_clipped_or_simplified':False,'semantic_normalization_admitted':False,'canonical_observation_delta':0,'canonical_spatial_feature_delta':0}
 editions['COS2025v1-S2']={'producer':m['producer'],'source':m['source'],'preservation':m['preservation'],'extraction':m['extraction'],'rights':m['rights']}
 m['editions']=editions
 m['runtime_overlay']={'branch':BRANCH,'historical_runtime_overlay_edition':'COS2023v1-S2'}
 m['runtime_overlay']['cos2025_edition_refresh']={'state':'SOURCE_NATIVE_PRIVATE_PRESERVED_QA_PASS','receipt':BASE+'/acquisition-receipt.json','source_reacquisition_required':False,'canonical_spatial_feature_delta':0,'canonical_statistical_observation_delta':0,'consumer_ready_scope':'Exact original archive and routing halo source-native polygons; not road speed factors.'}
 m['project_reuse']['current_edition']='COS2025v1-S2';m['project_reuse']['lookup_path']=BASE+'/acquisition-receipt.json'
 files={'statistics/source-sets/F68/manifest.json':js(m),BASE+'/acquisition-receipt.json':js(receipt)}
 for path in ['statistics/source-sets/index.json','statistics/catalogue-current.json']:
  obj,_=contents(path,head);obj['f68_cos2025_edition_update']={'source_set_id':'F68','current_edition':'COS2025v1-S2','historical_edition':'COS2023v1-S2','receipt':BASE+'/acquisition-receipt.json','release_tag':TAG,'source_sets_delta':0,'normalized_statistical_observations_delta':0,'normalized_spatial_features_delta':0,'publication_authorized':False}
  files[path]=js(obj)
 # Current register entry prepended without rewriting historical checkpoints.
 path='statistics/CURRENT-REGISTRY.md';reg=call('GET','/contents/'+path+'?ref='+head)
 s=base64.b64decode(reg['content']).decode()
 note=f"## F68 — COS2025 edition refresh — {receipt['completed_at'][:10]}\n\nF68 now resolves to COS2025v1-S2, the complete original mainland archive and a source-native F18 routing-envelope extraction ({receipt['native']['features']:,} original polygons; {receipt['extraction']['native_selected_features']:,} selected polygons). COS2023 remains a separately preserved historical edition. [Receipt](source-sets/F68/editions/COS2025v1-S2/acquisition-receipt.json). Source identity, canonical statistical/spatial counts and public publication rights unchanged. COS is land use, not observed traffic or speed.\n\n"
 files[path]=s.replace('# Mobilidade Norte — current source registry\n\n','# Mobilidade Norte — current source registry\n\n'+note,1).encode()
 elems=[]
 for path,b in files.items():
  g=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
  sh=call('POST','/git/blobs',{'content':base64.b64encode(b).decode(),'encoding':'base64'})['sha'];assert sh==g
  elems.append(dict(path=path,mode='100644',type='blob',sha=sh))
 tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+head)['tree']['sha'],'tree':elems})['sha']
 c=call('POST','/git/commits',{'message':'F68: preserve and register COS2025 original and F18 routing envelope','tree':tree,'parents':[head]})['sha']
 assert call('GET','/git/ref/heads/'+BRANCH)['object']['sha']==head,'branch advanced; preserve release and retry metadata reconciliation only'
 call('PATCH','/git/refs/heads/'+BRANCH,{'sha':c,'force':False})
 assert call('GET','/git/ref/heads/'+BRANCH)['object']['sha']==c
 for e in elems:
  obj=call('GET','/contents/'+e['path']+'?ref='+c);assert obj['sha']==e['sha']
 return c
def main():
 assert TOKEN, 'Private sink token unavailable'
 repo=call('GET','');assert repo['private'] is True,'Sink must be private'
 print('F68 acquisition starting; exact pinned DGT national COS2025 archive.',flush=True)
 start=DATE();archive=P/'COS2025v1-S2-gpkg.zip'
 run('curl','--fail','--silent','--show-error','--location','--retry','2','--retry-delay','20','--connect-timeout','100','--max-time','1200','--ipv4','--output',str(archive),URL)
 assert archive.stat().st_size==SIZE and sha(archive)==SHA,'Source edition identity mismatch'
 print('Original 876190334 bytes and SHA256 verified.',flush=True)
 with zipfile.ZipFile(archive) as z:
  assert z.testzip() is None
  members=[m for m in z.infolist() if m.filename.lower().endswith('.gpkg') and not m.is_dir()]
  assert len(members)==1 and members[0].file_size<9000000000
  gpkg=P/pathlib.Path(members[0].filename).name
  with z.open(members[0]) as src,open(gpkg,'wb') as dst:shutil.copyfileobj(src,dst,8*1024*1024)
  assert gpkg.stat().st_size==members[0].file_size
 native=info(gpkg);print('Native features:',native['features'],flush=True)
 # Densify bbox perimeter before transformation to PT-TM06; 2 km margin.
 minx,miny,maxx,maxy=-9.8,38.9,-6.0,42.3
 coords=[]
 for i in range(101):
  x=minx+(maxx-minx)*i/100;y=miny+(maxy-miny)*i/100
  coords += [(x,miny),(x,maxy),(minx,y),(maxx,y)]
 pr=run('gdaltransform','-s_srs','EPSG:4326','-t_srs','EPSG:3763',input=''.join(f'{x} {y}\n' for x,y in coords),text=True,capture_output=True)
 xy=[list(map(float,x.split()[:2])) for x in pr.stdout.splitlines() if x.strip()];assert len(xy)==len(coords)
 bbox=[math.floor(min(x[0] for x in xy)-2000),math.floor(min(x[1] for x in xy)-2000),math.ceil(max(x[0] for x in xy)+2000),math.ceil(max(x[1] for x in xy)+2000)]
 out=P/'COS2025v1-S2-F18-routing-halo.gpkg'
 run('ogr2ogr','-f','GPKG',str(out),str(gpkg),native['layer'],'-spat',*map(str,bbox),'-preserve_fid','-lco','SPATIAL_INDEX=YES')
 ext=info(out);assert ext['features']<=native['features'] and ext['features']>10000
 # Verify selection is exact against native RTree overlap query (OGR may additionally exclude geometries nonintersecting rectangle; record counts).
 with sqlite3.connect(f'file:{gpkg}?mode=ro',uri=True) as db:
  tbl,col,_,_=db.execute("select table_name,column_name,srs_id,geometry_type_name from gpkg_geometry_columns where lower(table_name)='cos2025v1'").fetchone()
  rtree=f'rtree_{tbl}_{col}';n=db.execute(f'SELECT count(*) FROM "{rtree}" WHERE maxx>=? AND maxy>=? AND minx<=? AND miny<=?',bbox).fetchone()[0]
  assert ext['features']<=n
 print('Routing halo source-native selection:',ext['features'],'bbox candidates',n,flush=True)
 extractzip=P/'COS2025v1-S2-F18-routing-halo.gpkg.zip'
 run('zip','-1','-j',str(extractzip),str(out),stdout=subprocess.DEVNULL)
 original=split(archive,'F68-COS2025v1-S2-source.zip');extracted=split(extractzip,'F68-COS2025v1-S2-F18-routing-halo.gpkg.zip')
 extract={'extent_wgs84':[-9.8,38.9,-6.0,42.3],'projected_bbox_3763':bbox,'margin_m':2000,'scope':'Intersecting whole native polygons, not exact Norte administrative area; routing halo incl Centre; not clipped or simplified','native_selected_features':ext['features'],'native_rtree_bbox_candidates':n,'native_gpkg':ext,'archive':extracted}
 manifest={'original':original,'extraction':extract,'source_url':URL,'native':native}
 man=P/'F68-COS2025-reassembly.json';man.write_bytes(js(manifest))
 parts=[P/x['name'] for x in original['parts']+extracted['parts']]+[man]
 target=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
 try:
  rel=call('GET','/releases/tags/'+TAG)
  # Retry uses immutable existing verified artifact; do not overwrite different bytes.
  print('Existing private release detected; verifying exact assets before registration.',flush=True)
 except urllib.error.HTTPError as ex:
  if ex.code!=404:raise
  gh('release','create',TAG,'--repo',REPO,'--target',target,'--draft','--title','F68 — COS2025v1-S2 original + F18 routing halo','--notes','Private preservation, official DGT COS2025 source. No public release or canonical spatial/statistical admission.')
  rel=None
 # Upload only missing assets; never clobber.
 if rel is None:
  rel=json.loads(gh('release','view',TAG,'--repo',REPO,'--json','assets,isDraft,url',capture_output=True,text=True).stdout)
 existing={x['name'] for x in rel.get('assets',[])}
 for p in parts:
  if p.name not in existing:gh('release','upload',TAG,str(p),'--repo',REPO)
 # Mandatory independent remote byte readback; remove each temporary downloaded file after verification.
 verify=P/'verify';verify.mkdir(exist_ok=True)
 for p in parts:
  gh('release','download',TAG,'--repo',REPO,'--pattern',p.name,'--dir',str(verify),'--clobber')
  q=verify/p.name;assert q.stat().st_size==p.stat().st_size and sha(q)==sha(p),p.name
  q.unlink();print('Verified remote asset:',p.name,flush=True)
 # This is a private repository; release remains private even after removing draft state.
 gh('release','edit',TAG,'--repo',REPO,'--draft=false')
 rel=call('GET','/releases/tags/'+TAG)
 assetmap={x['name']:x for x in rel['assets']}
 assets=[dict(name=p.name,asset_id=assetmap[p.name]['id'],bytes=p.stat().st_size,sha256=sha(p),readback='PASS') for p in parts]
 receipt={'source_set_id':'F68','edition':'COS2025v1-S2','source_url':URL,'acquisition_started_at':start,'completed_at':DATE(),'source_reference_year':2025,'source_code_commit':CODE,'run_id':RUN,'state':'PASS_EXACT_PRIVATE_ARCHIVE_AND_F18_ROUTING_HALO','original':original,'native':native,'extraction':extract,'release_url':rel['html_url'],'release_id':rel['id'],'release_assets':assets,'attribution':'Direção-Geral do Território (DGT), COS2025v1-S2','historical_edition_retained':'COS2023v1-S2','canonical_spatial_feature_delta':0,'canonical_statistical_observation_delta':0,'public_delivery_authorized':False}
 commit=publish_registry(receipt)
 print('F68 COS2025 REGISTERED; private commit:',commit,'receipt:',BASE+'/acquisition-receipt.json',flush=True)
if __name__=='__main__':main()

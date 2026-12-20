#!/usr/bin/env python3
"""Public INFARMED Licenciamento+ registry search and detail; capture only institutional identifiers, address, geometry."""
import os,time,re,json,hashlib,zipfile,subprocess,pathlib,urllib.request,urllib.parse,urllib.error,http.cookiejar,unicodedata,base64,gzip
from lxml import html,etree
from shapely import make_valid
from shapely.geometry import shape,Point
from shapely.ops import unary_union
from collections import defaultdict,Counter
from pyproj import Transformer
U='https://extranet.infarmed.pt/LicenciamentoMais-fo/pages/public/listaFarmacias.xhtml'
REPO='r-sousa/EU-transp-weekly';BRANCH='mobilidade-norte-recovery-20260919';PIN='94978e62c8ab604b0210ffd1e82f11ab7f478b7b'
F207='statistics/recovery-20260920/mn-intake/CP32-P008/gisco/LAU_RG_01M_2024_3035_PT.geojson.gz'
DIST={'01':'Aveiro','03':'Braga','04':'Bragança','09':'Guarda','13':'Porto','16':'Viana do Castelo','17':'Vila Real','18':'Viseu'}
MUNS=json.loads(pathlib.Path(__file__).with_name('mn_carta_norte_municipalities.json').read_text())
P=pathlib.Path('infarmed-output');P.mkdir(exist_ok=True)
RUN=os.environ.get('GITHUB_RUN_ID','local');TAG='mn-infarmed-pharmacies-candidate-'+RUN
op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
last=0;last_cp=0;attempts=[];statuses=[];rows=[];release_ready=False;checkpoint_seq=0
def norm(x):return re.sub(r'[^a-z0-9]','',unicodedata.normalize('NFKD',str(x)).encode('ascii','ignore').decode().lower())
def gh(*args):return subprocess.check_output(['gh',*args])
def get(u,d=None,kind='GET',key=''):
 global last
 for i in range(3):
  time.sleep(max(0,2.5-(time.monotonic()-last)));t=time.time()
  try:
   h={'User-Agent':'Mozilla/5.0','Accept':'*/*'}
   if d is not None:h.update({'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8','Faces-Request':'partial/ajax','X-Requested-With':'XMLHttpRequest','Referer':U})
   with op.open(urllib.request.Request(u,headers=h,data=urllib.parse.urlencode(d).encode() if d is not None else None),timeout=40) as r:
    b=r.read();attempts.append(dict(kind=kind,key=key,attempt=i+1,http=r.status,bytes=len(b),sha256=hashlib.sha256(b).hexdigest(),seconds=round(time.time()-t,3),utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())));return b
  except Exception as e:
   c=getattr(e,'code',None);attempts.append(dict(kind=kind,key=key,attempt=i+1,http=c,error=str(e)[:160],seconds=round(time.time()-t,3)))
   if c not in (None,429,500,502,503,504):break
   h=getattr(e,'headers',None);ra=h.get('Retry-After','') if h else '';time.sleep(max(10*2**i,int(ra) if ra.isdigit() else 0))
  finally:last=time.monotonic()
 raise RuntimeError('REQUEST_FAILED')
def load_boundaries():
 b=base64.b64decode(gh('api',f'repos/{REPO}/contents/{F207}?ref={PIN}','--jq','.content'))
 assert hashlib.sha256(b).hexdigest()=='c74ddefc467a3b356efcf96602661098991596d8008c2db600bb3e1757dbe473'
 g=defaultdict(list)
 for f in json.loads(gzip.decompress(b))['features']:
  g[f['properties']['GISCO_ID'][3:7]].append(make_valid(shape(f['geometry'])))
 return {k:unary_union(g[k]) for k in g}
def save(name,v):(P/name).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def checkpoint(stage,force=False):
 global last_cp
 if not force and time.time()-last_cp<300:return
 sc={'stage':stage,'municipalities':86,'municipalities_attempted':len(statuses),'municipalities_complete':sum(s['status']=='OK' for s in statuses),'reported_rows_complete_municipalities':sum(s.get('reported_count',0) for s in statuses if s['status']=='OK'),'records':len(rows),'detail_coordinate_rows':sum(r.get('latitude') is not None and r.get('longitude') is not None for r in rows),'geo_qa':dict(Counter(r.get('geographic_qa','NOT_ATTEMPTED') for r in rows)),'requests':len(attempts),'publication_authorized':False,'routing_admission':False,'no_owner_nif_or_technical_director_collected':True}
 for n,v in [('status.json',sc),('municipalities.json',statuses),('pharmacy_rows.json',rows),('request_receipts.json',attempts)]:save(n,v)
 global release_ready,checkpoint_seq
 checkpoint_seq+=1
 z=pathlib.Path(f'MN-INFARMED-PHARMACIES-CHECKPOINT-{checkpoint_seq:04d}-{len(statuses):03d}-{"terminal" if force else "interim"}.zip')
 with zipfile.ZipFile(z,'w',zipfile.ZIP_DEFLATED) as a:
  for f in P.glob('*.json'):a.write(f,f.name)
 digest='sha256:'+hashlib.sha256(z.read_bytes()).hexdigest()
 last_cp=time.time()
 def release_data():
  return json.loads(gh('api',f'repos/{REPO}/releases/tags/{TAG}'))
 for i in range(6):
  try:
   if not release_ready:
    try:release_data()
    except subprocess.CalledProcessError:
     gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','INFARMED pharmacy acquisition '+RUN,'--notes','Private cumulative candidate checkpoints, immutable sequential names. No routing or publication admission.')
    release_ready=True
   rel=release_data()
   assets=[a for a in rel.get('assets',[]) if a.get('name')==z.name]
   if assets:
    a=assets[0]
    if a.get('digest')==digest and a.get('size')==z.stat().st_size:
     print(json.dumps(sc|{'checkpoint_asset':z.name,'readback':'DIGEST_VERIFIED'}),flush=True);return
    # Never delete or overwrite an incomplete asset; retry under a unique name.
    new=z.with_name(z.stem+f'-retry{i}'+z.suffix);z.rename(new);z=new
   gh('release','upload',TAG,str(z),'--repo',REPO)
   rel=release_data()
   a=next(a for a in rel.get('assets',[]) if a.get('name')==z.name)
   if a.get('digest')!=digest or a.get('size')!=z.stat().st_size:raise RuntimeError('CHECKPOINT_DIGEST_NOT_VERIFIED')
   print(json.dumps(sc|{'checkpoint_asset':z.name,'readback':'DIGEST_VERIFIED'}),flush=True);return
  except Exception as e:
   print(json.dumps({'stage':'PRIVATE_CHECKPOINT_RETRY','attempt':i+1,'error':str(e)[:250]}),flush=True)
   time.sleep(min(60,5*2**i))
 print(json.dumps(sc|{'checkpoint_asset':z.name,'readback':'UPLOAD_FAILED_PRESERVED_PREVIOUS_CHECKPOINTS'}),flush=True)
 if force:raise RuntimeError('FINAL_PRIVATE_CHECKPOINT_UPLOAD_FAILED')
def query(m,zones,tx):
 code=m['municipality_code'];name=m['municipality'];dist=DIST[code[:2]]
 root=html.fromstring(get(U,kind='FORM',key=code).decode('utf-8'));form=root.xpath('//form[@id="listPharmacyForm"]')[0]
 d={e.get('name'):e.get('value','') for e in form.xpath('.//input[@name]') if e.get('type') not in ('submit','button')}
 for sel in form.xpath('.//select[@name]'):
  z=sel.xpath('./option[@selected]/@value');d[sel.get('name')]=z[0] if z else sel.xpath('./option/@value')[0]
 for key,want in [('district_input',dist),('county_input',name)]:
  sel=form.xpath('.//select[@name=$n]',n='listPharmacyForm:'+key)[0]; opts=[o.get('value') for o in sel.xpath('./option') if norm(o.text_content())==norm(want)]
  if len(opts)!=1:raise RuntimeError('MUNICIPALITY_FIELD_UNRESOLVED '+name)
  d['listPharmacyForm:'+key]=opts[0]
 action=urllib.parse.urljoin(U,form.get('action'))
 def ajax(target,render,kind,key,extra=None,execute=None):
  dat=d|{'javax.faces.partial.ajax':'true','javax.faces.source':target,'javax.faces.partial.execute':execute or target,'javax.faces.partial.render':render,target:target}
  if extra:dat.update(extra)
  x=etree.fromstring(get(action,dat,kind,key));vs=x.xpath('//update[contains(@id,"javax.faces.ViewState")]')
  if vs and vs[0].text:d['javax.faces.ViewState']=vs[0].text
  return x
 target='listPharmacyForm:resultsTable'
 x=ajax('listPharmacyForm:searchButton',target+' listPharmacyForm:exportResultsButton','SEARCH',code,execute='@all')
 def table(x):
  up=x.xpath('//update[@id=$id]',id=target)
  if not up or not up[0].text:raise RuntimeError('SEARCH_OR_PAGE_RESPONSE_MISSING')
  return html.fromstring(up[0].text)
 h=table(x);rr=h.xpath('//tbody/tr');scr=' '.join(h.xpath('//script/text()'));count=re.search(r'rowCount:(\d+)',scr)
 if count:n=int(count.group(1))
 elif 'Sem resultados' in h.text_content():n=0
 else:raise RuntimeError('SOURCE_RESULT_COUNT_MISSING')
 allrows=[]
 for start in range(0,n,10):
  if start:
   x=ajax(target,target,'PAGINATION',code+'-'+str(start),{target+'_pagination':'true',target+'_first':start,target+'_rows':10,target+'_encodeFeature':'true'})
   h=table(x)
  for tr in h.xpath('//tbody/tr'):
   td=[t.text_content().strip() for t in tr.xpath('./td')]
   if len(td)<14:raise RuntimeError('SCHEMA')
   link=tr.xpath('.//a[contains(@id,"consultResult")]/@id')
   if not link or norm(td[9])!=norm(name):raise RuntimeError('ROW_IDENTITY_CONFLICT')
   rec={'municipality_code':code,'nuts3':m['nuts3'],'pharmacy_name':td[1],'license_number':td[4],'address':td[5],'postcode':td[6],'locality':td[7],'district':td[8],'source_municipality':td[9],'parish':td[10],'license_status_literal':td[13],'latitude':None,'longitude':None,'geographic_qa':'DETAIL_NOT_ATTEMPTED'}
   try:
    x=ajax(link[0],'pharmacyDetailsForm','DETAIL',code+'-'+td[4]);upd=x.xpath('//update[@id="pharmacyDetailsForm"]')
    if not upd:raise RuntimeError('DETAIL_MISSING')
    det=html.fromstring(upd[0].text)
    la=det.xpath('//input[@id="pharmacyDetailsForm:latitude"]/@value');lo=det.xpath('//input[@id="pharmacyDetailsForm:longitude"]/@value')
    if not la or not lo or not la[0] or not lo[0]:rec['geographic_qa']='MISSING_COORDINATES'
    else:
     lat=float(la[0].replace(',','.'));lon=float(lo[0].replace(',','.'));rec.update(latitude=lat,longitude=lon)
     if not(-90<=lat<=90 and -180<=lon<=180):rec['geographic_qa']='INVALID_COORDINATES'
     else:
      pt=Point(*tx.transform(lon,lat));distm=zones[code].distance(pt);rec['distance_to_declared_municipality_m']=distm;rec['geographic_qa']='DECLARED_NORTE_SPATIAL_MATCH' if zones[code].intersects(pt) else ('BOUNDARY_REVIEW' if distm<=1000 else 'COORDINATE_CONFLICT')
   except Exception as e:rec.update(geographic_qa='DETAIL_FAILED',detail_error=str(e))
   allrows.append(rec)
 if len(allrows)!=n or len({r['license_number'] for r in allrows})!=n:raise RuntimeError('LIST_COUNT_OR_LICENSE_RECONCILIATION_FAILED')
 return n,allrows
def resume():
 # Immutable terminal checkpoint. Verify exact release asset hash before reuse.
 tag='mn-infarmed-pharmacies-candidate-50572710371'
 name='MN-INFARMED-PHARMACIES-CHECKPOINT-0005-031-terminal.zip'
 rel=json.loads(gh('api',f'repos/{REPO}/releases/tags/{tag}'))
 asset=next(a for a in rel['assets'] if a['name']==name)
 p=pathlib.Path('resume.zip')
 gh('release','download',tag,'--repo',REPO,'--pattern',name,'--output',str(p))
 digest=hashlib.sha256(p.read_bytes()).hexdigest()
 assert asset.get('digest')=='sha256:'+digest and p.stat().st_size==asset['size']
 with zipfile.ZipFile(p) as z:
  sc=json.loads(z.read('status.json'));old=json.loads(z.read('municipalities.json'));rr=json.loads(z.read('pharmacy_rows.json'));ar=json.loads(z.read('request_receipts.json'))
 assert sc['municipalities_complete']==20 and len(rr)==102 and len(old)==31
 ok={s['municipality_code'] for s in old if s['status']=='OK'}
 assert len(ok)==20 and all(r['municipality_code'] in ok for r in rr)
 assert len({(r['municipality_code'],r['license_number']) for r in rr})==len(rr)
 statuses.extend(s for s in old if s['status']=='OK');rows.extend(rr);attempts.extend(ar)
 save('resume_provenance.json',{'source_release':tag,'source_asset':name,'sha256':digest,'previous_municipalities':old,'reused_successful_municipalities':len(ok),'reused_records':len(rr)})
 print(json.dumps({'stage':'RESUMED_VERIFIED','completed':len(ok),'records':len(rr),'previous_failure_types':dict(Counter(s.get('error','UNKNOWN') for s in old if s['status']!='OK')),'previous_sha256':digest},ensure_ascii=False),flush=True)
 return ok
def main():
 ok=resume();zones=load_boundaries();tx=Transformer.from_crs(4326,3035,always_xy=True);consecutive=0
 checkpoint('RESUMED_VERIFIED')
 for m in MUNS:
  if m['municipality_code'] in ok:continue
  try:
   n,a=query(m,zones,tx);rows.extend(a);statuses.append({'municipality_code':m['municipality_code'],'status':'OK','reported_count':n,'detail_failures':sum(r['geographic_qa']=='DETAIL_FAILED' for r in a)});consecutive=0
  except Exception as e:
   err=str(e)[:200];statuses.append({'municipality_code':m['municipality_code'],'status':'FAILED','error':err})
   print(json.dumps({'stage':'MUNICIPALITY_FAILED','municipality_code':m['municipality_code'],'error':err},ensure_ascii=False),flush=True)
   # Explicit municipality-specific reconciliation/schema problems must not be interpreted as zero.
   # Unexplained or transport failures retain a circuit breaker.
   if any(x in err for x in ('MUNICIPALITY_FIELD_UNRESOLVED','ROW_IDENTITY_CONFLICT','LIST_COUNT_OR_LICENSE_RECONCILIATION_FAILED','SOURCE_RESULT_COUNT_MISSING')):consecutive=0
   else:consecutive+=1
  checkpoint('ACQUIRING')
  if consecutive>=5:checkpoint('BLOCKED_CONNECTIVITY_OR_SCHEMA',True);raise RuntimeError('Five consecutive municipality failures')
 checkpoint('TERMINAL_QA_CANDIDATE' if len(statuses)==86 and all(x['status']=='OK' for x in statuses) else 'TERMINAL_WITH_GAPS',True)
if __name__=='__main__':main()

"""ANACOM 2023 target-area baseline; public ArcGIS and consultation artifacts.
No protected access, building/address microdata, public payloads or automatic registry writes.
"""
import collections, concurrent.futures, gzip, hashlib, io, json, os, re, sys, unicodedata, zipfile
from pathlib import Path
from urllib.parse import urljoin,urlparse
from mn_public_acquisition.digital_resistance_recovery import public_get, failure, write_asset
from mn_public_acquisition.digital_icnf_historical import preserve, req, API, REPO
from bs4 import BeautifulSoup
BASE='https://geo.anacom.pt/server/rest/services/publico/CoberturaQoS_Pub/MapServer'
LAND='https://www.anacom.pt/render.jsp?categoryId=426663'
CONS='https://www.anacom.pt/render.jsp?contentId=1738577'
MAP='https://geo.anacom.pt/publico/home?mapId=abb378b4-1323-45d0-8212-60f166d2cff2'
REPORT='https://www.anacom.pt/streaming/RelatorioConsultaPublicafev2023_vPubl.pdf?contentId=1745711&field=ATTACHED_FILE'
MAX_ROWS=60000

def norm(s):return ''.join(c for c in unicodedata.normalize('NFKD',str(s).lower()) if c.isalnum() and not unicodedata.combining(c))
def jb(v):return (json.dumps(v,ensure_ascii=False,indent=2)+'\n').encode()
def query(url,params=None,max_bytes=40_000_000):
 b,u,ct=public_get(url,params,max_bytes=max_bytes);j=json.loads(b)
 if not isinstance(j,dict):raise RuntimeError('not_object')
 if j.get('error'):raise RuntimeError('producer_error_'+str(j['error'].get('code','?'))+':'+str(j['error'].get('message',''))[:60])
 return b,j,u

def run(w):
 assets=[]; info={'producer':'ANACOM','product_key':'geo.anacom.pt::CoberturaQoS_Pub::areas-alvo-2023','consultation_url':LAND,'consultation_report_index':CONS,'map_url':MAP,'layers':[],'documents':[],'acquisition_scope':'Study baseline, not actual present-day coverage; polygon areas and public aggregate attributes; no address-level points or confidential details. Private preservation only.'}
 def add(n,b,u,role,profile={},fmt='JSON'):
  assets.append(write_asset(w,n,b,u,fmt,role,profile))
 # Preserve official methodology and any linked aggregate document references.
 for i,u in enumerate([LAND,CONS,REPORT]):
  try:
   b,final,ct=public_get(u,max_bytes=15_000_000)
   if b.startswith(b'%PDF-'):
    add('consultation-final-report.pdf',b,final,'source_native_methodology',{'bytes':len(b)},'PDF');info['documents'].append({'url':final,'state':'ACQUIRED_PDF','name':'consultation-final-report.pdf'})
   else:
    soup=BeautifulSoup(b,'html.parser');links=[]
    for a in soup.select('a[href]'):
     dst=urljoin(final,a['href']); label=' '.join(a.stripped_strings)
     if urlparse(dst).scheme=='https' and urlparse(dst).hostname in ('anacom.pt','www.anacom.pt','geo.anacom.pt','anacom.maps.arcgis.com') and re.search(r'área|branca|alvo|consulta|freguesia|subsec|mapa|anexo|lista|xlsx|\.zip|\.shp|\.pdf',label+' '+dst,re.I):links.append({'label':label[:180],'url':dst})
    if not links:raise RuntimeError('no_relevant_links_or_not_consultation')
    ln={'url':final,'state':'PUBLIC_PAGE_LINKS_VERIFIED','links':links[:100]};info['documents'].append(ln);add(f'consultation-page-{i}-links.json',jb(ln),final,'source_document_link_inventory')
  except Exception as e:info['documents'].append({'url':u,'state':'UNAVAILABLE','error':failure(e)})
 try:
  b,j,u=query(BASE,{'f':'json'});add('white-areas-service-metadata.json',b,u,'source_native_service_metadata');layers=j.get('layers',[])
  parents=[q for q in layers if norm(q.get('name','')) in ('areasbrancas','areasalvo','zonasbrancas')]
  if len(parents)!=1:raise RuntimeError('white_area_group_not_unique')
  group=parents[0];desc={group['id']};changed=True
  while changed:
   old=len(desc);desc|={q['id'] for q in layers if q.get('parentLayerId') in desc};changed=len(desc)!=old
  leaves=[q for q in layers if q['id'] in desc and q['id']!=group['id'] and not q.get('subLayerIds')]
  # Native subsection and Norte layers first; then other aggregate regional views.
  leaves.sort(key=lambda q:(0 if 'subsec' in norm(q['name']) else 1 if norm(q['name'])=='norte' else 2,q['id']))
  info['group']=group;info['discovered_layers']=leaves
 except Exception as e:
  info['service_error']=failure(e);leaves=[]
 for l in leaves:
  lid=l['id'];root=BASE+'/'+str(lid);r={'id':lid,'name':l['name'],'attempts':[]};info['layers'].append(r)
  try:
   b,md,u=query(root,{'f':'json'});add(f'layer-{lid}-metadata.json',b,u,'source_native_layer_metadata');r.update({'geometry_type':md.get('geometryType'),'fields':md.get('fields',[]),'capabilities':md.get('capabilities'),'description':md.get('description'),'max_record_count':md.get('maxRecordCount'),'extent':md.get('extent')})
   if md.get('geometryType') not in ('esriGeometryPolygon',None):raise RuntimeError('not_aggregate_polygon_or_table')
   if 'query' not in str(md.get('capabilities','')).lower():raise RuntimeError('query_not_advertised')
   # Exclude addresses, subscriber-level information and unnecessary operator identifiers.
   fields=[f['name'] for f in md.get('fields',[]) if not re.search(r'endereco|morada|address|postalcode|codigopostal|subscriber|assinante|nif|telefone|email|latitude|longitude',norm(f.get('name','')+' '+f.get('alias','')))]
   oid=md.get('objectIdField') or next((f['name'] for f in md.get('fields',[]) if f['type']=='esriFieldTypeOID'),None)
   if not oid or oid not in fields:raise RuntimeError('no_safe_oid')
   b,c,u=query(root+'/query',{'f':'json','where':'1=1','returnCountOnly':'true'});count=c.get('count');r['count']=count;add(f'layer-{lid}-count.json',b,u,'source_native_query_count')
   b,ids,u=query(root+'/query',{'f':'json','where':'1=1','returnIdsOnly':'true'});ids=ids.get('objectIds');r['ids_count']=len(ids) if isinstance(ids,list) else None
   if not isinstance(ids,list) or not isinstance(count,int) or count!=len(ids) or len(set(ids))!=count or not 0<count<=MAX_ROWS:raise RuntimeError('count_ids_mismatch_or_bound')
   add(f'layer-{lid}-ids.json',b,u,'source_native_object_ids')
   # Use the documented ArcGIS object ID batching with complete count reconciliation.
   ids=sorted(ids);n=min(int(md.get('maxRecordCount') or 500),400);groups=[ids[i:i+n] for i in range(0,len(ids),n)]
   def fetch(ids2,geo):
    q={'f':'json','objectIds':','.join(map(str,ids2)),'outFields':','.join(fields),'returnGeometry':'true' if geo else 'false'}
    b,j,u=query(root+'/query',q,max_bytes=70_000_000);feats=j.get('features',[]);actual=[x.get('attributes',{}).get(oid) for x in feats]
    if len(actual)!=len(ids2) or set(actual)!=set(ids2) or j.get('exceededTransferLimit'):raise RuntimeError('page_incomplete')
    if geo and md.get('geometryType')=='esriGeometryPolygon' and not all((x.get('geometry') or {}).get('rings') or (x.get('geometry') or {}).get('curveRings') for x in feats):raise RuntimeError('geometry_missing')
    return b,j,u
   geometry=md.get('geometryType')=='esriGeometryPolygon'
   try:
    sample=fetch(groups[0][:min(3,len(groups[0]))],geometry);r['attempts'].append({'mode':'native_polygon' if geometry else 'attributes','result':'sample_pass','spatialReference':sample[1].get('spatialReference')})
   except Exception as e:
    r['attempts'].append({'mode':'native_polygon','error':failure(e)});geometry=False;sample=fetch(groups[0][:min(3,len(groups[0]))],False)
   seen=set();num=0;nulls=collections.Counter();geometry_count=0;archive=w/f'layer-{lid}-native-pages.zip';attrs=w/f'layer-{lid}-attributes.jsonl.gz';page_manifest=[]
   try:
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z,gzip.open(attrs,'wt',encoding='utf-8') as af, concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
     for ix,(b,j,u) in enumerate(pool.map(lambda g:fetch(g,geometry),groups)):
      name=f'page-{ix:04d}.json';z.writestr(name,b);page_manifest.append({'page':name,'sha256':hashlib.sha256(b).hexdigest(),'rows':len(j['features'])})
      for f in j['features']:
       a=f['attributes'];k=a[oid]
       if k in seen:raise RuntimeError('duplicate_oid')
       seen.add(k);num+=1;af.write(json.dumps(a,ensure_ascii=False)+'\n');nulls.update(k for k,v in a.items() if v is None);geometry_count+=bool(f.get('geometry'))
    if num!=count or seen!=set(ids) or (geometry and geometry_count!=count):raise RuntimeError('incomplete_acquisition')
   except Exception:
    archive.unlink(missing_ok=True);attrs.unlink(missing_ok=True);raise
   r.update({'rows':num,'geometry_rows':geometry_count,'query_mode':'native_polygons' if geometry else 'public_attributes_only','state':'ACQUIRED_NATIVE_POLYGONS' if geometry else 'ACQUIRED_ATTRIBUTES_ONLY','oid_field':oid,'excluded_fields':sorted(set(f['name'] for f in md['fields'])-set(fields)),'null_counts':dict(nulls),'pages':page_manifest,'spatial_reference':sample[1].get('spatialReference'),'archive':archive.name,'attributes':attrs.name})
   add(archive.name,archive.read_bytes(),root+'/query','source_native_arcgis_polygon_pages' if geometry else 'source_native_arcgis_attribute_pages',{'rows':num,'geometry_rows':geometry_count,'spatial_reference':r['spatial_reference']},'ZIP');add(attrs.name,attrs.read_bytes(),root+'/query','source_native_public_attributes_jsonl',{'rows':num},'GZIP')
  except Exception as e:r.update({'state':'NOT_ACQUIRED','error':failure(e)})
  print('WHITE_LAYER '+json.dumps({k:v for k,v in r.items() if k not in ('fields','pages','extent')},ensure_ascii=False),flush=True)
 info['state']='ACQUIRED_VALIDATED' if any(r.get('rows',0)>0 for r in info['layers']) else 'HOLD_NO_NATIVE_ACQUISITION';info['rights']='Source publicly offered only; no public redistribution or admission rights established. No denominator inference or coverage imputation.'
 # keep concise results in logs and detailed receipt in private release
 print('WHITE_SUMMARY '+json.dumps({'state':info['state'],'layers':[{k:r.get(k) for k in ('id','name','state','count','rows','geometry_rows','error','fields','spatial_reference')} for r in info['layers']],'documents':[{k:d.get(k) for k in ('url','state','error')} for d in info['documents']]},ensure_ascii=False),flush=True)
 add('white-areas-acquisition-receipt.json',jb(info),LAND,'technical_receipt');return assets,info
if __name__=='__main__':preserve('anacom-white-areas-20261223',run)

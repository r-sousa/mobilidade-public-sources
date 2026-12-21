"""Isolated pre-intake historical ICNF recovery, source-only endpoints.
No Fxx, canonical writes, public payloads, or publication.
"""
import csv, gzip, hashlib, io, json, os, re, sys, tempfile, time
from pathlib import Path
from collections import Counter
from defusedxml import ElementTree as ET
from shapely.geometry import shape
from mn_public_acquisition.digital_resistance_recovery import public_get, get_json, failure, write_asset, receipt
from mn_public_acquisition.digital_preintake_batch import API, REPO, TARGET, req, create_release, upload_or_verify, copy_private_manifests, timestamp, sha256
WFS='https://si.icnf.pt/wfs/areas_ardidas'
REST='https://sigservices.icnf.pt/server/rest/services/BDG/areas_ardidas/MapServer'
METADATA='https://geocatalogo.icnf.pt/metadados/area_ardida.html'
SCOPE=['1975-1989','1990-1999','2000-2008']+[str(x) for x in range(2009,2025)]
def ykey(x):
    return '-'.join(re.findall(r'(?:19|20)\d{2}',x))
def field_guard(fields):
    if any(re.search(r'nif|email|telefone|propriet|morada|responsavel|nome_pessoa',k,re.I) for k in fields):raise RuntimeError('sensitive_attributes')
def page_check(fc, features, ids, counters, bounds, years, attributes, oid=None):
    if fc.get('type')!='FeatureCollection' or not fc.get('features'):raise RuntimeError('empty_or_invalid_page')
    if fc.get('exceededTransferLimit'):raise RuntimeError('transfer_limit')
    for f in fc['features']:
        p=f.get('properties') or {};g=f.get('geometry') or {};field_guard(p)
        k=f.get('id',p.get(oid)) if oid else f.get('id')
        if k is None or str(k) in ids or g.get('type') not in ('Polygon','MultiPolygon'):raise RuntimeError('duplicate_or_invalid_feature')
        ids.add(str(k)); geom=shape(g)
        if geom.is_empty:raise RuntimeError('empty_geometry')
        counters[g['type']]+=1;counters['invalid']+=not geom.is_valid
        a,b,c,d=geom.bounds
        if not (-11<a<-5 and 35<b<43 and -11<c<-5 and 35<d<43):raise RuntimeError('crs_or_extent_mismatch')
        bounds[0]=min(bounds[0],a);bounds[1]=min(bounds[1],b);bounds[2]=max(bounds[2],c);bounds[3]=max(bounds[3],d)
        for key,val in p.items():
            attributes.add(key)
            if re.fullmatch(r'ano|year|ano_inc|ano_incendio|ano_fogo|ano_ardida|ano_ardido',key,re.I):
                if str(val).isdigit() and 1975<=int(val)<=2025:years[str(val)]+=1
        features.append(f)
def response_count(lay,q):
    b,u,c=public_get(WFS,{**q,'resultType':'hits'},max_bytes=2000000)
    h=ET.fromstring(b)
    return int(h.attrib.get('numberMatched') or h.attrib.get('numberOfFeatures'))
def get_layer(work,key,cap,names):
    info={'period_block':key,'producer':'ICNF','rights':'ICNF open-data attribution per metadata; ISA credited for 1975–1989 per ArcGIS layer, 1975–1983 source describes >35 ha detection','metadata_url':METADATA,'scope':'Portugal Continental; preserve exact producer geometry without repairs or clipping; annual comparisons require interpretation of methodological evolution','attempts':[]}
    chosen=[n for n in names if ykey(n['name'] or '')==key or ykey(n['title'] or '')==key]
    def collect(route):
        ids=set();counters=Counter();bounds=[float('inf'),float('inf'),-float('inf'),-float('inf')];years=Counter();attrs=set();offset=0
        target=work/('icnf-areas-ardidas-'+key+'__features.geojson.gz')
        if route=='WFS':
            if len(chosen)!=1:raise RuntimeError('wfs_layer_identity_not_unique')
            l=chosen[0];q={'service':'WFS','version':'2.0.0','request':'GetFeature','typeNames':l['name']};total=response_count(l,q);info['layer']=l
            def load(offset,size):
                body,_,_=public_get(WFS,{**q,'outputFormat':'application/json','count':size,'startIndex':offset,'srsName':'EPSG:4326'},max_bytes=40000000)
                return json.loads(body)
            oid=None;source=WFS
        else:
            srv,_=get_json(REST,{'f':'json'},max_bytes=3000000)
            matches=[l for l in srv.get('layers',[]) if ykey(l.get('name',''))==key]
            if len(matches)!=1:raise RuntimeError('arcgis_layer_identity_not_unique')
            l=matches[0];layer=REST+'/'+str(l['id']);d,_=get_json(layer,{'f':'json'},max_bytes=3000000)
            if 'Query' not in str(d.get('capabilities','')) or d.get('geometryType')!='esriGeometryPolygon':raise RuntimeError('query_not_advertised')
            field_guard([v['name'] for v in d.get('fields',[])])
            o,_=get_json(layer+'/query',{'where':'1=1','returnIdsOnly':'true','f':'json'},max_bytes=8000000)
            ids_expected=sorted(o.get('objectIds') or []);oid=o.get('objectIdFieldName')
            cnt,_=get_json(layer+'/query',{'where':'1=1','returnCountOnly':'true','f':'json'},max_bytes=100000)
            total=int(cnt['count'])
            if len(ids_expected)!=total or len(set(ids_expected))!=total or not oid:raise RuntimeError('source_id_count_mismatch')
            info['layer']={'id':l['id'],'name':l['name'],'copyright':d.get('copyrightText'),'object_id_field':oid}
            def load(offset,size):
                return get_json(layer+'/query',{'objectIds':','.join(map(str,ids_expected[offset:offset+size])),'outFields':'*','returnGeometry':'true','outSR':'4326','f':'geojson'},max_bytes=40000000)[0]
            source=layer
        if not 0<total<=150000:raise RuntimeError('outside_bounded_scope')
        info['expected_features']=total
        # The gzip preserves all recomposed GeoJSON feature objects; no geometry repair.
        with target.open('wb') as raw:
          with gzip.GzipFile(fileobj=raw,mode='wb',mtime=0,compresslevel=5) as z:
            z.write(b'{"type":"FeatureCollection","features":[');first=True
            while offset<total:
                size=min(600,total-offset)
                try:fc=load(offset,size)
                except RuntimeError as err:
                    # Only adapt page size for the explicit bounded-size condition.
                    if 'bounded_size_limit' not in str(err):raise
                    size=min(100,total-offset);fc=load(offset,size)
                features=[]
                page_check(fc,features,ids,counters,bounds,years,attrs,oid)
                if len(features)>size:raise RuntimeError('page_oversize')
                for f in features:
                    if not first:z.write(b',')
                    z.write(json.dumps(f,ensure_ascii=False,separators=(',',':')).encode());first=False
                offset+=len(features)
                if offset>total:raise RuntimeError('count_overflow')
                time.sleep(.15)
            z.write(b']}')
        if len(ids)!=total or offset!=total:raise RuntimeError('count_mismatch')
        if route=='REST' and set(map(str,ids_expected))!=ids:raise RuntimeError('id_set_mismatch')
        # Confirm producer count is stable at end of pagination.
        if route=='WFS' and response_count(l,q)!=total:raise RuntimeError('producer_count_changed')
        prof={'features':total,'unique_feature_ids':len(ids),'invalid_geometries':counters.pop('invalid',0),'geometry_types':dict(counters),'crs':'EPSG:4326','extent':bounds,'source_year_counts_when_identified':dict(sorted(years.items())),'attributes':sorted(attrs),'route':route,'layer':info['layer']}
        info.update({'state':'ACQUIRED_VALIDATED','profile':prof,'source_url':source,'attribution':f'ICNF / authors in layer metadata; {source}; {timestamp()}'})
        return [{'path':target.name,'asset_name':target.name,'name':target.name,'sha256':sha256(target),'bytes':target.stat().st_size,'source_url':source,'format':'GeoJSON.gz','role':'recomposed_source_features','profile':prof,'_path':str(target)}]
    assets=[]
    for route in ['WFS','REST']:
        try:assets=collect(route);break
        except Exception as e:
            info['attempts'].append({'route':route,'error':failure(e)})
            if isinstance(e, __import__('requests').HTTPError) and e.response.status_code in (401,403,429):break
    if not assets:info['state']='HOLD_HISTORICAL_LAYER'
    assets.append(receipt(work,'icnf-'+key,info,WFS));return assets,info
def historic(work,key):
    try:
        cap,u,_=public_get(WFS,{'service':'WFS','version':'2.0.0','request':'GetCapabilities'},max_bytes=3000000)
        tree=ET.fromstring(cap);names=[]
        for n in tree.iter():
            if n.tag.rsplit('}',1)[-1]=='FeatureType':
                x={e.tag.rsplit('}',1)[-1]:e.text for e in n}
                names.append({'name':x.get('Name'),'title':x.get('Title'),'default_crs':x.get('DefaultCRS') or x.get('DefaultSRS')})
    except Exception as e:
        if isinstance(e,__import__('requests').HTTPError) and e.response.status_code in (401,403,429):
            info={'period_block':key,'state':'HOLD_WFS_ACCESS','error':failure(e)};return [receipt(work,'icnf-'+key,info,WFS)],info
        names=[]
    assets,info=get_layer(work,key,None,names)
    return assets,info
def preserve(batch,fn):
    token=os.environ.get('MN_PRIVATE_SINK_TOKEN','')
    if not token or req('GET',f'{API}/repos/{REPO}',token).json().get('private') is not True:raise RuntimeError('private_sink_unavailable')
    with tempfile.TemporaryDirectory(prefix='mn-resistance-next-') as tmp:
      work=Path(tmp);assets,info=fn(work)
      sig=hashlib.sha256(json.dumps(sorted([{'name':a['asset_name'],'sha256':a['sha256'],'bytes':a['bytes']} for a in assets],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
      tag=f'mn-preintake-digital-resistance-{batch}-{sig[:20]}'
      rel=create_release(REPO,tag,token,target=TARGET,name='MN resistance recovery — '+batch,body='Private pre-intake only; no Fxx or canonical mutation.')
      uploaded=[]
      for a in assets:
        rr=upload_or_verify(REPO,rel,Path(a['_path']),a['asset_name'],token,a['sha256'],a['bytes'])
        uploaded.append({**{k:v for k,v in a.items() if k!='_path'},'asset_id':rr['id'],'release_asset':rr['name'],'readback_sha256_verified':True})
      manifest={'schema':'mn-preintake-private-batch-v1','batch':'resistance-'+batch,'state':'PRIVATE_ASSETS_READBACK_PASS','repository':REPO,'target_commit':TARGET,'release_id':rel['id'],'tag':tag,'source_assets_signature':sig,'started_or_verified_at':timestamp(),'acquisition_code_commit':os.environ.get('GITHUB_SHA'),'workflow_run_id':os.environ.get('GITHUB_RUN_ID'),'workflow_run_attempt':os.environ.get('GITHUB_RUN_ATTEMPT'),'request_id':'preintake-digital-resistance-'+batch+'-'+str(os.environ.get('GITHUB_RUN_ID')),'results':[{'candidate':batch,'state':info['state'],'metadata':info,'asset_count':len(assets)}],'assets':uploaded,'canonical_mutation':False,'public_redistribution':False}
      p=work/'batch-manifest.json';p.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
      prior=next((x for x in req('GET',f'{API}/repos/{REPO}/releases/{rel["id"]}/assets?per_page=100',token).json() if x['name']==p.name),None)
      if prior:
        old=req('GET',f'{API}/repos/{REPO}/releases/assets/{prior["id"]}',token,headers={'Accept':'application/octet-stream'}).json()
        if old.get('source_assets_signature')!=sig:raise RuntimeError('manifest_conflict')
      else:upload_or_verify(REPO,rel,p,p.name,token,sha256(p),p.stat().st_size)
      print('RESISTANCE '+batch+': '+info['state']+' RELEASED_PRIVATE tag='+tag+' assets='+str(len(assets))+' verified_manifest=1',flush=True)
def main(batch):
    if batch=='readback':return copy_private_manifests()
    if batch not in SCOPE:raise RuntimeError('invalid_batch')
    preserve('icnf-'+batch,lambda w:historic(w,batch))
if __name__=='__main__':
    try:main(sys.argv[1])
    except Exception as e:
        print('RESISTANCE_FAILED '+type(e).__name__,flush=True);raise SystemExit(1)

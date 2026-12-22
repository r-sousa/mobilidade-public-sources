"""Direct acquisition of GEO.ANACOM's published aggregate NET.mede statistical layers.
Official public ArcGIS service, independent from the NET.mede live statistics UI.
Only aggregate territorial attributes, no individual tests or coordinates.
"""
import csv, hashlib, io, json, re, sys, unicodedata
from mn_public_acquisition.digital_resistance_recovery import get_json, write_asset, receipt, failure
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.anacom_public_wms import stage
ROOT='https://geo.anacom.pt/server/rest/services/publico/EstatisticasMercado_Pub/MapServer'
def norm(s):return ''.join(c for c in unicodedata.normalize('NFKD',str(s).lower()) if not unicodedata.combining(c))
def js(x):return (json.dumps(x,ensure_ascii=False,indent=2)+'\n').encode()
def filename(s):return re.sub(r'[^a-z0-9]+','-',norm(s)).strip('-')[:100]
def acquire(work):
    info={'producer':'ANACOM','product':'GEO.ANACOM NET.mede aggregate statistical layers','source_url':ROOT,'state':'HOLD','captures':[],'scope':'Producer public geographic aggregates only. No raw or individual tests or point coordinates. Retain native statistical bands, not inferred point estimates; no geometry requested.'};assets=[]
    try:
        service,url=get_json(ROOT,{'f':'json'},max_bytes=5_000_000)
        layerlist=service.get('layers',[]);byid={x['id']:x for x in layerlist}
        group=[x for x in layerlist if norm(x.get('name','')).strip() in ('net.mede','netmede','net mede')]
        if len(group)!=1:raise RuntimeError('netmede_group_count_'+str(len(group)))
        def paths(i):
            q=byid.get(i,{});p=q.get('parentLayerId',-1)
            return (paths(p) if p in byid else [])+[q.get('name','')]
        rootid=group[0]['id'];def_ids=[]
        def walk(i):
            q=byid[i];children=q.get('subLayerIds') or []
            if not children:def_ids.append(i)
            else:
                for x in children:walk(x)
        walk(rootid)
        legend,legend_url=get_json(ROOT+'/legend',{'f':'json'},max_bytes=15_000_000)
        legend_summary=[{'layerId':x.get('layerId'),'layerName':x.get('layerName'),'legend':[{'label':v.get('label'),'values':v.get('values')} for v in x.get('legend',[])]} for x in legend.get('layers',[]) if x.get('layerId') in def_ids]
        info['public_legend_labels']=legend_summary
        assets.append(write_asset(work,'NETmede__public-legend.json',js([x for x in legend.get('layers',[]) if x.get('layerId') in def_ids]),legend_url,'JSON','producer_public_legend',{'layer_count':len(legend_summary)}))
        info['netmede_group']=group[0];info['leaf_layers']=[{'id':i,'path':paths(i)} for i in def_ids]
        assets.append(write_asset(work,'NETmede__public-service-layer-catalogue.json',js({'root':ROOT,'currentVersion':service.get('currentVersion'),'layers':info['leaf_layers'],'group':group[0],'serviceDescription':service.get('serviceDescription'),'copyrightText':service.get('copyrightText')}),url,'JSON','producer_public_service_metadata',{'leaf_layers':len(def_ids)}))
        # Every leaf under the explicit aggregate group, but only polygonal administrative data
        # and fields without individual measurement identifiers or personally identifying data.
        for i in def_ids:
            src=ROOT+'/'+str(i);c={'layer_id':i,'path':paths(i),'source_url':src,'state':'HOLD'}
            try:
                meta,u=get_json(src,{'f':'json'},max_bytes=4_000_000)
                flds=meta.get('fields',[]);c['geometry_type']=meta.get('geometryType');c['metadata_fields']=[{'name':f.get('name'),'alias':f.get('alias'),'type':f.get('type')} for f in flds];c['max_record_count']=meta.get('maxRecordCount');c['description']=meta.get('description');c['capabilities']=meta.get('capabilities');c['time_info']=meta.get('timeInfo');c['copyright']=meta.get('copyrightText');c['public_renderer']=meta.get('drawingInfo',{}).get('renderer');c['display_field']=meta.get('displayField');c['type_id_field']=meta.get('typeIdField');c['fields_domains']=[{'name':f.get('name'),'domain':f.get('domain')} for f in flds if f.get('domain')];c['html_popup_type']=meta.get('htmlPopupType');c['public_relationships']=meta.get('relationships');c['metric_attributes_exposed']=any(re.search(r'teste|download|upload|latenc|classe|interval|banda|veloc|median',norm(str(f.get('name'))+' '+str(f.get('alias')))) for f in flds);
                # Explicitly avoid individual point tests. Polygon layer must have named admin geography.
                geo=[f for f in flds if re.search(r'distrit|concelh|municip|fregues|nuts|dicofre|caop|dico|regiao|territor',norm(str(f.get('name'))+' '+str(f.get('alias'))))]
                if meta.get('geometryType') not in ('esriGeometryPolygon',) or not geo:
                    c['state']='NO_AGGREGATE_ADMIN_LAYER_CONFIRMED';continue
                allowed=[]
                for f in flds:
                    name=f.get('name','');alias=f.get('alias','');combined=norm(name+' '+alias)
                    if re.search(r'(^|[^a-z])(ip|email|mac|imei|imsi|uuid|globalid|phone|telef|latitude|longitude|coord|deviceid|sessionid|userid|testid|idteste|morada)([^a-z]|$)',combined):continue
                    if f.get('type') in ('esriFieldTypeGeometry','esriFieldTypeBlob','esriFieldTypeRaster','esriFieldTypeGUID','esriFieldTypeGlobalID'):continue
                    if (f in geo or f.get('type') in ('esriFieldTypeOID','esriFieldTypeInteger','esriFieldTypeSmallInteger','esriFieldTypeDouble','esriFieldTypeSingle','esriFieldTypeDate') or re.search(r'period|data|ano|trimestr|mes|teste|download|upload|latenc|classe|interval|banda|veloc|acesso|tecnol|unidade|nome|codigo|codig|designation|designacao|total|median',combined)):
                        allowed.append(name)
                if not allowed:raise RuntimeError('no_allowed_public_aggregate_fields')
                qurl=src+'/query';q={'f':'json','where':'1=1'}
                cnt,_=get_json(qurl,{**q,'returnCountOnly':'true'},max_bytes=2_000_000)
                n=cnt.get('count')
                if not isinstance(n,int) or n<1 or n>100000:raise RuntimeError('count_outside_bound_'+str(n))
                idset,_=get_json(qurl,{**q,'returnIdsOnly':'true'},max_bytes=12_000_000)
                ids=idset.get('objectIds') or [];oid=idset.get('objectIdFieldName')
                if len(ids)!=n or len(set(ids))!=n or not oid:raise RuntimeError('count_ids_mismatch')
                if oid not in allowed:allowed.append(oid)
                if 'url' in [f.get('name') for f in flds]:allowed.append('url')
                allrows=[]
                size=min(500,meta.get('maxRecordCount') or 500)
                ids=sorted(ids)
                for pos in range(0,n,size):
                    part=ids[pos:pos+size]
                    j,_=get_json(qurl,{'f':'json','objectIds':','.join(map(str,part)),'outFields':','.join(allowed),'returnGeometry':'false'},max_bytes=20_000_000)
                    if j.get('exceededTransferLimit'):raise RuntimeError('transfer_limit')
                    rows=[x.get('attributes',{}) for x in j.get('features',[])]
                    if len(rows)!=len(part) or {a.get(oid) for a in rows}!=set(part):raise RuntimeError('chunk_count_or_id_mismatch')
                    if any('geometry' in x for x in j.get('features',[])):raise RuntimeError('unexpected_geometry')
                    allrows+=rows
                if len(allrows)!=n:raise RuntimeError('row_count_mismatch')
                field_names=allowed
                buf=io.StringIO();w=csv.DictWriter(buf,fieldnames=field_names,extrasaction='ignore');w.writeheader();w.writerows(allrows)
                administrative_fields=[f['name'] for f in geo]
                geography_profiles={field:{'distinct':len({str(a.get(field)) for a in allrows if a.get(field) is not None}),'nonmissing':sum(a.get(field) is not None for a in allrows),'sample':list(dict.fromkeys(str(a.get(field)) for a in allrows if a.get(field) is not None))[:8]} for field in administrative_fields}
                c.update({'public_more_information_urls':list(dict.fromkeys(str(a.get('url')) for a in allrows if a.get('url')))[:10],'native_dates':sorted({str(a.get('data')) for a in allrows if a.get('data')}),'state':'ACQUIRED_VALIDATED_STRUCTURAL','rows':n,'fields':field_names,'administrative_fields':administrative_fields,'geography_profiles':geography_profiles,'object_id_field':oid,'unique_object_ids':n,'query_count_verified':True,'native_dates_or_bands_retained':True,'sample_rows':allrows[:2]})
                name='NETmede__'+str(i)+'__'+filename('-'.join(paths(i)[-3:]))
                assets.append(write_asset(work,name+'.csv',buf.getvalue().encode(),qurl,'CSV','public_aggregate_territorial_attributes',{'rows':n,'layer_id':i,'fields':field_names,'administrative_fields':administrative_fields,'geography_profiles':geography_profiles,'query_count_verified':True}))
                assets.append(write_asset(work,name+'__layer-metadata.json',js(meta),src,'JSON','producer_public_layer_metadata',{'layer_id':i,'geometry_type':meta.get('geometryType'),'field_count':len(flds)}))
            except Exception as e:c['error']=failure(e)
            finally:info['captures'].append(c)
        good=[c for c in info['captures'] if c.get('state')=='ACQUIRED_VALIDATED_STRUCTURAL'];info.update({'state':'ACQUIRED_VALIDATED_STRUCTURAL' if good else 'HOLD_NO_PUBLIC_AGGREGATE_ATTRIBUTES','layer_count':len(def_ids),'acquired_layers':len(good),'aggregate_layer_rows':sum(c['rows'] for c in good),'qualification':'Layer rows represent separate metrics or overlapping territorial levels and are not additive. Validate time-window and statistic bins before use. No individual tests.'})
    except Exception as e:info['error']=failure(e)
    assets.append(receipt(work,'netmede-geoanacom',info,ROOT));return assets,info
if __name__=='__main__':
    result={}
    def f(work):
        a,i=acquire(work)
        sig=hashlib.sha256(json.dumps(sorted([{'name':x['asset_name'],'sha256':x['sha256'],'bytes':x['bytes']} for x in a],key=lambda x:x['name']),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        result['tag']='mn-preintake-digital-resistance-netmede-geoanacom-'+sig[:20]
        return a,i
    preserve('netmede-geoanacom',f)
    stage(result['tag'])

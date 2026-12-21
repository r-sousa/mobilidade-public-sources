"""Private readback QA of acquired aggregated cartography and municipal crosswalk."""
import collections,csv,io,json,re,sys,zipfile,tempfile,os
from mn_public_acquisition.digital_icnf_historical import preserve
from mn_public_acquisition.digital_resistance_recovery import receipt,write_asset,failure
from mn_public_acquisition.digital_terminal import manifests,get
from mn_public_acquisition.digital_stat_territorial import norm
def asset(prefix,name=None):
    seen=[]
    for m,aa in manifests([prefix]):
        for a in m['assets']:
            if (a['asset_name']==name if name else a.get('role')=='source_native'):
                meta=aa[a['asset_id']];seen.append((m['tag'],a,meta))
    if len(seen)!=1:raise RuntimeError('asset_identity_not_unique')
    tag,a,meta=seen[0];return get(meta),tag,a
def ipic(work):
    data,tag,a=asset('resistance-ipic-','ipic-global-2025__municipal-ranks.csv')
    ref,r_tag,r_a=asset('resistance-territorial-qa-83173f65c1ff5b0c4d09','crosswalk-DGT_2025.json')
    ref=json.loads(ref)['municipalities'];rows=[]
    for r in csv.DictReader(io.StringIO(data.decode('utf-8-sig'))):
        n=r['municipality_report_name'];nn=norm(n);base=nn;region=''
        par=re.fullmatch(r'(.+?)\s*\(([^)]+)\)',nn)
        if par:base,region=par.groups()
        if base=='vila real de s. antonio':base='vila real de santo antonio'
        cand=[(c,v) for c,v in ref.items() if norm(v['name'])==base]
        if region:
            # Resolve only via explicit producer administrative labels, never district-prefix inference.
            cand=[(c,v) for c,v in cand if any(region in norm(v.get(f,'')) for f in ('nuts2_label','nuts3_label')) or region=='faro' and any('algarve' in norm(v.get(f,'')) for f in ('nuts2_label','nuts3_label'))]
        rows.append({'municipality_report_name':n,'code':cand[0][0] if len(cand)==1 else None,'candidate_count':len(cand),'reference_name':cand[0][1]['name'] if len(cand)==1 else None,'reference_nuts2':cand[0][1].get('nuts2_label') if len(cand)==1 else None,'reference_nuts3':cand[0][1].get('nuts3_label') if len(cand)==1 else None,'rule':'exact_normalized_name + explicit report region label against DGT labels' if region else 'exact_normalized_name; explicit S. Santo expansion' if base!=nn else 'exact_normalized_name'})
    mapped=[r['code'] for r in rows if r['code']]; info={'state':'QA_STRUCTURAL_COMPLETE' if len(rows)==len(mapped)==len(set(mapped))==308 else 'QA_PARTIAL','rows':len(rows),'unique_codes':len(set(mapped)),'unmapped':[r for r in rows if not r['code']],'duplicate_mapped_codes':len(mapped)-len(set(mapped)),'source_tag':tag,'source_sha256':a['sha256'],'reference_tag':r_tag,'reference_sha256':r_a['sha256']}
    return [write_asset(work,'ipic-municipal-mapping__qa.json',(json.dumps(rows,ensure_ascii=False,indent=2)+'\n').encode(),'private source and DGT reference releases','JSON','derived_reference_crosswalk',info),receipt(work,'ipic-map',info,'https://www.dgterritorio.gov.pt/')],info
def effis(work):
    import shapefile
    from shapely.geometry import shape
    b,tag,a=asset('resistance-terminal-effis-current-')
    out=[]
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        names=z.namelist()
        for f in names:
            if not f.lower().endswith('.shp'):continue
            base=f[:-4];parts={}
            for ext in ('.shp','.shx','.dbf','.prj'):
                p=next((x for x in names if x.lower()==(base+ext).lower()),None)
                if p:parts[ext]=z.read(p)
            if '.dbf' not in parts:raise RuntimeError('missing_dbf')
            rr=shapefile.Reader(shp=io.BytesIO(parts['.shp']),dbf=io.BytesIO(parts['.dbf']),shx=io.BytesIO(parts['.shx']) if '.shx' in parts else None)
            n=invalid=empty=bad=0;types=collections.Counter()
            for s in rr.iterShapes():
                n+=1
                try:
                    g=shape(s.__geo_interface__);types[g.geom_type]+=1
                    empty+=g.is_empty;invalid+=not g.is_valid
                except Exception:bad+=1
            out.append({'member':f,'shape_count':n,'dbf_count':rr.numRecords,'bounds':list(rr.bbox),'geometry_types':dict(types),'invalid_geometries':invalid,'empty_geometries':empty,'unreadable_geometries':bad,'fields':[x[0] for x in rr.fields[1:]],'prj':parts.get('.prj',b'').decode('utf-8',errors='replace')[:1000]})
    info={'state':'QA_STRUCTURAL_COMPLETE' if out and all(o['shape_count']==o['dbf_count'] and not o['unreadable_geometries'] and o['prj'] for o in out) else 'QA_PARTIAL','layers':out,'source_tag':tag,'source_sha256':a['sha256'],'scope':'Native archive structural QA; no geometry repair, no proof of historical completeness or equivalence to ICNF.'}
    return [receipt(work,'effis-geometry',info,'https://forest-fire.emergency.copernicus.eu/')],info
if __name__=='__main__':
    k=sys.argv[1]
    try:
        if k not in ('ipic-map','effis-geometry'):raise RuntimeError('invalid')
        preserve('terminal-'+k,ipic if k=='ipic-map' else effis)
    except Exception as e:print('TERMINAL_GEOQA_FAILED '+type(e).__name__,flush=True);raise SystemExit(1)

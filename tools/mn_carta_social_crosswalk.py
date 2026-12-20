#!/usr/bin/env python3
"""Crosswalk the two independent immutable Carta Social QA releases; no coordinate changes."""
import collections, hashlib, json, os, pathlib, subprocess, zipfile
R='r-sousa/EU-transp-weekly'; BR='mobilidade-norte-recovery-20260919'
P=pathlib.Path('carta-crosswalk'); P.mkdir(exist_ok=True)
def gh(*args): return subprocess.check_output(['gh',*args])
def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def get(tag,asset,key,expected=None):
    p=P/asset
    gh('release','download',tag,'--repo',R,'--pattern',asset,'--output',str(p))
    meta=json.loads(gh('api',f'repos/{R}/releases/tags/{tag}'))
    a=next(x for x in meta['assets'] if x['name']==asset)
    h=sha(p)
    assert a.get('digest')=='sha256:'+h, 'release digest mismatch or missing'
    if expected: assert expected==h,'pinned checkpoint mismatch'
    with zipfile.ZipFile(p) as z:
        assert z.testzip() is None
        rows=json.loads(z.read(key))
    assert len(rows)==len({r['equipment_id'] for r in rows})==1889
    return {r['equipment_id']:r for r in rows},h
def inputs():
    q,hq=get('mn-carta-social-qa-50572780982','MN-CARTA-SOCIAL-QA.zip','equipment_geo_qa.json','0e4992f9230da2637d32a70dbeacc475fee4ffaa13c71690d2622f32a542afea')
    b,hb=get('mn-carta-social-bnm-match-50607386164','MN-CARTA-SOCIAL-BNM-MATCH.zip','institutional-address-candidates.json')
    assert set(q)==set(b)
    for k in q:
        assert sorted(q[k]['municipality_codes'])==sorted(b[k]['declared_municipality_codes'])
    return q,b,{'original_qa_zip':hq,'secondary_bnm_zip':hb}
def write(name,obj):
    (P/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
def publish(tag,title,files,notes):
    out=P/(tag+'.zip')
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for n in files:z.write(P/n,n)
    gh('release','create',tag,str(out),str(P/'summary.json'),'--repo',R,'--target',BR,'--prerelease','--title',title,'--notes',notes)
    a=json.loads(gh('api',f'repos/{R}/releases/tags/{tag}'))['assets']
    assert any(x['name']==out.name and x.get('digest')=='sha256:'+sha(out) for x in a)
def main():
    q,b,h=inputs(); matrix=collections.defaultdict(collections.Counter); rows=[]
    for k,x in q.items():
        y=b[k]; orig=x['geographic_qa']; concord=y.get('marker_concordance','NO_POINT_MATCH')
        matrix[orig][concord]+=1
        pri=0 if orig=='COORDINATE_CONFLICT' else 1 if orig!='DECLARED_MUNICIPALITY_MATCH' or concord=='OVER_1KM_CONFLICT' else 2 if concord!='WITHIN_100M' else 3
        rows.append({'equipment_id':k,'prior_geographic_qa':orig,'bnm_marker_concordance':concord,'bnm_match_status':y['match_status'],'distance_to_original_marker_m':y.get('distance_to_official_marker_m'),'priority_rank':pri})
    rows.sort(key=lambda r:(r['priority_rank'],r['equipment_id']))
    assert sum(sum(c.values()) for c in matrix.values())==1889
    assert sum(c['OVER_1KM_CONFLICT'] for c in matrix.values())==52 and sum(matrix['COORDINATE_CONFLICT'].values())==257
    s={'state':'CROSS_REFERENCE_COMPLETE','inventory':len(rows),'cross_tab':{k:dict(v) for k,v in matrix.items()},'priority_counts':dict(collections.Counter(r['priority_rank'] for r in rows)),'over_1km_by_prior_qa':{k:c['OVER_1KM_CONFLICT'] for k,c in matrix.items()},'primary_coordinate_conflicts_with_any_bnm_candidate':sum(v for k,v in matrix['COORDINATE_CONFLICT'].items() if k!='NO_POINT_MATCH'),'inputs_sha256':h,'official_coordinates_replaced':False,'routing_admission':False}
    write('crosswalk.json',rows);write('summary.json',s)
    print(json.dumps(s,ensure_ascii=False),flush=True)
    publish('mn-carta-social-crosswalk-'+os.environ['GITHUB_RUN_ID'],'Carta Social original marker / BNM QA cross-reference',['crosswalk.json','summary.json'],'Private crosswalk; source markers immutable, no geographic admission.')
if __name__=='__main__':main()

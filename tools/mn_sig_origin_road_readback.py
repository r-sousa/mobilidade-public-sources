#!/usr/bin/env python3
"""Read back the already completed private origin audit; no geospatial recomputation."""
import csv,gzip,io,json,pathlib,os,zipfile,hashlib,base64,math,statistics
from mn_f68_cos2025_refresh import call,gh,sha,js,REPO,BRANCH,TOKEN,RUN,CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-origin-readback';P.mkdir(exist_ok=True)
TAG='mn-sig-origin-road-audit-52288257288'
TARGET='mn-sig-origin-road-audit-r2-readback-20261228'
DEST='statistics/assessments/accessibility-origin-audit/20261228/R2/'
def main():
 assert TOKEN and call('GET','')['private'] is True
 rel=call('GET','/releases/tags/'+TAG)
 assets={a['name']:a for a in rel['assets']}
 paths={}
 for name in ['audit_QA.json','MN-SIG-ORIGIN-ROAD-AUDIT.zip']:
  a=assets[name];gh('release','download',TAG,'--repo',REPO,'--pattern',name,'--dir',str(P))
  p=P/name;assert p.stat().st_size==a['size'] and 'sha256:'+sha(p)==a['digest'];paths[name]=p
 qa=json.loads(paths['audit_QA.json'].read_bytes());assert qa['state']=='CANDIDATE_AUDIT_NOT_STABILIZED' and qa['point_6']=='HOLD_UNTIL_STABILIZATION'
 with zipfile.ZipFile(paths['MN-SIG-ORIGIN-ROAD-AUDIT.zip']) as z:
  assert z.read('audit_QA.json')==paths['audit_QA.json'].read_bytes()
  def rows(name):return list(csv.DictReader(io.StringIO(gzip.decompress(z.read(name)).decode())))
  allrows=rows('COS_origins_all_bgri.csv.gz');pilot=rows('origin_road_pilot.csv.gz')
  municipals=z.read('affected_municipalities.csv')
 assert len(allrows)==69338 and len(pilot)==2640
 def pop(r):return int(r['population_2021'])
 def missing(r):return r['baseline_missing'].lower()=='true'
 def val(r,k):
  try:return float(r[k])
  except (KeyError,ValueError,TypeError):return float('inf')
 def tally(rows,fn):
  sel=[r for r in rows if fn(r)];return dict(units=len(sel),residents=sum(map(pop,sel)),inhabited=sum(pop(r)>0 for r in sel))
 affected=[r for r in pilot if missing(r)]
 controls=[r for r in pilot if not missing(r)]
 assert len(affected)==640 and sum(map(pop,affected))==1947
 methods=['baseline_vertex_m','COS_vertex_m','COSc_vertex_m','baseline_segment_m','COS_segment_m','COSc_segment_m']
 results={}
 for k in methods:
  results[k]={str(lim):{'recovered':tally(affected,lambda r:val(r,k)<=lim),'residual':tally(affected,lambda r:val(r,k)>lim),'control_lost':tally(controls,lambda r:val(r,k)>lim)} for lim in [1000,2000,3000]}
 region={str(lim):{'baseline_unqualified':tally(allrows,lambda r:val(r,'baseline_vertex_m')>lim),'COS_unqualified':tally(allrows,lambda r:val(r,'COS_vertex_m')>lim),'original_gap_recovered':tally(allrows,lambda r:missing(r) and val(r,'COS_vertex_m')<=lim),'new_gap':tally(allrows,lambda r:not missing(r) and val(r,'COS_vertex_m')>lim)} for lim in [1000,2000,3000]}
 residential={'all':tally(allrows,lambda r:val(r,'COS_residential_area_m2')>0),'affected':tally(affected,lambda r:val(r,'COS_residential_area_m2')>0),'without_residential_affected':tally(affected,lambda r:val(r,'COS_residential_area_m2')<=0)}
 raw={}
 for k in affected[0]:
  if k.startswith(('baseline_raw_','full_raw_')) and k.endswith('_m'):
   raw[k]={'at_1km':tally(affected,lambda r:val(r,k)<=1000),'at_2km':tally(affected,lambda r:val(r,k)<=2000),'at_3km':tally(affected,lambda r:val(r,k)<=3000)}
 # Explicitly compare original missing points to method outcomes, not independent samples.
 municipal=[]
 for name in sorted({r['municipality_name'] for r in affected}):
  rs=[r for r in affected if r['municipality_name']==name]
  municipal.append({'municipality':name,'baseline':tally(rs,lambda r:True),'COS_segment_at_1km':tally(rs,lambda r:val(r,'COS_segment_m')<=1000),'COSc_segment_at_1km':tally(rs,lambda r:val(r,'COSc_segment_m')<=1000),'residual_COSc_segment_at_1km':tally(rs,lambda r:val(r,'COSc_segment_m')>1000)})
 summary={'state':'R2_AUDIT_READBACK_ONLY_NOT_STABILIZED','reference_release':rel['html_url'],'asset_digests':{n:assets[n]['digest'] for n in paths},'regional_vertex_full_population':region,'pilot_method_comparison':results,'COS_residential_coverage':residential,'COSc_affected_statuses':{s:tally(affected,lambda r:r['COSc_status']==s) for s in sorted({r['COSc_status'] for r in affected})},'raw_road_proximity':raw,'raw_road_probe_QA':qa['raw_road_probe'],'municipal':municipal,'point_6':'HOLD_UNTIL_STABILIZATION','canonical_product_delta':0,'readback_run':RUN,'code_commit':CODE}
 # Commit only in an isolated private QA branch.
 parent=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
 try:call('POST','/git/refs',{'ref':'refs/heads/'+TARGET,'sha':parent})
 except Exception:
  parent=call('GET','/git/ref/heads/'+TARGET)['object']['sha']
 files={DEST+'audit_QA.json':paths['audit_QA.json'].read_bytes(),DEST+'readback_summary.json':js(summary),DEST+'affected_municipalities.csv':municipals}
 elems=[]
 for path,b in files.items():
  digest=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
  obj=call('POST','/git/blobs',{'content':base64.b64encode(b).decode(),'encoding':'base64'});assert obj['sha']==digest
  elems.append(dict(path=path,mode='100644',type='blob',sha=obj['sha']))
 tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+parent)['tree']['sha'],'tree':elems})['sha']
 commit=call('POST','/git/commits',{'message':'MN-SIG R2: verified private origin audit QA and paired threshold summaries; no promotion','tree':tree,'parents':[parent]})['sha']
 call('PATCH','/git/refs/heads/'+TARGET,{'sha':commit,'force':False})
 assert call('GET','/git/ref/heads/'+TARGET)['object']['sha']==commit
 print('Private audit readback committed to isolated QA branch; point 6 held.',flush=True)
if __name__=='__main__':main()

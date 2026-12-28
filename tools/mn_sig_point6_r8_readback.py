#!/usr/bin/env python3
"""R8 — independent archive readback and versioned private registration. No routing rerun."""
import os, io, json, zipfile, pathlib, hashlib, base64, datetime
import numpy as np
import pandas as pd
from mn_f68_cos2025_refresh import call,gh,sha,js,REPO,BRANCH,RUN,CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-r8';P.mkdir(exist_ok=True)
ROOT='statistics/derived/service-accessibility/20261228/origin-stabilized-r7-v0.1.0/'
CANDIDATE='mn-sig-origin-road-production-r7-20261228'
BLOB='317469ab2fd5738bdc20a69ae4e6c7b112b37bba'
PRODUCT='MN-SIG-ORIGIN-STABILIZED'
PIN='ebb12533deba7b89f06d6399373f60a4d1207c2f'
PRIOR=['statistics/derived/service-accessibility/20261219/bgri2021-n1-v2.0/manifest.json','statistics/derived/service-accessibility/20261219/edu23-v1.0.0/manifest.json','statistics/derived/service-accessibility/20261226/cidadao-v1.1.1/manifest.json','statistics/derived/service-accessibility/20261226/bgri-section-age-v1.1.0/manifest.json','statistics/derived/service-accessibility/20261226/cidadao-tdr339-reference-v1.1.0/manifest.json','statistics/derived/service-accessibility/20261226/bgri-section-age-tdr339-v1.0.0/manifest.json','statistics/derived/service-accessibility/20261226/cidadao-ctt-sensitivity-v1.0.0/manifest.json']
TH=[5,10,15,30,45,60]
A={'TOTAL':'population_2021','AGE_0_14':'population_0_14','AGE_15_64':'population_15_64','AGE_65PLUS':'population_65plus'}
N='PT11'
def get(path,ref):
 o=call('GET','/contents/'+path+'?ref='+ref)
 return json.loads(base64.b64decode(o['content'])),o['sha']
def log(msg):print(msg,flush=True)
def records(df):
 return json.loads(df.to_json(orient='records',double_precision=10))
def read(z,path,**kw):
 return pd.read_csv(io.BytesIO(z.read(path)),compression='gzip' if path.endswith('.gz') else None,**kw)
def geos(d):
 out=[('NUTS2',N,np.arange(len(d)))]
 for lev,key in [('NUTS3','nuts3_2024'),('MUNICIPIO','municipality_code')]:
  out.extend((lev,k,ix) for k,ix in d.groupby(key,sort=True).indices.items())
 assert len(out)==95
 return out
def calc(d,t,ages,geo):
 valid=np.isfinite(t);res=[]
 for lev,code,ix in geo:
  w=d.iloc[ix][list(ages.values())].to_numpy(dtype=np.int64)
  tt=t[ix];v=valid[ix]
  n=w.sum(0);r=w[v].sum(0)
  for th in TH:
   le=w[v&(tt<=th*60)].sum(0)
   for i,age in enumerate(ages):
    res.append((lev,code,age,th,int(n[i]),int(r[i]),int(le[i])))
 return pd.DataFrame(res,columns=['level','geography_code','age_group','threshold_minutes','population','population_routed','population_le'])
KEY=['level','geography_code','age_group','threshold_minutes']
VAL=['population','population_routed','population_le']
def agree(actual,expected):
 a=actual.set_index(KEY).sort_index();e=expected.set_index(KEY).sort_index()
 assert a.index.is_unique and e.index.is_unique and a.index.equals(e.index)
 assert np.array_equal(a[VAL].to_numpy(),e[VAL].to_numpy())
 assert np.array_equal(a.population_no_data.to_numpy(),a.population.to_numpy()-a.population_routed.to_numpy())
 assert np.array_equal(a.population_gt.to_numpy(),a.population_routed.to_numpy()-a.population_le.to_numpy())
 return a
def main():
 assert call('GET','')['private'] is True
 m,blob=get(ROOT+'manifest.json',CANDIDATE);assert blob==BLOB and m['qa']['run_id']=='52312965185'
 q=m['qa'];assert q['full_combinations']==36 and q['inhabited_regression_population']==0
 expected={x['path']:x for x in m['file_manifest']};found={};zs={}
 for a in m['release_assets']:
  name=a['name'];gh('release','download',m['release_tag'],'--repo',REPO,'--pattern',name,'--dir',str(P))
  p=P/name;assert p.stat().st_size==a['bytes'] and sha(p)==a['sha256']
  z=zipfile.ZipFile(p);zs[name]=z
  for x in z.namelist():
   if x.endswith('/'):continue
   assert x in expected and x not in found,x
   b=z.read(x);assert len(b)==expected[x]['bytes'] and hashlib.sha256(b).hexdigest()==expected[x]['sha256'],x
   found[x]=z
  log('SHA-256 and member verification PASS: '+name)
 assert set(found)==set(expected) and len(found)==415
 tz=found['qa.json'];assert json.loads(tz.read('qa.json'))==q
 dt={'bgri2021':str,'municipality_code':str,'nuts3_2024':str,'section_id':str,'representative_bgri2021':str}
 d=read(tz,'stabilized_origins_all_bgri.csv.gz',dtype=dt).sort_values('bgri2021').reset_index(drop=True)
 sec=read(tz,'section_observed_population_and_representatives.csv.gz',dtype=dt).sort_values('section_id').reset_index(drop=True)
 assert len(d)==69338 and d.bgri2021.is_unique and len(sec)==3493 and sec.section_id.is_unique
 assert d.population_2021.sum()==sec.TOTAL.sum()==3586586
 SA={k:k for k in q['section_age_totals']}
 assert all(int(sec[k].sum())==q['section_age_totals'][k] for k in SA)
 assert (sec.TOTAL==sec[[f'AGE_{i}_{i+4}' for i in range(0,75,5)]+['AGE_75PLUS']].sum(axis=1)).all()
 ri=d.set_index('bgri2021').index.get_indexer(sec.representative_bgri2021);assert (ri>=0).all()
 assert np.array_equal(d.bgri2021.iloc[ri].str[:9],sec.section_id)
 geo=geos(d);sg=geos(sec);ids=d.bgri2021.to_numpy()
 cp=read(tz,'subsection/prior_vs_stabilized_thresholds.csv.gz',dtype={'geography_code':str})
 actualcols=['population','updated_routed','updated_population_le','prior_routed','prior_population_le','delta_population_le']
 cp=cp.set_index(['service','scenario']+KEY).sort_index();assert cp.index.is_unique
 checks=[];schema={};residual=None
 for svc in q['primary_networks']+[q['additional_flagged_emergency_sensitivity']]:
  cum=read(tz,f'subsection/{svc}/territorial_cumulative.csv.gz',dtype={'geography_code':str})
  if svc in q['primary_networks']:
   scum=read(tz,f'section/{svc}/territorial_cumulative.csv.gz',dtype={'geography_code':str})
  before=None
  for sc in 'ABC':
   files=[p for p in found if p.startswith(f'cells/{svc}_{sc}_')];assert len(files)==8
   r=pd.concat([read(found[f],f,dtype=dt) for f in files],ignore_index=True).sort_values('bgri2021').reset_index(drop=True)
   assert np.array_equal(r.bgri2021,ids) and np.array_equal(r.population_2021,d.population_2021)
   t=r.seconds.to_numpy(float);ot=r.prior_seconds.to_numpy(float);v=np.isfinite(t);ov=np.isfinite(ot)
   assert int(d.population_2021[~v].sum())==72 and int((~v&(d.population_2021>0)).sum())==27
   assert int(d.population_2021[~ov].sum())==1947 and not (ov&~v&(d.population_2021>0)).any()
   assert (r.loc[v,'nearest_facility_id'].notna()).all()
   if residual is None:residual=d.loc[~v&(d.population_2021>0),['bgri2021','municipality_code','municipality_name','nuts3_2024','population_2021','origin_point_method']].copy()
   else:assert set(residual.bgri2021)==set(r.bgri2021[~v&(d.population_2021>0)])
   if before is not None:assert np.array_equal(np.isfinite(before),v) and (t[v]+1e-6>=before[v]).all()
   before=t
   # Compare every territorial threshold count using independent summation from serialized route rows.
   a=agree(cum[cum.scenario==sc],calc(d,t,A,geo))
   o=calc(d,ot,A,geo).set_index(KEY).sort_index()
   c=cp.loc[(svc,sc)].sort_index();assert c.index.equals(a.index)
   ex=np.column_stack([a.population,a.population_routed,a.population_le,o.population_routed,o.population_le,a.population_le-o.population_le])
   assert np.array_equal(c[actualcols].to_numpy(),ex)
   if svc in q['primary_networks']:
    ss=agree(scum[scum.scenario==sc],calc(sec,t[ri],SA,sg))
   checks.append({'service':svc,'scenario':sc,'subsection_threshold_rows':len(a),'section_threshold_rows':len(ss) if svc in q['primary_networks'] else 0,'prior_reconciliation':'PASS'})
   schema['cell']=list(r.columns)
  log('Independent territorial and prior threshold reconciliation PASS: '+svc)
 # Compact materiality tables (point 6 comparisons). Preserve all denominators and separate sensitivity.
 cf=cp.reset_index();f=cf[(cf.age_group=='TOTAL')&cf.threshold_minutes.isin([15,30])&cf.service.isin(q['primary_networks'])].copy()
 f['prior_pct_le']=100*f.prior_population_le/f.population;f['updated_pct_le']=100*f.updated_population_le/f.population
 top=f[f.level=='MUNICIPIO'].assign(abs_pp=lambda x:x.delta_pct_points.abs()).sort_values('abs_pp',ascending=False).head(30)
 agreement=read(tz,'section/common_age_spatial_suitability_thresholds.csv.gz',dtype={'geography_code':str})
 age=agreement[(agreement.level=='NUTS2')&agreement.threshold_minutes.isin([15,30])].copy()
 age['abs_disagreement_pct']=100*age.absolute_disagreement_pop/age.population
 assert len(age)==11*3*4*2
 report={'state':'R8_INDEPENDENT_READBACK_PASS','run_id':RUN,'R7_manifest_blob':BLOB,'R7_release':m['release_tag'],'verified_members':len(found),'checks':checks,'regional_15_30_delta':records(f[f.level=='NUTS2']),'nuts3_15_30_delta':records(f[f.level=='NUTS3']),'largest_municipal_15_30_changes':records(top),'residual_municipality_counts':records(residual.groupby(['municipality_code','municipality_name']).agg(subsections=('bgri2021','size'),population=('population_2021','sum')).reset_index()),'section_regional_15_30_common_age_suitability':records(age),'limitations':q['limitations'],'consumer_contract':{'cell_files':'cells/{service}_{scenario}_{nuts3_2024}.csv.gz; long by service, join by bgri2021 (string). seconds is admitted travel time; prior_seconds historical; no_data NaN; exclude diagnostics from time classes.','threshold_files':'subsection/{service}/territorial_cumulative.csv.gz and section/{service}/territorial_cumulative.csv.gz; keys scenario/level/geography_code/age_group/threshold_minutes; use pct_le population denominator including NO_DATA.','section_files':'Native section counts and representative BGRI; section-level suitability is complementary, do not impute to subsections.','compatibility':'New explicitly versioned layout; not a transparent replacement for legacy wide-file consumers. Old product manifests and paths are unchanged. Legacy consumers stay pinned until migrated and verified.','cell_columns':schema['cell'],'frozen_editorial':'TdR339 476-site reference and CTT facility sensitivity not recalculated by R7; preserve.'}}
 # Non-destructive registration: verify exact prior manifest links, append product to both private registries.
 head=call('GET','/git/ref/heads/'+BRANCH)['object']['sha']
 for path in PRIOR:
  x,h=get(path,head);y,h0=get(path,PIN);assert h==h0,(path,h,h0)
 index,ib=get('statistics/derived/index.json',head)
 evidence,eb=get('statistics/internal-assessment/index.json',head)
 assert not any(x['product_id']==PRODUCT for x in index['products']) and PRODUCT not in evidence['derived_records']
 state='PASS_WITH_EXPLICIT_SOURCE_AND_MODEL_RESERVATIONS'
 sources=['F67','F18','F68','F66','F207','F209','F237','F238','F239']
 decision={'status':'PROJECT_INTERNAL_ASSESSMENT_ENABLED_WITHIN_LAWFUL_SCOPE','project_authorized':True,'procedural_hold':False,'availability_class':'QUALIFIED_MODELLED_OR_DIAGNOSTIC','scope':'Stabilized BGRI 2021 origin-based primary accessibility for 11 facility configurations and A/B/C; separate flagged emergency sensitivity. Native section ages complementary, no interpolation. No automatic editorial or external admission; frozen references and facility inventories unchanged.','policy_path':'statistics/internal-assessment/POLICY.md','assessment_registry_path':'statistics/internal-assessment/index.json','producer_rights_extended':False,'external_admission_changed':False,'public_delivery_changed':False}
 title='Mobilidade Norte — acessibilidade rodoviária a serviços de interesse geral, origens BGRI estabilizadas e grupos etários'
 m.update(schema_version='1.0.0',title=title,evidence_class='estimated',release_status='REGISTERED_PRIVATE_ANALYTICAL_PRODUCT',qa_state=state,source_set_ids=sources,internal_assessment=decision,readback={'report_path':ROOT+'R8_readback.json','run_id':RUN,'state':'PASS','original_candidate_manifest_blob':BLOB},consumer_contract=report['consumer_contract'],registered_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
 entry=dict(product_id=PRODUCT,version=m['version'],title=title,manifest_path=ROOT+'manifest.json',site_access='private',public_delivery_authorized=False,evidence_class='estimated',release_tag=m['release_tag'],release_url=m['release_url'],theme_ids=['accessibility','roads'],source_set_ids=sources,catalogue_state=state,qa_state=state,internal_assessment=decision,layout='Explicit new versioned unified layout; prior products retained',prior_products=q['prior_products'])
 index['products'].append(entry)
 evidence['derived_records'][PRODUCT]=dict(product_id=PRODUCT,manifest_path=ROOT+'manifest.json',source_set_ids=sources,prior_catalogue_state=state,decision=decision,prior_site_access='private',asset_links=len(m['release_assets']),qualification='Independent readback and territorial reconciliation; legacy compatibility not assumed.')
 evidence['registered_derived_product_count']=len(evidence['derived_records'])
 report['registration']={'product_id':PRODUCT,'version':m['version'],'previous_private_head':head,'prior_manifest_blobs_unchanged':len(PRIOR),'canonical_observation_delta':0,'public_delivery_changed':False,'legacy_consumer_switch':False}
 files={ROOT+'manifest.json':js(m),ROOT+'qa.json':js(q),ROOT+'R8_readback.json':js(report),ROOT+'README.md':tz.read('README.md')+b'\nR8 readback: independently validated, registered as distinct private analytical product. See R8_readback.json for changes and consumer contract.\n','statistics/derived/index.json':js(index),'statistics/internal-assessment/index.json':js(evidence)}
 elems=[]
 for path,b in files.items():
  expected_blob=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
  obj=call('POST','/git/blobs',{'content':base64.b64encode(b).decode(),'encoding':'base64'});assert obj['sha']==expected_blob
  elems.append(dict(path=path,mode='100644',type='blob',sha=obj['sha']))
 tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+head)['tree']['sha'],'tree':elems})['sha']
 com=call('POST','/git/commits',{'message':'Register independently verified MN-SIG stabilized origin private product; preserve frozen references','tree':tree,'parents':[head]})['sha']
 assert call('GET','/git/ref/heads/'+BRANCH)['object']['sha']==head
 call('PATCH','/git/refs/heads/'+BRANCH,{'sha':com,'force':False})
 assert call('GET','/git/ref/heads/'+BRANCH)['object']['sha']==com
 for path in PRIOR:assert get(path,com)[1]==get(path,head)[1]
 for x in elems:assert get(x['path'],com)[1]==x['sha'] if x['path'].endswith('.json') else True
 log('R8 validated and registered distinct analytical product: '+com)
 for z in zs.values():z.close()
if __name__=='__main__':main()

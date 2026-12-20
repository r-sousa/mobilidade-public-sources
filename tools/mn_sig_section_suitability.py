#!/usr/bin/env python3
"""Compare section representative travel times against fixed subsection model; no age disaggregation."""
import os,pathlib,zipfile,json,base64,hashlib,urllib.error,io
import numpy as np,pandas as pd
import mn_sig_bgri_scenarios as b
from mn_f68_cos2025_refresh import call,gh,sha,js,contents,DATE,REPO,BRANCH,RUN,CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-section-test';P.mkdir(exist_ok=True)
OUT=P/'products';OUT.mkdir(exist_ok=True)
ROOT='statistics/derived/service-accessibility/20261220/bgri-section-suitability-v0.1.0'
PIN='7436bb764da53c9df5493c13ec7eb2ac251682d8'
TAG='mn-sig-section-suitability-'+RUN
BASE='statistics/derived/service-accessibility/'
PRODUCTS=[('20261219/bgri2021-n1-v2.0',['CSP','SCHOOLS','EMERGENCY']),('20261219/edu23-v1.0.0',['ISCED2_ALL','ISCED2_PUBLIC','ISCED3_ALL','ISCED3_PUBLIC']),('20261220/cidadao-v1.0.0',['CIDADAO_ALL','LOJA_CIDADAO','ESPACO_CIDADAO','CIDADAO_NORTE_ONLY'])]
def save(d,k):
 p=OUT/k;d.to_csv(p,index=False,compression={'method':'gzip','mtime':0} if str(p).endswith('.gz') else None,na_rep='',float_format='%.8f');return p
def write(k,o):
 p=OUT/k;p.write_bytes(js(o));return p
def load_manifest(rel):
 m=json.loads(b.raw(BASE+rel+'/manifest.json',PIN));a=next(a for a in m['release_assets'] if 'cells.zip' in a['name'])
 path=b.get_release(m['release_tag'],a['name'],a)
 return m,path
def read(z,m,prefix):
 selected=[x for x in m['file_manifest'] if x['path'].startswith('cells/') and prefix(x['path'])]
 assert len(selected)==8,len(selected)
 ds=[]
 for a in selected:
  bb=z.read(a['path']);assert len(bb)==a['bytes'] and hashlib.sha256(bb).hexdigest()==a['sha256']
  ds.append(pd.read_csv(io.BytesIO(bb),compression='gzip',dtype={x:str for x in b.IDCOLS}))
 d=pd.concat(ds,ignore_index=True).sort_values('bgri2021').reset_index(drop=True)
 assert len(d)==69338 and d.bgri2021.is_unique
 return d
def make_origins(d):
 assert d.bgri2021.str.len().eq(11).all(),d.bgri2021.str.len().value_counts().to_dict()
 d=d.copy();d['section_id']=d.bgri2021.str[:9]
 assert d.section_id.nunique()==3493 and d.population_2021.sum()==3586586
 assert (d.section_id.str[:4]==d.municipality_code).all()
 pop=d.population_2021.to_numpy(np.int64);xy=d[['easting_3763_m','northing_3763_m']].to_numpy(float)
 assert np.isfinite(xy).all()
 s=[];mapping=np.full(len(d),-1,dtype=int)
 for sid,ix in d.groupby('section_id',sort=True).indices.items():
  g=d.iloc[ix];assert g.municipality_code.nunique()==g.nuts3_2024.nunique()==1
  w=pop[ix];inh=ix[w>0];pool=inh if len(inh) else ix
  ctr=np.average(xy[ix],axis=0,weights=w) if w.sum() else xy[ix].mean(axis=0)
  r=int(pool[np.argmin(np.sum((xy[pool]-ctr)**2,axis=1))]);dist=np.linalg.norm(xy[ix]-xy[r],axis=1)
  row={'section_id':sid,'representative_bgri2021':d.bgri2021.iloc[r],'municipality_code':g.municipality_code.iloc[0],'municipality_name':g.municipality_name.iloc[0],'nuts3_2024':g.nuts3_2024.iloc[0],'nuts3_name':g.nuts3_name.iloc[0],'subsections':len(ix),'inhabited_subsections':len(inh),'representative_easting':float(xy[r,0]),'representative_northing':float(xy[r,1]),'mean_population_distance_m':float(np.average(dist,weights=w)) if w.sum() else None,'max_inhabited_distance_m':float(np.max(dist[w>0])) if w.sum() else None,'representative_index':r}
  row.update({c:int(g[c].sum()) for c in b.AGES.values()});mapping[ix]=len(s);s.append(row)
 assert (mapping>=0).all()
 sec=pd.DataFrame(s);assert sec.population_2021.sum()==3586586
 # Cross-check the native acquired section archive; join observed age counts only at their original level.
 receipt=json.loads(b.raw('statistics/source-sets/F67/representations/2021-sections-norte/acquisition-receipt.json','18edef713400f64975a33c447848eb470b03e315'))
 aa=next(a for a in receipt['release_assets'] if a['name'].endswith('.csv.gz'));fp=b.get_release(receipt['release_tag'],aa['name'],aa)
 q=pd.read_csv(fp,dtype={'section_id':str,'DTMN21':str,'DTMNFR21':str,'SECNUM21':str})
 assert q.section_id.is_unique and set(q.section_id)==set(sec.section_id)
 qq=sec.merge(q.drop(columns=['DTMN21','DTMNFR21','SECNUM21']),on='section_id',validate='one_to_one')
 for a,c in [('N_INDIVIDUOS','population_2021'),('N_INDIVIDUOS_0A14','population_0_14'),('N_INDIVIDUOS_65_OU_MAIS','population_65plus')]:assert (qq[a]==qq[c]).all(),a
 save(qq.drop(columns='representative_index'),'section_representatives.csv.gz')
 return d,sec,mapping
def test(d,sec,mp,sc,svc,t,summary,thresholds,diagnostics):
 rep=t[sec.representative_index.to_numpy()];pred=rep[mp]
 # Evaluates only common native age counts; never creates detailed age counts below section.
 band_actual=b.band(t);band_rep=b.band(pred)
 origpop=d.population_2021.to_numpy(np.int64)
 for level,code,name,ix in b.group_indices(d):
  x=t[ix];y=pred[ix];v=np.isfinite(x);u=np.isfinite(y);both=v&u
  for age,col in b.AGES.items():
   w=d[col].to_numpy(np.int64)[ix];pop=int(w.sum());p=int(w[both].sum())
   ax=b.stats(x[v],w[v]);ay=b.stats(y[u],w[u]);err=b.stats(np.abs(x[both]-y[both]),w[both])
   h=dict(service=svc,scenario=sc,level=level,geography_code=code,geography_name=name,age_group=age,population=pop,subsection_routed=int(w[v].sum()),section_routed=int(w[u].sum()),both_routed=p,coverage_disagreement_pop=int(w[v!=u].sum()))
   summary.append(h|{'subsection_'+k:a for k,a in ax.items()}|{'section_'+k:a for k,a in ay.items()}|dict(mean_bias_minutes=(ay['mean_minutes']-ax['mean_minutes']) if ax['mean_minutes'] is not None and ay['mean_minutes'] is not None else None,mae_minutes=err['mean_minutes'],p90_abs_error_minutes=err['p90_minutes'],class_agreement_pop=int(w[band_actual[ix]==band_rep[ix]].sum()),class_agreement_pct=100*int(w[band_actual[ix]==band_rep[ix]].sum())/pop if pop else None))
   for th in b.BREAKS:
    ac=v&(x<=th);pr=u&(y<=th);n1=int(w[ac].sum());n2=int(w[pr].sum());dis=int(w[ac!=pr].sum())
    thresholds.append(h|dict(threshold_minutes=int(th/60),subsection_population_le=n1,section_population_le=n2,subsection_pct_le=100*n1/pop if pop else None,section_pct_le=100*n2/pop if pop else None,delta_pp=100*(n2-n1)/pop if pop else None,absolute_disagreement_pop=dis,disagreement_pct=100*dis/pop if pop else None,section_understates_access_population=int(w[ac&~pr].sum()),section_overstates_access_population=int(w[pr&~ac].sum())))
  # Native section-level time uncertainty is assessed with existing inhabited subsection routes.
 for j,ix in enumerate(d.groupby('section_id',sort=True).indices.values()):
  w=origpop[ix];tt=t[ix];v=np.isfinite(tt)&(w>0);valid=tt[v];r=rep[j];row={'section_id':sec.section_id.iloc[j],'scenario':sc,'service':svc,'population':int(w.sum()),'representative_seconds':r,'benchmark_routed_population':int(w[v].sum()),'subsection_min_seconds':float(np.min(valid)) if len(valid) else None,'subsection_max_seconds':float(np.max(valid)) if len(valid) else None,'benchmark_mean_seconds':float(np.average(tt[v],weights=w[v])) if len(valid) else None}
  for th in b.BREAKS:
   q=int(w[v&(tt<=th)].sum());row['benchmark_le'+str(int(th/60))]=q;row['straddles_'+str(int(th/60))]=bool(q>0 and q<int(w[v].sum()))
  diagnostics.append(row)
 print('BENCHMARK '+sc+' / '+svc,flush=True)
def main():
 assert call('GET','')['private'] is True
 summary=[];thr=[];diag=[];base=None;sec=None;mp=None;inputs=[]
 for i,(rel,services) in enumerate(PRODUCTS):
  m,path=load_manifest(rel);inputs.append({'product_id':m['product_id'],'version':m['version'],'manifest_path':BASE+rel+'/manifest.json','pin':PIN,'cells_archive':next(a for a in m['release_assets'] if 'cells.zip' in a['name'])})
  with zipfile.ZipFile(path) as z:
   assert z.testzip() is None
   for sc in b.SCENARIOS:
    if i==0:
     x=read(z,m,lambda p:p.endswith('_scenario_'+sc+'.csv.gz'))
     if base is None:base,sec,mp=make_origins(x)
     assert np.array_equal(x.bgri2021,base.bgri2021)
     for c in b.AGES.values():assert np.array_equal(x[c],base[c])
     for svc in services:test(base,sec,mp,sc,svc,x[svc.lower()+'_seconds'].to_numpy(float),summary,thr,diag)
    else:
     for svc in services:
      x=read(z,m,lambda p:p.startswith('cells/'+svc+'_'+sc+'_'))
      assert np.array_equal(x.bgri2021,base.bgri2021)
      for c in b.AGES.values():assert np.array_equal(x[c],base[c])
      test(base,sec,mp,sc,svc,x.seconds.to_numpy(float),summary,thr,diag)
 a=pd.DataFrame(summary);t=pd.DataFrame(thr);g=pd.DataFrame(diag)
 assert len(a)==33*95*4 and len(t)==len(a)*6 and len(g)==33*3493
 for k,z in t.groupby(['service','scenario','age_group','threshold_minutes']):
  for col in ['population','subsection_population_le','section_population_le','absolute_disagreement_pop']:
   assert z.loc[z.level=='NUTS2',col].sum()==z.loc[z.level=='NUTS3',col].sum()==z.loc[z.level=='MUNICIPIO',col].sum()
 save(a,'territorial_error_metrics.csv.gz');save(t,'territorial_threshold_comparison.csv.gz');save(g,'section_route_diagnostics.csv.gz')
 save(a[a.level=='NUTS2'],'norte_error_metrics.csv');save(t[t.level=='NUTS2'],'norte_threshold_comparison.csv')
 save(a[a.level=='NUTS3'],'nuts3_error_metrics.csv');save(t[t.level=='NUTS3'],'nuts3_threshold_comparison.csv')
 principal={'CSP':15,'SCHOOLS':15,'EMERGENCY':30,'ISCED2_ALL':15,'ISCED2_PUBLIC':15,'ISCED3_ALL':15,'ISCED3_PUBLIC':15,'CIDADAO_ALL':30,'CIDADAO_NORTE_ONLY':30,'LOJA_CIDADAO':30,'ESPACO_CIDADAO':30}
 t['principal_threshold']=t.service.map(principal);p=t[t.threshold_minutes==t.principal_threshold].copy()
 save(p,'principal_threshold_comparison.csv.gz')
 n=p[(p.level=='NUTS2')&(p.age_group=='TOTAL')].merge(a[(a.level=='NUTS2')&(a.age_group=='TOTAL')][['service','scenario','mae_minutes','mean_bias_minutes','p90_abs_error_minutes','class_agreement_pct']],on=['service','scenario'])
 for idx,r in n.iterrows():
  z=p[(p.level=='MUNICIPIO')&(p.age_group=='TOTAL')&(p.service==r.service)&(p.scenario==r.scenario)]
  n.loc[idx,'municipalities_abs_delta_gt_2pp']=int((z.delta_pp.abs()>2).sum());n.loc[idx,'municipalities_abs_delta_gt_5pp']=int((z.delta_pp.abs()>5).sum());n.loc[idx,'worst_municipality_abs_delta_pp']=float(z.delta_pp.abs().max())
  z=g[(g.service==r.service)&(g.scenario==r.scenario)];n.loc[idx,'sections_straddling_threshold']=int(z['straddles_'+str(int(r.threshold_minutes))].sum())
 save(n,'norte_principal_threshold_suitability.csv')
 qa={'status':'BENCHMARK_COMPLETED_NO_DEMOGRAPHIC_INTERPOLATION','population':3586586,'subsections':len(base),'sections':len(sec),'inhabited_sections':int((sec.population_2021>0).sum()),'representative_method':'Existing inhabited subsection origin nearest total-population-weighted section centre; zero-population section nearest unweighted centre. Same fixed representative for all networks and scenarios. No new routing or age-location estimation.','median_subsections_per_section':float(sec.subsections.median()),'max_subsections_per_section':int(sec.subsections.max()),'population_weighted_mean_origin_distance_m':float(np.average(sec.mean_population_distance_m.fillna(0),weights=sec.population_2021)),'median_section_max_inhabited_distance_m':float(sec.max_inhabited_distance_m.median()),'p90_section_max_inhabited_distance_m':float(sec.max_inhabited_distance_m.quantile(.9)),'summary_rows':len(a),'threshold_rows':len(t),'section_diagnostic_rows':len(g),'inputs':inputs,'thresholds_assessment_assumptions':'Principal CSP/schools/ISCED2/ISCED3 15 min, urgency/citizen 30 min; all 5/10/15/30/45/60 computed. Exploratory municipal error flags at 2 and 5 pp not formal acceptance limits.','native_section_source_receipt':'statistics/source-sets/F67/representations/2021-sections-norte/acquisition-receipt.json','native_section_source_pin':'18edef713400f64975a33c447848eb470b03e315','native_age_counts_joined_only_at_section_level':True,'native_section_key_and_three_common_age_counts_exact':'PASS','public_delivery_authorized':False}
 write('qa.json',qa);print('QA '+json.dumps(qa),flush=True)
 print('REGIONAL_B '+n[n.scenario=='B'][['service','threshold_minutes','subsection_pct_le','section_pct_le','delta_pp','disagreement_pct','mae_minutes','p90_abs_error_minutes','class_agreement_pct','municipalities_abs_delta_gt_2pp','municipalities_abs_delta_gt_5pp','worst_municipality_abs_delta_pp','sections_straddling_threshold']].to_json(orient='records'),flush=True)
 (OUT/'README.md').write_text('# BGRI 2021 section spatial suitability — internal benchmark\n\nNo age demographic interpolation. Compare a fixed inhabited subsection representative of each statistical section with all 69,338 observed subsection origins using the existing road-access estimates, total and broad official ages only. Does not claim detailed age accessibility below the section level. Report all differences including coverage, timing, classification, local errors and threshold-straddling. A representative is an approximation to access at section resolution, not demographic allocation.\n')
 publish(qa)
def publish(qa):
 files=sorted(OUT.iterdir());p=P/'MN-SIG-section-suitability.zip'
 with zipfile.ZipFile(p,'w',zipfile.ZIP_DEFLATED) as z:
  for f in files:z.write(f,f.name)
 with zipfile.ZipFile(p) as z:assert z.testzip() is None
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG BGRI section spatial suitability diagnostic','--notes','Private internal benchmark; no demographic interpolation.')
 rel=call('GET','/releases/tags/'+TAG);vr=P/'readback';vr.mkdir(exist_ok=True)
 gh('release','upload',TAG,str(p),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',p.name,'--dir',str(vr));assert sha(vr/p.name)==sha(p)
 m={'product_id':'MN-SIG-BGRI-SECTION-SUITABILITY','version':'0.1.0','title':'Mobilidade Norte — diagnóstico de adequação espacial das secções estatísticas BGRI 2021','release_tag':TAG,'release_url':rel['html_url'],'release_assets':[dict(name=p.name,bytes=p.stat().st_size,sha256=sha(p),readback='PASS')],'file_manifest':[dict(path=f.name,bytes=f.stat().st_size,sha256=sha(f)) for f in files],'qa':qa,'authority':'PRIVATE_ANALYTICAL_LAYER','evidence_class':'estimated','site_access':'private','public_delivery_authorized':False,'code_commit':CODE,'completed_at':DATE(),'canonical_source_set_delta':0,'canonical_observation_delta':0}
 write('manifest.json',m)
 for i in range(5):
  h=call('GET','/git/ref/heads/'+BRANCH)['object']['sha'];idx,_=contents('statistics/derived/index.json',h);cat,_=contents('statistics/catalogue-current.json',h)
  e={'product_id':m['product_id'],'version':m['version'],'title':m['title'],'manifest_path':ROOT+'/manifest.json','release_tag':TAG,'release_url':m['release_url'],'site_access':'private','public_delivery_authorized':False,'evidence_class':'estimated','qa_state':qa['status']}
  assert not any(x['product_id']==e['product_id'] for x in idx['products']);idx['products'].append(e);cat['mn_sig_section_suitability']=e
  f={'statistics/derived/index.json':js(idx),'statistics/catalogue-current.json':js(cat)}
  for n in ['manifest.json','qa.json','README.md','norte_principal_threshold_suitability.csv','norte_error_metrics.csv','norte_threshold_comparison.csv']:f[ROOT+'/'+n]=(OUT/n).read_bytes()
  elems=[]
  for path,bb in f.items():
   oid=call('POST','/git/blobs',{'content':base64.b64encode(bb).decode(),'encoding':'base64'})['sha'];assert oid==hashlib.sha1(b'blob '+str(len(bb)).encode()+b'\0'+bb).hexdigest();elems.append(dict(path=path,mode='100644',type='blob',sha=oid))
  tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+h)['tree']['sha'],'tree':elems})['sha']
  cm=call('POST','/git/commits',{'message':'MN: register section-level accessibility spatial suitability benchmark without age interpolation','tree':tree,'parents':[h]})['sha']
  try:call('PATCH','/git/refs/heads/'+BRANCH,{'sha':cm,'force':False})
  except urllib.error.HTTPError as ex:
   if ex.code not in (409,422):raise
   continue
  for e1 in elems:assert call('GET','/contents/'+e1['path']+'?ref='+cm)['sha']==e1['sha']
  print('BENCHMARK_REGISTERED '+cm,flush=True);return
 raise RuntimeError('Catalogue contention; private release retained')
if __name__=='__main__':main()

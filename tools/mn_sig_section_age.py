#!/usr/bin/env python3
"""Native INE section age counts + validated section travel times: private analytical products."""
import os,pathlib,zipfile,io,json,base64,hashlib,urllib.error
import numpy as np
import pandas as pd
import mn_sig_bgri_scenarios as b
from mn_f68_cos2025_refresh import call,gh,sha,js,contents,DATE,REPO,BRANCH,RUN,CODE
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-sig-section-age';P.mkdir(exist_ok=True)
OUT=P/'products';OUT.mkdir(exist_ok=True)
ROOT='statistics/derived/service-accessibility/20261220/bgri-section-age-v1.0.0'
TESTROOT='statistics/derived/service-accessibility/20261220/bgri-section-suitability-v0.1.0'
TESTPIN='2ceba7d0507c4ee1d31fc58e0f3195a6bf7a8341'
SRCPATH='statistics/source-sets/F67/representations/2021-sections-norte/acquisition-receipt.json'
SRCPIN='18edef713400f64975a33c447848eb470b03e315'
TAG='mn-sig-section-age-v1-'+RUN
SERVICES=['CSP','SCHOOLS','EMERGENCY','ISCED2_ALL','ISCED2_PUBLIC','ISCED3_ALL','ISCED3_PUBLIC','CIDADAO_ALL','LOJA_CIDADAO','ESPACO_CIDADAO','CIDADAO_NORTE_ONLY']
SCENARIOS=['A','B','C'];TH=[5,10,15,30,45,60]
BANDS=b.BANDS;BREAKS=b.BREAKS
NATIVE={f'AGE_{i}_{i+4}':f'N_INDIVIDUOS_{i}A{i+4}' for i in range(0,75,5)}|{'AGE_75PLUS':'N_INDIVIDUOS_75_OU_MAIS'}
BROAD={'TOTAL':'N_INDIVIDUOS','AGE_0_14':'N_INDIVIDUOS_0A14','AGE_15_24':'N_INDIVIDUOS_15A24','AGE_25_64':'N_INDIVIDUOS_25A64','AGE_65PLUS':'N_INDIVIDUOS_65_OU_MAIS','AGE_15_64':'DERIVED_SUM_15_64'}
AGES=BROAD|NATIVE;DETAIL=list(NATIVE)
PRINC={s:30 if s in ['EMERGENCY','CIDADAO_ALL','LOJA_CIDADAO','ESPACO_CIDADAO','CIDADAO_NORTE_ONLY'] else 15 for s in SERVICES}
COMMON=['TOTAL','AGE_0_14','AGE_15_64','AGE_65PLUS'];KEYS=['scenario','service','level','geography_code','age_group']
def save(d,k):
 p=OUT/k;d.to_csv(p,index=False,compression={'method':'gzip','mtime':0} if str(p).endswith('.gz') else None,na_rep='',float_format='%.8f');return p
def write(k,o):
 p=OUT/k;p.write_bytes(js(o));return p
def read(z,m,name,**kw):
 ex=next(x for x in m['file_manifest'] if x['path']==name);bb=z.read(name)
 assert len(bb)==ex['bytes'] and hashlib.sha256(bb).hexdigest()==ex['sha256'],name
 return pd.read_csv(io.BytesIO(bb),compression='gzip' if name.endswith('.gz') else None,**kw)
def load():
 src=json.loads(b.raw(SRCPATH,SRCPIN));m=json.loads(b.raw(TESTROOT+'/manifest.json',TESTPIN))
 assert src['qa']['sections']==3493 and src['qa']['exact_reconciliation_total_under15_65plus']=='PASS_ALL_SECTIONS'
 assert m['qa']['native_section_key_and_three_common_age_counts_exact']=='PASS' and m['qa']['status']=='BENCHMARK_COMPLETED_NO_DEMOGRAPHIC_INTERPOLATION'
 a=next(x for x in src['release_assets'] if x['name'].endswith('.csv.gz'));fp=b.get_release(src['release_tag'],a['name'],a)
 native=pd.read_csv(fp,dtype={'section_id':str,'DTMN21':str,'DTMNFR21':str,'SECNUM21':str}).sort_values('section_id').reset_index(drop=True)
 assert native.section_id.is_unique and len(native)==3493
 p=b.get_release(m['release_tag'],m['release_assets'][0]['name'],m['release_assets'][0])
 with zipfile.ZipFile(p) as z:
  assert z.testzip() is None
  reps=read(z,m,'section_representatives.csv.gz',dtype={'section_id':str,'representative_bgri2021':str,'municipality_code':str,'nuts3_2024':str}).sort_values('section_id').reset_index(drop=True)
  routes=read(z,m,'section_route_diagnostics.csv.gz',dtype={'section_id':str})
  bench=read(z,m,'territorial_error_metrics.csv.gz',dtype={'geography_code':str})
  thr=read(z,m,'territorial_threshold_comparison.csv.gz',dtype={'geography_code':str})
  principal=read(z,m,'principal_threshold_comparison.csv.gz',dtype={'geography_code':str})
 assert np.array_equal(reps.section_id,native.section_id) and np.array_equal(reps.municipality_code,native.DTMN21)
 cols=list(NATIVE.values())+list(BROAD.values())[:-1]
 for c in cols:
  assert native[c].notna().all() and (native[c]>=0).all() and (native[c]%1==0).all()
  assert np.array_equal(native[c],reps[c]),c
  native[c]=native[c].astype(np.int64)
 for c,v in src['qa']['native_age_totals'].items():assert int(native[c].sum())==v
 assert (native[list(NATIVE.values())].sum(axis=1)==native.N_INDIVIDUOS).all() and native.N_INDIVIDUOS.sum()==3586586
 native['DERIVED_SUM_15_64']=native.N_INDIVIDUOS_15A24+native.N_INDIVIDUOS_25A64
 assert (native.DERIVED_SUM_15_64+native.N_INDIVIDUOS_0A14+native.N_INDIVIDUOS_65_OU_MAIS==native.N_INDIVIDUOS).all()
 assert len(routes)==3493*33 and set(routes.service)==set(SERVICES) and set(routes.scenario)==set(SCENARIOS) and not routes.duplicated(['section_id','service','scenario']).any()
 d=reps[['section_id','representative_bgri2021','municipality_code','municipality_name','nuts3_2024','nuts3_name','subsections','inhabited_subsections','representative_easting','representative_northing','mean_population_distance_m','max_inhabited_distance_m']].copy()
 for age,c in AGES.items():d[age]=native[c].to_numpy(np.int64)
 assert d.municipality_code.nunique()==86 and d.nuts3_2024.nunique()==8
 for age,c in AGES.items():assert int(d[age].sum())==int(native[c].sum())
 save(d,'section_observed_population_and_representatives.csv.gz')
 counts=[dict(age_group=k,native_variable=v,age_population=int(d[k].sum()),weight_type='OBSERVED_INE_SECTION' if k!='AGE_15_64' else 'EXACT_SUM_OF_NATIVE_INE_SECTION_GROUPS',disjoint_16_band=k in DETAIL) for k,v in AGES.items()]
 save(pd.DataFrame(counts),'age_group_dictionary.csv')
 info={'source_receipt':SRCPATH,'source_pin':SRCPIN,'source_release':src['release_url'],'source_age_asset':a,'suitability_manifest':TESTROOT+'/manifest.json','suitability_pin':TESTPIN,'suitability_release':m['release_url'],'suitability_asset':m['release_assets'][0],'native_section_population_and_all_age_columns_identity':'PASS'}
 return d,routes,bench,thr,principal,info
def group_indices(d):
 groups=[('NUTS2','PT11','Norte',np.arange(len(d)))]
 for level,key,name in [('NUTS3','nuts3_2024','nuts3_name'),('MUNICIPIO','municipality_code','municipality_name')]:
  for code,ix in d.groupby(key,sort=True).indices.items():groups.append((level,code,d[name].iloc[ix[0]],ix))
 assert len(groups)==95
 return groups
def policy(level):
 return 'REGIONAL_COMPLEMENT' if level=='NUTS2' else 'CHECK_TERRITORIAL_SUITABILITY' if level=='NUTS3' else 'CONDITIONAL_LOCAL_USE'
def hrow(s,sc,lev,code,name,age,pop,routed,ns,nr):
 return dict(service=s,scenario=sc,level=lev,geography_code=code,geography_name=name,age_group=age,population=pop,population_routed=routed,population_no_data=pop-routed,sections=ns,sections_routed=nr,coverage_pct=100*routed/pop if pop else None,spatial_use=policy(lev),principal_threshold_minutes=PRINC[s])
def main():
 assert call('GET','')['private'] is True
 d,routes,bench,benchmark,principal,inputs=load()
 groups=group_indices(d);weights=d[list(AGES)].to_numpy(np.int64);popd=weights[:,0]
 res={};route_rows=[];summary=[];cumulative=[];tail=[];trans=[]
 for service in SERVICES:
  for sc in SCENARIOS:
   q=routes[(routes.service==service)&(routes.scenario==sc)].sort_values('section_id').reset_index(drop=True);assert np.array_equal(q.section_id,d.section_id) and np.array_equal(q.population,popd)
   t=q.representative_seconds.to_numpy(float);valid=np.isfinite(t);assert (t[valid]>=0).all()
   bpop=q.benchmark_routed_population.to_numpy(np.int64);assert ((bpop>=0)&(bpop<=popd)).all()
   mn=q.subsection_min_seconds.to_numpy(float);mx=q.subsection_max_seconds.to_numpy(float)
   assert np.all(t[valid]>=mn[valid]-1e-7) and np.all(t[valid]<=mx[valid]+1e-7)
   inc=bpop<popd;bc=b.band(t);res[sc,service]=t
   a=res['A',service];av=np.isfinite(a);assert np.array_equal(valid,av) and (t[valid]>=a[valid]-1e-6).all()
   if sc=='C':
    bt=res['B',service];assert np.array_equal(valid,np.isfinite(bt)) and (t[valid]>=bt[valid]-1e-6).all()
   o=q.copy();o['time_class']=np.array(BANDS)[bc];o['routing_status']=np.where(valid,'REPRESENTATIVE_ROUTED','NO_DATA');o['incomplete_subsection_route_coverage']=inc;route_rows.append(o)
   mixed={}
   for th in TH:
    x=q['benchmark_le'+str(th)].to_numpy(np.int64);assert ((x>=0)&(x<=bpop)).all()
    mix=(x>0)&(x<bpop);assert np.array_equal(mix,q['straddles_'+str(th)].astype(bool).to_numpy())
    mixed[th]=mix
   for level,code,name,ix in groups:
    tt=t[ix];aa=a[ix];vv=valid[ix];bb=bc[ix];inc1=inc[ix];n=len(ix);nr=int(vv.sum())
    for j,age in enumerate(AGES):
     w=weights[ix,j];pop=int(w.sum());routed=int(w[vv].sum());no=pop-routed
     h=hrow(service,sc,level,code,name,age,pop,routed,n,nr)
     y=h|b.stats(tt[vv],w[vv]);cc=np.bincount(bb,weights=w,minlength=8).astype(np.int64);assert int(cc.sum())==pop and cc[-1]==no
     for lbl,c in zip(BANDS,cc):
      y['pop_'+lbl]=int(c);y['pct_'+lbl]=100*int(c)/pop if pop else None
     summary.append(y)
     for th in TH:
      le=vv&(tt<=th*60);gt=vv&(tt>th*60);p1=int(w[le].sum());p2=int(w[gt].sum());assert p1+p2+no==pop
      mix1=mixed[th][ix];amb=mix1|inc1
      rec=h|dict(threshold_minutes=th,population_le=p1,population_gt=p2,pct_le=100*p1/pop if pop else None,pct_gt=100*p2/pop if pop else None,population_in_straddling_sections=int(w[mix1].sum()),population_in_incomplete_subsection_routing_sections=int(w[inc1].sum()),population_in_spatially_ambiguous_sections=int(w[amb].sum()),pct_in_spatially_ambiguous_sections=100*int(w[amb].sum())/pop if pop else None)
      cumulative.append(rec)
      if th in (30,60):
       prev=int(w[vv&(aa>th*60)].sum());new=int(w[gt&(aa<=th*60)].sum());assert prev+new==p2
       tail.append(rec|dict(population_gt_baseline_A=prev,population_newly_gt_vs_A=new,pct_gt_routed_group=100*p2/routed if routed else None,population_weighted_excess_person_minutes=float(np.dot(w[gt],(tt[gt]-th*60)/60)))|{'tail_'+k:v for k,v in b.stats(tt[gt],w[gt]).items()})
   print('AGE PRODUCTS '+sc+' / '+service,flush=True)
 for s in SERVICES:
  for f,l in [('A','B'),('A','C'),('B','C')]:
   lo=res[f,s];hi=res[l,s];v=np.isfinite(lo);assert np.array_equal(v,np.isfinite(hi))
   for th in (30,60):
    entered=v&(lo<=th*60)&(hi>th*60);persist=v&(lo>th*60)&(hi>th*60);leaving=v&(lo>th*60)&(hi<=th*60);assert not leaving.any()
    for level,code,name,ix in groups:
     for j,age in enumerate(AGES):
      w=weights[ix,j];trans.append(dict(service=s,scenario_from=f,scenario_to=l,threshold_minutes=th,level=level,geography_code=code,geography_name=name,age_group=age,population=int(w.sum()),population_newly_gt=int(w[entered[ix]].sum()),population_persist_gt=int(w[persist[ix]].sum()),population_exiting_gt=0,population_no_data=int(w[~v[ix]].sum()),spatial_use=policy(level)))
 a=pd.DataFrame(summary);c=pd.DataFrame(cumulative);ta=pd.DataFrame(tail);tr=pd.DataFrame(trans);rr=pd.concat(route_rows,ignore_index=True)
 n=33*95*len(AGES);assert len(a)==n and len(c)==n*6 and len(ta)==n*2 and len(tr)==n*2 and len(rr)==33*3493
 assert not a.duplicated(KEYS).any() and not c.duplicated(KEYS+['threshold_minutes']).any()
 countcols=['population','population_routed','population_no_data']+['pop_'+x for x in BANDS]
 checks=['population_le','population_gt','population_in_straddling_sections','population_in_incomplete_subsection_routing_sections','population_in_spatially_ambiguous_sections']
 # All disjoint native age groups reconcile exactly to total, as do the geographic partitions.
 for df,cols,k in [(a,countcols,KEYS),(c,['population','population_routed','population_no_data']+checks,KEYS+['threshold_minutes'])]:
  piv=df.pivot(index=[v for v in k if v!='age_group'],columns='age_group',values=cols)
  for col in cols:
   x=piv[col];assert (x.TOTAL==x[DETAIL].sum(axis=1)).all(),col
   assert (x.TOTAL==x.AGE_0_14+x.AGE_15_64+x.AGE_65PLUS).all(),col
  gk=[v for v in k if v not in ('level','geography_code')]
  geo=df.groupby(gk+['level'])[cols].sum().unstack('level')
  for col in cols:assert (geo[col].NUTS2==geo[col].NUTS3).all() and (geo[col].NUTS2==geo[col].MUNICIPIO).all(),col
 # Reproduce every common group of the spatial-suitability comparison at all geographies.
 u=a[a.age_group.isin(COMMON)].merge(bench,on=KEYS,validate='one_to_one',suffixes=('','_bench'))
 assert len(u)==len(bench)==33*95*4 and np.array_equal(u.population,u.population_bench) and np.array_equal(u.population_routed,u.section_routed)
 for col in ['mean_minutes','p50_minutes','p90_minutes','mean_worst_10pct_minutes','max_minutes']:
  assert np.allclose(u[col],u['section_'+col],atol=2e-7,rtol=0,equal_nan=True),col
 v=c[c.age_group.isin(COMMON)].merge(benchmark,on=KEYS+['threshold_minutes'],validate='one_to_one',suffixes=('','_bench'))
 assert len(v)==len(benchmark)==33*95*4*6 and np.array_equal(v.population_le,v.section_population_le) and np.array_equal(v.population_routed,v.section_routed)
 hdr=[x for x in a.columns if not x.startswith(('pop_','pct_')) and x not in ['mean_minutes','p50_minutes','p90_minutes','mean_worst_10pct_minutes','max_minutes']]
 cl=[]
 for i,band in enumerate(BANDS,1):
  z=a[hdr+['pop_'+band,'pct_'+band]].rename(columns={'pop_'+band:'class_population','pct_'+band:'share_pct'});z['time_class']=band;z['class_order']=i;cl.append(z)
 cl=pd.concat(cl,ignore_index=True);assert len(cl)==n*8
 for df,name in [(a,'territorial_summary.csv.gz'),(c,'territorial_cumulative.csv.gz'),(cl,'territorial_classes.csv.gz'),(ta,'territorial_tail_30_60.csv.gz'),(tr,'territorial_tail_transitions.csv.gz'),(rr,'section_route_diagnostics.csv.gz')]:save(df,name)
 for level,name in [('NUTS2','norte'),('NUTS3','nuts3'),('MUNICIPIO','municipal')]:
  # Municipal full files stay compressed; regional extracts are easy to consume.
  for df,suffix in [(a,'summary'),(c[c.threshold_minutes==c.principal_threshold_minutes],'principal_threshold'),(ta,'tails_30_60')]:
   save(df[df.level==level],name+'_'+suffix+('.csv' if level=='NUTS2' else '.csv.gz'))
 # Preserve the actual benchmark flags as a separate companion; no claim that detailed ages were validated within sections.
 save(principal,'common_age_spatial_suitability_principal.csv.gz')
 out=c[(c.level=='NUTS2')&(c.threshold_minutes==c.principal_threshold_minutes)].merge(a[KEYS+['mean_minutes','p50_minutes','p90_minutes','mean_worst_10pct_minutes']],on=KEYS,validate='one_to_one')
 priorities={'CSP':['TOTAL','AGE_0_4','AGE_65PLUS','AGE_75PLUS'],'SCHOOLS':['TOTAL','AGE_5_9'],'EMERGENCY':['TOTAL','AGE_65PLUS','AGE_75PLUS'],'ISCED2_ALL':['TOTAL','AGE_10_14'],'ISCED2_PUBLIC':['TOTAL','AGE_10_14'],'ISCED3_ALL':['TOTAL','AGE_15_19'],'ISCED3_PUBLIC':['TOTAL','AGE_15_19'],'CIDADAO_ALL':['TOTAL','AGE_15_64','AGE_65PLUS','AGE_75PLUS'],'LOJA_CIDADAO':['TOTAL','AGE_65PLUS','AGE_75PLUS'],'ESPACO_CIDADAO':['TOTAL','AGE_65PLUS','AGE_75PLUS'],'CIDADAO_NORTE_ONLY':['TOTAL','AGE_65PLUS','AGE_75PLUS']}
 select=out[[r.age_group in priorities[r.service] for r in out.itertuples()]].copy()
 save(select,'norte_priority_equipment_age_groups.csv')
 # Explicit one-origin spatial uncertainty; unknown actual age location is never apportioned.
 qa={'status':'PASS_SECTION_OBSERVED_AGE_COUNTS_WITH_SPATIAL_RESERVATIONS','sections':len(d),'population':int(d.TOTAL.sum()),'native_disjoint_age_bands':16,'age_groups':len(AGES),'age_group_total_counts':{k:int(d[k].sum()) for k in AGES},'network_configurations':SERVICES,'speed_scenarios':SCENARIOS,'levels':{'NUTS2':1,'NUTS3':8,'MUNICIPIO':86},'section_route_rows':len(rr),'summary_rows':len(a),'class_rows':len(cl),'cumulative_rows':len(c),'tail_rows':len(ta),'transition_rows':len(tr),'source_and_representation_inputs':inputs,'common_group_benchmark_summary_rows_reproduced':len(u),'common_group_benchmark_threshold_rows_reproduced':len(v),'native_age_total_and_geography_reconciliation':'PASS','scenario_monotonicity':'PASS','demographic_interpolation':False,'route_recalculation':False,'time_origin':'Same inhabited subsection representative per section as validated suitability product. Age counts are observations at section level; modelled accessibility is not an observed age-specific journey.','municipal_use':'CONDITIONAL_LOCAL_USE; assess companion benchmark before comparing or mapping. No detailed-age accuracy claim below section.','spatial_ambiguity':'Population of age group in sections where inhabited subsection results straddle the threshold or subsection route coverage is incomplete. Not a count of misclassified individuals, nor an estimated subsection age distribution.','suitable_scope':'NUTS2 complementary; NUTS3 check territorial differences; municipal conditional; preserve subsection model.','public_delivery_authorized':False}
 write('qa.json',qa)
 (OUT/'README.md').write_text('# MN-SIG-BGRI-SECTION-AGE v1.0.0\n\nOfficial INE Census 2021 section count weights (16 disjoint five-year bands 0–4 through 70–74 plus 75+, six total/broad groups), existing 11 networks and F18 A/B/C scenarios, seven classes and NO_DATA. All 95 territories plus section-level data. No demographic interpolation, no new routing. The section representative estimates accessibility for the section as a whole; does not locate people of specific ages within it. Regional complement; NUTS3 and municipality require local benchmark review. Counts of age-group population in straddling or incompletely routed sections flag spatial uncertainty only, not errors. All original subsection products unchanged.\n')
 print('SECTION_AGE_QA '+json.dumps(qa),flush=True)
 print('PRIORITY_B '+select[select.scenario=='B'][['service','age_group','threshold_minutes','population','population_le','population_gt','pct_le','mean_minutes','p50_minutes','p90_minutes','population_in_spatially_ambiguous_sections']].to_json(orient='records'),flush=True)
 publish(qa)
def publish(qa):
 files=sorted(OUT.iterdir());archives=[]
 for typ,names in [('sections',['section_observed_population_and_representatives.csv.gz','section_route_diagnostics.csv.gz']),('territorial',[p.name for p in files if p.name not in ['section_observed_population_and_representatives.csv.gz','section_route_diagnostics.csv.gz']])]:
  p=P/('MN-SIG-SECTION-AGE-'+typ+'.zip')
  with zipfile.ZipFile(p,'w',zipfile.ZIP_DEFLATED) as z:
   for n in names:z.write(OUT/n,n)
  with zipfile.ZipFile(p) as z:assert z.testzip() is None
  archives.append(p)
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','MN-SIG BGRI 2021 statistical-section age accessibility v1.0.0','--notes','Private internal estimates, observed native INE section age counts; no demographic interpolation.')
 rel=call('GET','/releases/tags/'+TAG);vr=P/'readback';vr.mkdir(exist_ok=True);records=[]
 for p in archives:
  gh('release','upload',TAG,str(p),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',p.name,'--dir',str(vr));assert sha(vr/p.name)==sha(p)
  records.append(dict(name=p.name,bytes=p.stat().st_size,sha256=sha(p),readback='PASS'))
 m={'product_id':'MN-SIG-BGRI-SECTION-AGE','version':'1.0.0','title':'Mobilidade Norte — acessibilidade rodoviária por grupos etários quinquenais, secções estatísticas BGRI 2021','source_set_ids':['F67','F18','F68','F66','F207','F209','F239','F237','F238'],'parent_products':['MN-SIG-BGRI-N1 v2.0.0','MN-SIG-BGRI-N1-EDU23 v1.0.0','MN-SIG-BGRI-N1-CIDADAO v1.0.0','MN-SIG-BGRI-SECTION-SUITABILITY v0.1.0'],'release_tag':TAG,'release_url':rel['html_url'],'release_assets':records,'file_manifest':[dict(path=p.name,bytes=p.stat().st_size,sha256=sha(p)) for p in files],'qa':qa,'authority':'PRIVATE_ANALYTICAL_LAYER','evidence_class':'estimated','population_evidence':'observed_INE_Censos_2021_native_section','site_access':'private','public_delivery_authorized':False,'code_commit':CODE,'completed_at':DATE(),'canonical_source_set_delta':0,'canonical_observation_delta':0}
 mf=write('manifest.json',m);gh('release','upload',TAG,str(mf),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',mf.name,'--dir',str(vr));assert sha(vr/mf.name)==sha(mf)
 for attempt in range(5):
  h=call('GET','/git/ref/heads/'+BRANCH)['object']['sha'];idx,_=contents('statistics/derived/index.json',h);cat,_=contents('statistics/catalogue-current.json',h)
  e={'product_id':m['product_id'],'version':m['version'],'title':m['title'],'manifest_path':ROOT+'/manifest.json','release_tag':TAG,'release_url':m['release_url'],'site_access':'private','public_delivery_authorized':False,'evidence_class':'estimated','population_evidence':m['population_evidence'],'qa_state':qa['status'],'age_bands':16,'statistical_sections':3493,'complementary_not_replacement':True}
  assert not any(x['product_id']==e['product_id'] for x in idx['products']);idx['products'].append(e);cat['mn_sig_section_age']=e
  f={'statistics/derived/index.json':js(idx),'statistics/catalogue-current.json':js(cat)}
  for n in ['manifest.json','qa.json','README.md','age_group_dictionary.csv','norte_summary.csv','norte_principal_threshold.csv','norte_tails_30_60.csv','norte_priority_equipment_age_groups.csv']:f[ROOT+'/'+n]=(OUT/n).read_bytes()
  elems=[]
  for path,bb in f.items():
   oid=call('POST','/git/blobs',{'content':base64.b64encode(bb).decode(),'encoding':'base64'})['sha'];assert oid==hashlib.sha1(b'blob '+str(len(bb)).encode()+b'\0'+bb).hexdigest();elems.append(dict(path=path,mode='100644',type='blob',sha=oid))
  tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+h)['tree']['sha'],'tree':elems})['sha']
  cm=call('POST','/git/commits',{'message':'MN: register observed section-age accessibility indicators across 11 networks and A/B/C','tree':tree,'parents':[h]})['sha']
  try:call('PATCH','/git/refs/heads/'+BRANCH,{'sha':cm,'force':False})
  except urllib.error.HTTPError as ex:
   if ex.code not in (409,422):raise
   continue
  for e1 in elems:assert call('GET','/contents/'+e1['path']+'?ref='+cm)['sha']==e1['sha']
  print('SECTION_AGE_REGISTERED '+cm,flush=True);return
 raise RuntimeError('Catalogue contention; private release retained')
if __name__=='__main__':main()

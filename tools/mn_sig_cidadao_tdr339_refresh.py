#!/usr/bin/env python3
"""Recalculate all 12 subsection routes for adopted TdR339 network plus three current official openings."""
import os,pathlib,zipfile,json,hashlib,base64,urllib.error
import pandas as pd,numpy as np
import mn_sig_cidadao_reconciled as c
import mn_sig_bgri_scenarios as b
from mn_f68_cos2025_refresh import call,gh,sha,js,REPO,BRANCH,RUN,CODE,DATE
PIN='b1093e267626eb99e86f17a528f387b968487ab4'
OLD='statistics/derived/service-accessibility/20261226/cidadao-v1.1.1';OLDREF='statistics/source-sets/F239/20261226/analysis-reference-tdr339-v1.0.0';OLDER='statistics/derived/service-accessibility/20261226/cidadao-tdr339-reference-v1.0.0';EVID='statistics/source-sets/F239/20261226/december-openings-followup.json';CAND='statistics/source-sets/F239/20261226/candidate-sites/ctt_locator_evidence.json'
ROOT='statistics/derived/service-accessibility/20261226/cidadao-tdr339-reference-v1.1.0';SROOT='statistics/source-sets/F239/20261226/analysis-reference-tdr339-v1.1.0';TAG='mn-sig-cidadao-tdr339-v11-'+RUN;PID='MN-SIG-CIDADAO-TDR339-REFERENCE'
P=pathlib.Path(os.environ['RUNNER_TEMP'])/'mn-tdr339-citizen-update';P.mkdir(exist_ok=True);OUT=P/'products';OUT.mkdir(exist_ok=True);c.OUT=OUT;c.P=P;c.FACILITY_LABEL='F239 TDR339 reference: 471 previous admitted + 3 current gov.pt EC openings + 2 presumed operational CTT facilities'
QUAL='TdR 3.3.9 analytical reference: 476 Norte service-point records, 29 Lojas and 447 Espaços; includes 3 December current official facilities and 2 previously accepted operational assumptions (Bragança and Macedo CTT). Not an exhaustive census or a confirmation of CTT service operation. Historical Penedono and Sernancelhe CTT candidates not admitted; planned projects not counted. Car accessibility potential, not operating-hours or actual use. Internal only.'
def save(d,n):return c.save(d,n)
def write(n,j):return c.write(n,j)
def reconcile(_,d):
 m=json.loads(b.raw(OLD+'/manifest.json',PIN));raw=b.raw(m['reconciled_source_reference'],PIN);assert hashlib.sha256(raw).hexdigest()==m['reconciled_source_sha256'];f=b.readcsv(raw,dtype={'facility_key':str,'declared_norte_code':str,'validated_municipality_code':str,'actual_caop_codes':str})
 base,q0=c.screen(f,d);assert len(base)==1030 and int(base.is_norte.sum())==471
 ev=json.loads(b.raw(EVID,PIN));cand=json.loads(b.raw(CAND,PIN))['records'];assert len(cand)==2 and len(ev['records'])==3
 rows=[]
 for r in cand:
  rows.append(dict(facility_key=r['candidate_id'],facility_type='ESPACO',name=r['name'],declared_municipality=r['municipality'],declared_norte_code=r['municipality_code'],nuts3=r['nuts3'],address=r['address'],latitude=r['latitude'],longitude=r['longitude'],declared_open=True,published_status='PRESUMED_OPERATIONAL_TDR339_ONLY',geographic_qa='PHYSICAL_PREMISES_LOCATION; EC_OPERATION_UNCONFIRMED',source_date=r['observed_date']))
 for r in ev['records']:
  assert r['analysis_admit'] and r['status']=='CURRENT_OFFICIAL_DIRECTORY_AND_OPENING_ANNOUNCEMENT'
  rows.append(dict(facility_key=r['facility_key'],facility_type='ESPACO',name=r['name'],declared_municipality=r['municipality'],declared_norte_code=r['municipality_code'],nuts3=r['nuts3'],address=r['address'],latitude=r['latitude'],longitude=r['longitude'],declared_open=True,published_status='OPEN_CURRENT_GOV_PT',geographic_qa='OFFICIAL_GOV_PT_DIRECTIONS_LINK',source_date=r['official_updated']))
 f=pd.concat([f,pd.DataFrame(rows)],ignore_index=True);alt,qa=c.screen(f,d);assert int(alt.is_norte.sum())==476 and len(alt)==1035 and set(alt.id)-set(base.id)=={r['facility_key'] for r in rows}
 q1=alt[alt.is_norte];assert q1.facility_type.value_counts().to_dict()=={'ESPACO':447,'LOJA':29} and q1.validated_municipality_code.nunique()==81
 ref=b.readcsv(b.raw(OLDREF+'/norte_facilities_analysis.csv',PIN),dtype={'facility_key':str,'municipality_code':str});assert len(ref)==473 and set(ref.facility_key)==set(q1.id)-{r['facility_key'] for r in ev['records']}
 extra=pd.DataFrame([dict(facility_key=r['facility_key'],facility_type='ESPACO',name=r['name'],municipality=r['municipality'],municipality_code=r['municipality_code'],nuts3=r['nuts3'],latitude=r['latitude'],longitude=r['longitude'],operational_status='CURRENT_OFFICIAL_DIRECTORY_AND_OPENING_ANNOUNCEMENT',producer_published_status='OPEN_CURRENT_GOV_PT',analysis_included=True,baseline_included=False,geometry_status='CAOP_MATCH_OPEN; OFFICIAL_DIRECTIONS',evidence_reference=EVID) for r in ev['records']]);ref=pd.concat([ref,extra],ignore_index=True);assert len(ref)==476 and ref.facility_key.is_unique and ref[['latitude','longitude']].notna().all().all()
 save(ref,'norte_facilities_analysis.csv');cov=[]
 for code,g in d.groupby('municipality_code'):
  z=ref[ref.municipality_code==code];cov.append(dict(municipality_code=code,municipality=g.municipality_name.iloc[0],nuts3=g.nuts3_2024.iloc[0],reference_fixed_records=len(z),lojas=int(z.facility_type.eq('LOJA').sum()),espacos=int(z.facility_type.eq('ESPACO').sum()),assumption_admitted=int(z.operational_status.eq('PRESUMED_OPERATIONAL_FOR_TDR339_ANALYSIS_ONLY').sum()),missing_coordinates=int(z[['latitude','longitude']].isna().any(axis=1).sum()),inventory_status='ANALYTICAL_REFERENCE_NOT_EXHAUSTIVE' if len(z) else 'NO_VERIFIED_FIXED_LOCATION_NOT_PROOF_OF_ABSENCE'))
 save(pd.DataFrame(cov),'municipal_reference_counts.csv');qa.update(reference_scope=QUAL,source_evidence_pin=PIN,source_evidence_path=EVID,additional_current_official_records=3,operational_assumptions=2,strict_baseline_records=471,norte_reference_records=476,municipalities=81);write('facility_reconciliation_receipt.json',qa);return alt,qa

def publish(qa):
 snap=pd.read_csv(OUT/'facility_snap_QA.csv.gz');ids=[r['facility_key'] for r in json.loads(b.raw(EVID,PIN))['records']]+[r['candidate_id'] for r in json.loads(b.raw(CAND,PIN))['records']];x=snap[snap.id.isin(ids)];assert len(x)==15 and x.snap_status.eq('INCLUDED').all(),x.to_dict('records')
 core=pd.read_csv(OUT/'territorial_summary_primary.csv.gz',dtype={'geography_code':str});cum=pd.read_csv(OUT/'territorial_cumulative.csv.gz',dtype={'geography_code':str});core.insert(0,'population_geometry','subsection');core['nuts_vintage']=2024;cum.insert(0,'population_geometry','subsection');cum['nuts_vintage']=2024;cum=cum[(cum.scope==b.SCOPES[0])&cum.threshold_minutes.isin([15,30,60])];save(core,'cidadao-subsection-summary.csv.gz');save(cum,'cidadao-subsection-15-30-60.csv.gz')
 for service in c.SERVICES[:3]:
  q=cum[(cum.scenario=='A')&(cum.service==service)&(cum.level=='NUTS3')&(cum.age_group=='TOTAL')&(cum.threshold_minutes==30)];assert len(q)==8;save(q,f'cidadao-{service.lower()}-A-30min-nuts3.csv')
 quant=core[(core.scenario=='A')&(core.age_group=='TOTAL')][['population_geometry','scenario','service','scope','level','geography_code','geography_name','age_group','population','population_routed','population_no_data','p10_minutes','p50_minutes','p90_minutes','nuts_vintage']];assert len(quant)==380;save(quant,'cidadao-A-resident-weighted-p10-p50-p90.csv')
 q=cum[(cum.threshold_minutes==30)&(cum.age_group=='TOTAL')];save(q[q.level.isin(['NUTS2','NUTS3'])],'nuts2_nuts3_30min.csv');save(q[q.level=='MUNICIPIO'],'municipal_30min.csv');qa.update(reference_scope=QUAL,reference_count=476,official_openings_added=3,presumed_operational_count=2,additional_snaps='PASS',inventory_completeness_status='NOT_VALIDATED_AS_EXHAUSTIVE');write('qa.json',qa);(OUT/'README.md').write_text('# TdR 3.3.9 analytical reference v1.1.0\n\n'+QUAL+'\n')
 files=sorted(f for f in OUT.rglob('*') if f.is_file());archives=[]
 for name,members in [('cells',[f for f in files if f.parent.name=='cells']),('territorial',[f for f in files if f.parent==OUT])]:
  p=P/f'MN-SIG-CIDADAO-TDR339-{name}.zip'
  with zipfile.ZipFile(p,'w',zipfile.ZIP_DEFLATED) as z:
   for f in members:z.write(f,f.relative_to(OUT))
  with zipfile.ZipFile(p) as z:assert z.testzip() is None
  archives.append(p)
 gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','TdR 3.3.9 accessibility reference v1.1.0 — 476 records','--notes',QUAL);rel=call('GET','/releases/tags/'+TAG);vr=P/'readback';vr.mkdir(exist_ok=True);records=[]
 for p in archives:
  gh('release','upload',TAG,str(p),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',p.name,'--dir',str(vr));assert sha(vr/p.name)==sha(p);records.append(dict(name=p.name,bytes=p.stat().st_size,sha256=sha(p),readback='PASS'))
 invfiles=['norte_facilities_analysis.csv','municipal_reference_counts.csv'];sassets=[dict(path=SROOT+'/'+n,bytes=(OUT/n).stat().st_size,sha256=sha(OUT/n),rows=len(pd.read_csv(OUT/n))) for n in invfiles]
 analysis=dict(status='ADOPTED_PROJECT_ANALYTICAL_REFERENCE',scope='TdR 3.3.9 internal assessment',version='1.1.0',inventory_path=SROOT+'/norte_facilities_analysis.csv',municipal_counts_path=SROOT+'/municipal_reference_counts.csv',inventory_records=476,lojas=29,espacos=447,municipalities=81,missing_coordinates=0,presumed_operational_count=2,official_openings_added=3,inventory_completeness_status='NOT_VALIDATED_AS_EXHAUSTIVE',product_id=PID,manifest_path=ROOT+'/manifest.json',strict_comparator_product='MN-SIG-BGRI-N1-CIDADAO',strict_comparator_version='1.1.1',producer_data_changed=False,external_publication_authorized=False,qualification=QUAL)
 im=dict(source_set_id='F239',version='1.1.0',designation=analysis,assets=sassets,source_reference=dict(prior_reference=OLDREF+'/manifest.json',official_evidence=EVID,evidence_pin=PIN),qa=dict(coordinate_complete=476,unique_facility_keys=476,municipalities=81,road_snap_check='PASS',official_new_records=3,operational_assumptions=2),canonical_observation_delta=0,canonical_source_set_delta=0)
 m=dict(product_id=PID,version='1.1.0',title='Acessibilidade a Lojas e Espaços Cidadão — referência analítica TdR 3.3.9 (476 registos)',source_set_ids=['F239','F18','F67','F66','F68','F207'],previous_version=dict(version='1.0.0',manifest_path=OLDER+'/manifest.json'),parent_product='MN-SIG-BGRI-N1-CIDADAO v1.1.1',analysis_reference=analysis,reference_inventory_manifest=SROOT+'/manifest.json',release_tag=TAG,release_url=rel['html_url'],release_assets=records,file_manifest=[dict(path=str(p.relative_to(OUT)),bytes=p.stat().st_size,sha256=sha(p)) for p in files],qa=qa,authority='PRIVATE_ANALYTICAL_LAYER',evidence_class='estimated_with_explicit_operational_assumption',site_access='private',public_delivery_authorized=False,code_commit=CODE,completed_at=DATE(),canonical_observation_delta=0,canonical_source_set_delta=0)
 mf=write('manifest.json',m);gh('release','upload',TAG,str(mf),'--repo',REPO);gh('release','download',TAG,'--repo',REPO,'--pattern',mf.name,'--dir',str(vr));assert sha(vr/mf.name)==sha(mf)
 def asset(root,n):
  p=OUT/n;return dict(kind='git',label=n,path=root+'/'+n,ref=BRANCH,url='https://github.com/'+REPO+'/blob/'+BRANCH+'/'+root+'/'+n,bytes=p.stat().st_size,sha256=sha(p),rows=len(pd.read_csv(p)),role='qualified_internal_analytical_reference',format='csv',gzip=n.endswith('.gz'),preview=True,qualification=QUAL)
 names=['nuts2_nuts3_30min.csv','municipal_30min.csv','norte_summary_primary.csv','nuts3_summary_primary.csv','cidadao-subsection-summary.csv.gz','cidadao-subsection-15-30-60.csv.gz','cidadao-cidadao_all-A-30min-nuts3.csv','cidadao-loja_cidadao-A-30min-nuts3.csv','cidadao-espaco_cidadao-A-30min-nuts3.csv','cidadao-A-resident-weighted-p10-p50-p90.csv']
 assets=[asset(ROOT,n) for n in names];assets.extend(dict(kind='release',label=z['name'],tag=TAG,url=m['release_url'].replace('/tag/','/download/')+'/'+z['name'],bytes=z['bytes'],sha256=z['sha256'],format=None,gzip=False,preview=False,role='private_verified_analytical_archive',asset_id=None) for z in records)
 for attempt in range(5):
  h=call('GET','/git/ref/heads/'+BRANCH)['object']['sha'];idx=json.loads(b.raw('statistics/derived/index.json',h));cat=json.loads(b.raw('statistics/catalogue-current.json',h));delivery=json.loads(b.raw('statistics/analytical-delivery/index.json',h));internal=json.loads(b.raw('statistics/internal-assessment/index.json',h));src=json.loads(b.raw('statistics/source-sets/F239/manifest.json',h));prior=next(x for x in idx['products'] if x['product_id']==PID);assert prior['version']=='1.0.0';e=prior|dict(version='1.1.0',title=m['title'],manifest_path=ROOT+'/manifest.json',release_tag=TAG,release_url=m['release_url'],qa_state=qa['status'],analysis_reference=analysis,previous_version=m['previous_version']);idx['products']=[e if x['product_id']==PID else x for x in idx['products']];cat['mn_sig_cidadao_tdr339_reference']=e
  for x in idx['products']:
   if 'tdr339_analysis_reference' in x:x['tdr339_analysis_reference']['manifest_path']=ROOT+'/manifest.json'
  for k in ['mn_sig_cidadao','mn_sig_cidadao_ctt_sensitivity']:
   if 'tdr339_analysis_reference' in cat[k]:cat[k]['tdr339_analysis_reference']['manifest_path']=ROOT+'/manifest.json'
  src['analysis_reference_tdr339_20261226']=analysis;src['network_completeness_20261226']['analysis_reference']=analysis;src['december_openings_followup']=dict(evidence_path=EVID,evidence_pin=PIN,admitted_current_official_records=3,other_CTT_current_status='UNCONFIRMED',analysis_reference=analysis)
  sr=delivery['sources']['F239'];sr['analysis_reference_tdr339']=analysis;sr['assets'] += [asset(SROOT,n) for n in invfiles];sr['qualification']=QUAL;delivery['derived'][PID].update(version='1.1.0',title=m['title'],manifest_path=ROOT+'/manifest.json',assets=assets,analysis_reference=analysis,qualification=QUAL,previous_version=m['previous_version'])
  ir=internal['source_records']['F239'];ir['analysis_reference_tdr339']=analysis;ir['consumer_paths_found'] += [SROOT+'/'+n for n in invfiles];internal['derived_records'][PID].update(manifest_path=ROOT+'/manifest.json',asset_links=len(assets),qualification=QUAL,analysis_reference=analysis)
  f={'statistics/source-sets/F239/manifest.json':js(src),'statistics/derived/index.json':js(idx),'statistics/catalogue-current.json':js(cat),'statistics/analytical-delivery/index.json':js(delivery),'statistics/internal-assessment/index.json':js(internal),SROOT+'/manifest.json':js(im)}
  for n in invfiles:f[SROOT+'/'+n]=(OUT/n).read_bytes()
  for n in ['manifest.json','README.md','qa.json']+names:f[ROOT+'/'+n]=(OUT/n).read_bytes()
  elems=[]
  for p,bb in f.items():
   oid=call('POST','/git/blobs',{'content':base64.b64encode(bb).decode(),'encoding':'base64'})['sha'];assert oid==hashlib.sha1(b'blob '+str(len(bb)).encode()+b'\0'+bb).hexdigest();elems.append(dict(path=p,mode='100644',type='blob',sha=oid))
  tree=call('POST','/git/trees',{'base_tree':call('GET','/git/commits/'+h)['tree']['sha'],'tree':elems})['sha'];cm=call('POST','/git/commits',{'message':'MN: register recalculated 476-record TdR339 reference with three official December openings','tree':tree,'parents':[h]})['sha']
  try:call('PATCH','/git/refs/heads/'+BRANCH,{'sha':cm,'force':False})
  except urllib.error.HTTPError as ex:
   if ex.code not in (409,422):raise
   continue
  for e in elems:assert call('GET','/contents/'+e['path']+'?ref='+cm)['sha']==e['sha']
  print('REFERENCE_REGISTERED '+cm,flush=True);return
 raise RuntimeError('Catalogue contention')
c.reconcile=reconcile;c.publish=publish
if __name__=='__main__':c.main()

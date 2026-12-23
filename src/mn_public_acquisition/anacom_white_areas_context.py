"""Observed census context of ANACOM 2023 target subsections. No coverage inference."""
import collections,csv,gzip,hashlib,io,json,os,re,sqlite3,zipfile,math,shutil
from mn_public_acquisition.digital_icnf_historical import preserve,req,API,REPO
from mn_public_acquisition.digital_resistance_recovery import write_asset
from openpyxl import load_workbook
ROOT='https://geo.anacom.pt/server/rest/services/publico/CoberturaQoS_Pub/MapServer/35'
INPUTS={'target':(930217529,'ecb88bb593497c15b2c15742723b616f80018a81fa8d4917d8b003151c2fc256'),'bgri':(589463486,'3eb49fb9e262e9d6ccb4b493811b7e21e2bbb31b0afe1431851ddd459ad7f171'),'crosswalk':(917585085,'6faf778704f1a71a9bc56755e59a92ea3aae682362b8c76b9fb2ba238f2ecfe8'),'unmatched':(930259967,'24d744783c78ee66f857800bb56ee2195dc6947eb94e5ad165d7bb3290ecacf2')}
METRICS={'population':'N_INDIVIDUOS','population_0_14':'N_INDIVIDUOS_0_14','population_15_24':'N_INDIVIDUOS_15_24','population_25_64':'N_INDIVIDUOS_25_64','population_65_plus':'N_INDIVIDUOS_65_OU_MAIS','classic_buildings':'N_EDIFICIOS_CLASSICOS','exclusively_residential_buildings':'N_EDIFICIOS_EXCLUSIV_RESID','dwellings_total':'N_ALOJAMENTOS_TOTAL','family_dwellings':'N_ALOJAMENTOS_FAMILIARES','habitual_classic_family_dwellings':'N_ALOJAMENTOS_FAM_CLASS_RHABITUAL','vacant_secondary_classic_family_dwellings':'N_ALOJAMENTOS_FAM_CLASS_VAGOS_OU_RESID_SECUNDARIA','private_households':'N_AGREGADOS_DOMESTICOS_PRIVADOS'}
def get(k):
 i,h=INPUTS[k];b=req('GET',f'{API}/repos/{REPO}/releases/assets/{i}',os.environ['MN_PRIVATE_SINK_TOKEN'],headers={'Accept':'application/octet-stream'}).content
 assert hashlib.sha256(b).hexdigest()==h,k
 return b
def csvb(rows):
 f=io.StringIO();w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows);return f.getvalue().encode()
def count(v):
 if v is None or v=='':return None
 try:n=float(v)
 except (ValueError,TypeError):return None
 return int(n) if math.isfinite(n) and n>=0 and int(n)==n else None
def run(w):
 a=[]
 def add(n,b,role,p,fmt='CSV'):a.append(write_asset(w,n,b,ROOT,fmt,role,p))
 raw=[json.loads(l) for l in gzip.decompress(get('target')).splitlines()];assert len(raw)==35082 and len({r['bgri2021'] for r in raw})==35082
 target={str(r['bgri2021']):{**r,'dico':str(r['bgri2021'])[:4],'dicofre_2021':str(r['bgri2021'])[:6]} for r in raw if r['nutsii']=='Norte'};assert len(target)==11465
 previous_exclusions=list(csv.DictReader(io.StringIO(get('unmatched').decode())));assert len(previous_exclusions)==2 and all(r['code'] in target for r in previous_exclusions)
 rr=list(load_workbook(io.BytesIO(get('crosswalk')),read_only=True,data_only=True).active.values);assert rr[0][12]=='Código do Concelho'
 cross={}
 for r in rr[1:]:
  if r[0]!=2024 or not re.fullmatch(r'\d{4}',str(r[12])):continue
  k=str(r[12]);v={'municipality':r[13],'nuts2':r[6],'nuts3':r[8],'nuts3_name':r[9]};assert k not in cross or cross[k]==v;cross[k]=v
 assert len(cross)==308; north={k:v for k,v in cross.items() if v['nuts2']=='PT11'};assert len(north)==86
 b=get('bgri');z=zipfile.ZipFile(io.BytesIO(b));member=next(n for n in z.namelist() if n.upper().endswith('.GPKG'));path=w/'ref-bgri.gpkg'
 with z.open(member) as fi,path.open('wb') as fo:shutil.copyfileobj(fi,fo,1024*1024)
 z.close();del b
 conn=sqlite3.connect(path);conn.row_factory=sqlite3.Row
 fields=['BGRI2021','DTMN21','DTMNFR21',*METRICS.values()]
 rows=list(conn.execute('SELECT '+','.join('"'+f+'"' for f in fields)+' FROM BGRI21_CONT'))
 conn.close();path.unlink()
 assert len(rows)==203264 and len({str(r['BGRI2021']) for r in rows})==len(rows)
 data=[];geo_invalid=[];parish_name={}
 for r in target.values():parish_name.setdefault(r['dicofre_2021'],set()).add(r['freguesia'])
 for r in rows:
  d=str(r['DTMN21']);p=str(r['DTMNFR21']);c=str(r['BGRI2021'])
  if d not in north:continue
  if not re.fullmatch(r'[0-9A-Z]{6}',p) or p[:4]!=d:geo_invalid.append({'bgri2021':c,'municipality':d,'parish':p});continue
  v=north[d];t=target.get(c)
  if t:assert t['dico']==d and t['dicofre_2021']==p and re.fullmatch(r'\d{4}[0-9A-Z]{2}\d{5}',c)
  data.append({'bgri2021':c,'parish_code':p,'parish_code_type':'BGRI2021_NUMERIC_PARISH_CODE' if p.isdigit() else 'BGRI2021_ALPHANUMERIC_PARISH_CODE','municipality_code':d,'municipality':v['municipality'],'nuts3':v['nuts3'],'nuts3_name':v['nuts3_name'],'nuts2':'PT11','census_year':2021,'target_year':2023,'target_membership':'MATCHED_TARGET_SUBSECTION' if t else 'NOT_IN_MATCHED_TARGET_SET',**{k:count(r[f]) for k,f in METRICS.items()}})
 assert not geo_invalid,geo_invalid[:5]
 selected=[r for r in data if r['target_membership']=='MATCHED_TARGET_SUBSECTION'];assert {r['bgri2021'] for r in selected}==set(target) and len(selected)==11465
 assert len({r['municipality_code'] for r in data})==86
 assert len({r['parish_code'] for r in selected})==803
 assert sum(r['population'] or 0 for r in data)==3586586
 age=['population_0_14','population_15_24','population_25_64','population_65_plus'];age_inconsistent=sum(all(r[k] is not None for k in ['population',*age]) and r['population']!=sum(r[k] for k in age) for r in data)
 assert age_inconsistent==0,age_inconsistent
 special=[r for r in data if r['parish_code_type']!='BGRI2021_NUMERIC_PARISH_CODE'];print('BGRI_ALPHANUMERIC_CODES '+json.dumps({'rows':len(special),'codes':sorted({r['parish_code'] for r in special}),'populations':sum(r['population'] or 0 for r in special),'age_partition_inconsistent_rows':age_inconsistent}),flush=True)
 # Missing inputs are not substituted by zero; sums only emitted for complete group/metric.
 def total(ls,k):return None if any(r[k] is None for r in ls) else sum(r[k] for r in ls)
 def pct(n,d):return round(n/d*100,6) if n is not None and d not in (0,None) else None
 summaries={}
 for level,k in [('parish','parish_code'),('municipality','municipality_code'),('nuts3','nuts3'),('nuts2','nuts2')]:
  groups=collections.defaultdict(list)
  for r in data:groups[r[k]].append(r)
  out=[]
  for code,ls in sorted(groups.items()):
   t=[r for r in ls if r['target_membership']=='MATCHED_TARGET_SUBSECTION']
   label='; '.join(sorted(parish_name.get(code,set()))) if level=='parish' else ls[0]['municipality'] if level=='municipality' else ls[0]['nuts3_name'] if level=='nuts3' else 'Norte'
   o={'geo_code':code,'geo_name':label,'geo_level':level,'parish_code_type':ls[0]['parish_code_type'] if level=='parish' else '', 'municipality_code':ls[0]['municipality_code'] if level in ('parish','municipality') else '', 'nuts3_2024':ls[0]['nuts3'] if level!='nuts2' else '', 'census_year':2021,'target_year':2023,'bgri2021_subsections_total':len(ls),'matched_target_subsections':len(t),'membership_scope':'All source-labelled Norte 2023 target subsections matched exactly; not actual coverage'}
   for m in METRICS:
    n,d=total(t,m),total(ls,m);o.update({m+'_in_matched_target':n,m+'_total':d,m+'_in_matched_target_pct':pct(n,d),m+'_missing_total':sum(r[m] is None for r in ls),m+'_missing_target':sum(r[m] is None for r in t)})
   out.append(o)
  assert sum(r['matched_target_subsections'] for r in out)==11465
  for m in METRICS:
   for s,ls in [('_in_matched_target',selected),('_total',data)]:
    direct=total(ls,m);vals=[r[m+s] for r in out]
    assert (direct is None and any(x is None for x in vals)) or (direct is not None and all(x is not None for x in vals) and sum(vals)==direct),(level,m,s,direct)
  summaries[level]=out
  add(f'norte-{level}-target-census-context.csv',csvb(out),'derived_observed_census_target_area_aggregation',{'rows':len(out),'target_subsections':11465,'census_year':2021,'target_year':2023,'metrics':list(METRICS),'geo_level':level})
 add('norte-target-subsection-census-context.csv.gz',gzip.compress(csvb(selected),mtime=0),'derived_observed_census_exact_subsection_join',{'rows':len(selected),'census_year':2021,'target_year':2023,'metrics':list(METRICS)},'GZIP')
 add('norte-bgri-target-membership.csv.gz',gzip.compress(csvb(data),mtime=0),'derived_observed_census_target_membership_complete_denominator',{'rows':len(data),'target_rows':11465,'census_year':2021,'target_year':2023},'GZIP')
 info={'state':'ACQUIRED_VALIDATED','input_assets':INPUTS,'metric_source_fields':METRICS,'norte_bgri_rows':len(data),'matched_target_subsections':len(selected),'unmatched_norte_target_features':[],'prior_invalid_numeric_only_exclusions_recovered':previous_exclusions,'age_partition_inconsistent_rows':age_inconsistent,'alphanumeric_bgri_parish_rows':len(special),'alphanumeric_bgri_parish_codes':sorted({r['parish_code'] for r in special}),'alphanumeric_bgri_parish_population':total(special,'population'),'territorial_summary_rows':{k:len(v) for k,v in summaries.items()},'norte_summary':summaries['nuts2'][0],'nuts3_summary':[{k:r[k] for k in ('geo_code','geo_name','matched_target_subsections','population_in_matched_target','population_total','population_in_matched_target_pct','classic_buildings_in_matched_target','classic_buildings_total','classic_buildings_in_matched_target_pct','dwellings_total_in_matched_target','dwellings_total_in_matched_target_pct')} for r in summaries['nuts3']],'limitations':['Observed 2021 residents, classic buildings and dwellings in 2023 target subsections, not 2023/2026 counts, unserved buildings or service activation. Nonmatches to verified target set do not imply coverage. All 11,465 source-labelled Norte target subsections matched exactly, including two official alphanumeric codes previously excluded by an overly restrictive numeric regex; no imputation.','F67 BGRI 2021 parish boundary vintage; not CAOP 2025; municipalities/NUTS 2024 via ENTI.','Age groups are native BGRI classes only; no interpolation. Official alphanumeric BGRI parish codes are valid and retained literally, including parish unions. All complete BGRI municipality denominators used.','Percentages relative to exact same BGRI2021 denominators; undefined when denominator zero or missing. No proportion of uncovered buildings inferred.'],'publication_authorized':False,'canonical_admission_delta':0}
 add('white-areas-census-context-receipt.json',(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode(),'technical_receipt',{},'JSON')
 print('WHITE_CENSUS_CONTEXT '+json.dumps(info,ensure_ascii=False),flush=True);return a,info
if __name__=='__main__':preserve('anacom-white-areas-census-context-20261223',run)

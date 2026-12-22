"""Bounded acquisition and territorial reconciliation, private sink only.
No raw feedback events, no INE recovery, no public data payload, no automatic canonical writes.
"""
import csv, json, hashlib, io, re, collections, unicodedata, subprocess, sys, os, datetime, concurrent.futures
from pathlib import Path
from urllib.parse import urlencode
from openpyxl import load_workbook
BASE='https://geo.anacom.pt/server/rest/services/publico/EstatisticasMercado_Pub/MapServer/'
LAYER={49:('AMP-085','DIGI',None),50:('AMP-086','MEO',None),51:('AMP-087','NOS',None),52:('AMP-088','VODAFONE',None),147:('AMP-089','2P','F275'),148:('AMP-090','3P','F275'),149:('AMP-091','4/5P','F275'),154:('AMP-092','FTTH/B','F276'),155:('AMP-093','HFC','F276'),156:('AMP-094','Residencial','F276'),157:('AMP-095','Não residencial','F276'),167:('AMP-096','Residencial','F278'),168:('AMP-097','Não residencial','F278')}
EURO='https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/isoc_r_blt12_i?lang=en&geo=PT11&time=2024&time=2025&time=2026'
IPIC='https://unu.edu/sites/default/files/2026-05/Relatorio%20IPIC2025.pdf'
LOJAS='https://dados.gov.pt/s/resources/servicos-das-lojas-de-cidadao-mensal/20261002-062110-c5560f27/servicos-lojas-cidadao-202609.xlsx'
EXISTING={
 'crosswalk.xlsx':(917585085,'6faf778704f1a71a9bc56755e59a92ea3aae682362b8c76b9fb2ba238f2ecfe8'),
 'ce-full.xlsx':(917513650,'053c29aac1613deef2a8b799cce2d7cc7a805d5d93cb1f9e898fb82e49511181'),
 'ce-kpi.xlsx':(917513753,'2ba1b1af51b4d27a703e4e5495ec89724d26bd6584a6b56244d8ecb7f54e079a'),
 'enti.xlsx':(917495353,'69755ae95b64cef12d6c66580ac54105aad21d99e503e0ff3458656a314a6999'),
}
# Existing STAT products' exact native exports, never promote GEO views to additional F identities.
STAT_IDS={275:917726341,276:917726419,278:917726645}
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(x):return ''.join(c for c in unicodedata.normalize('NFKD',str(x).casefold()) if c.isalnum() and not unicodedata.combining(c))
def csvb(rows):
 if not rows:return b''
 f=io.StringIO();w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows);return f.getvalue().encode('utf-8')
def js(x):return (json.dumps(x,ensure_ascii=False,indent=2,default=str)+'\n').encode()
def sheet(b,tab=None):
 w=load_workbook(io.BytesIO(b),read_only=True,data_only=True);s=w[tab] if tab else w.active
 return list(s.values)
def crosswalk(b):
 rr=sheet(b);assert rr[0][12]=='Código do Concelho';m={}
 for r in rr[1:]:
  if r[0]!=2024 or not re.fullmatch(r'\d{4}',str(r[12])):continue
  k=str(r[12]);v={'dico':k,'name':r[13],'district':r[11],'nuts2':r[6],'nuts3':r[8],'nuts3_name':r[9]}
  assert k not in m or m[k]==v;m[k]=v
 assert len(m)==308 and len([x for x in m.values() if x['nuts2']=='PT11'])==86
 return m

def run(work,local=None):
 # Local mode validates the exact already downloaded native bytes; runner reproduces in private release.
 if local is None:
  from mn_public_acquisition.digital_resistance_recovery import public_get,write_asset,failure
  from mn_public_acquisition.digital_icnf_historical import req,API,REPO
  def acquire(u):return public_get(u,max_bytes=80_000_000)[0]
  def getold(i):return req('GET',f'{API}/repos/{REPO}/releases/assets/{i}',os.environ['MN_PRIVATE_SINK_TOKEN'],headers={'Accept':'application/octet-stream'}).content
  def asset(name,b,u,role,profile,fmt='CSV'):return write_asset(work,name,b,u,fmt,role,profile)
 else:
  def acquire(u):raise RuntimeError('local existing bytes only')
  def getold(i):raise RuntimeError('local existing bytes only')
  def asset(name,b,u,role,profile,fmt='CSV'):
   (work/name).write_bytes(b);return {'asset_name':name,'sha256':sha(b),'bytes':len(b),'source_url':u,'role':role,'profile':profile,'format':fmt}
 def data(name,u=None):
  if local is not None:return (local/name).read_bytes()
  if name in EXISTING:
   i,h=EXISTING[name];b=getold(i);assert sha(b)==h;return b
  return acquire(u)
 rawx=data('crosswalk.xlsx');assert sha(rawx)==EXISTING['crosswalk.xlsx'][1];m=crosswalk(rawx);n={k:x for k,x in m.items() if x['nuts2']=='PT11'}; byname={canon(x['name']):x for x in n.values()};assert len(byname)==86
 bydistrict={(canon(x['district']),canon(x['name'])):x for x in n.values()};rows=[];results={};assets=[]
 def add(name,b,u,role,profile,fmt='CSV'):
  if b:assets.append(asset(name,b,u,role,profile,fmt))
 def geo(i):
  aid,label,fid=LAYER[i];iscompl=i<100;fields='ESRI_OID,distrito,concelho,setor_prestador,censos_conc,total,taxa_reclamacao,prestador,trim_ano_reclamacao,url_dashboard' if iscompl else 'concelho,dico,id_periodo,valor,url,objectid';u=BASE+str(i)+'/query?'+urlencode({'where':'1=1','outFields':fields,'returnGeometry':'false','orderByFields':'ESRI_OID' if iscompl else 'concelho','resultRecordCount':1000,'f':'json'});b=data(f'geo-{i}.json',u);j=json.loads(b);rr=[x['attributes'] for x in j['features']];assert not j.get('exceededTransferLimit') and len(rr)==(309 if iscompl else 308);assert not any('geometry' in x for x in j['features']); assert len({r.get('ESRI_OID' if iscompl else 'dico') for r in rr})==len(rr)
  out=[]
  for r in rr:
   x=bydistrict.get((canon(r.get('distrito')),canon(r.get('concelho')))) if iscompl else n.get(str(r['dico']).zfill(4))
   if not x:continue
   if iscompl:
    val=r.get('total');period=r.get('trim_ano_reclamacao');den=r.get('censos_conc');rate=r.get('taxa_reclamacao');
    if val is not None:assert period=='1T2025' and isinstance(val,(int,float)) and den>0 and abs(10000*val/den-rate)<0.015
   else:val=r['valor'];period=r['id_periodo'];den=None;rate=None;assert val is None or isinstance(val,(int,float));assert period in ('2025','2026 T3') and canon(x['name'])==canon(r['concelho'])
   out.append({'candidate_id':aid,'layer':i,'segment':label,'dico':x['dico'],'municipality':x['name'],'nuts2':x['nuts2'],'nuts3':x['nuts3'],'nuts3_name':x['nuts3_name'],'period':period,'value':val,'census_population_source':den,'published_rate_per_10000':rate,'missing':val is None})
  assert len(out)==86 and len({r['dico'] for r in out})==86
  p={'candidate_id':aid,'layer':i,'related_Fxx':fid,'source_rows':len(rr),'norte_municipal_rows':len(out),'norte_numeric':sum(r['value'] is not None for r in out),'norte_missing':sum(r['value'] is None for r in out),'periods':sorted({r['period'] for r in out if r['period']}),'source_null':sum(r.get('total' if iscompl else 'valor') is None for r in rr),'scope':'source snapshot; missing not zero; complaint island duplicate excluded from Norte join' if iscompl else 'source snapshot; distinct DICO'}
  return i,u,b,p,out
 with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
  fs={ex.submit(geo,i):i for i in LAYER}
  for f in concurrent.futures.as_completed(fs):
   i=fs[f];aid=LAYER[i][0]
   try:
    i,u,b,p,out=f.result();add(f'geo-{i}.json',b,u,'source_native_municipal_aggregate',p,'JSON');rows+=out;results[aid]={'state':'ACQUIRED_VALIDATED',**p,'native_asset':f'geo-{i}.json'}
   except Exception as e:results[aid]={'state':'HOLD','error':type(e).__name__+':'+str(e)[:160]}
 rows.sort(key=lambda r:(r['layer'],r['dico']));add('anacom-norte-municipal.csv',csvb(rows),BASE,'derived_source_native_norte_join',{'rows':len(rows),'scope':'86 municipality universe; eight NUTS III; preserve nulls'})
 roll=[]
 for i in sorted({r['layer'] for r in rows}):
  ir=[r for r in rows if r['layer']==i]
  for region in ['PT11']+sorted({r['nuts3'] for r in ir}):
   rr=[r for r in ir if region=='PT11' or r['nuts3']==region];valid=[r for r in rr if r['value'] is not None];comp=len(valid)==len(rr);total=sum(r['value'] for r in valid) if valid else None;den=sum(r['census_population_source'] for r in valid) if i<100 and valid else None
   roll.append({'layer':i,'candidate_id':LAYER[i][0],'segment':LAYER[i][1],'geo':region,'period':next((r['period'] for r in valid),None),'municipalities_expected':len(rr),'municipalities_reporting':len(valid),'observed_subtotal':total,'complete_regional_total':total if comp else None,'reporting_population_source':den,'complete_rate_per_10000':10000*total/den if comp and den else None,'complete':comp})
 add('anacom-nuts3-nuts2.csv',csvb(roll),BASE,'derived_territorial_summary',{'rows':len(roll),'complete':sum(x['complete'] for x in roll),'no_imputation':True})
 # Reconcile the nine GEO series to already registered STAT exports. They remain representations, not new sources.
 matches=[]
 for fid in STAT_IDS:
  try:
   b=(local/f'stat-F{fid}.csv').read_bytes() if local else getold(STAT_IDS[fid]);r=list(csv.DictReader(io.StringIO(b.decode('utf-8-sig')),delimiter='\t'));p=[x for x in r if x.get('codigoConcelho') and str(x.get('codigoConcelho')).zfill(4) in n];
   for i,(_,label,related) in LAYER.items():
    if related!=f'F{fid}':continue
    gg=[x for x in rows if x['layer']==i];
    if not gg:continue
    candidates=[x for x in p if canon(x.get('Id_Periodo'))==canon(gg[0]['period'])];dim=[x for x in r[0] if x.startswith('Ds_') and 'Ordem' not in x and x!='Ds_Regional_Concelhos'];groups=collections.defaultdict(dict)
    for x in candidates:
     key=tuple(x.get(d) for d in dim);c=str(x['codigoConcelho']).zfill(4);v=str(x.get('Valor','')).replace(' ','').replace(',','.')
     try:groups[key][c]=float(v)
     except:pass
    scores=[]
    for k,g in groups.items():
     overlap=[x for x in gg if x['dico'] in g and x['value'] is not None];eq=sum(g[x['dico']]==float(x['value']) for x in overlap);scores.append((eq,len(overlap),k))
    scores.sort(reverse=True,key=lambda v:(v[0],v[1]));top=scores[0] if scores else (0,0,())
    matches.append({'candidate_id':LAYER[i][0],'existing_fx':related,'source_asset_id':STAT_IDS[fid],'geo_layer':i,'dimensions':json.dumps(dim,ensure_ascii=False),'best_native_segment':json.dumps(top[2],ensure_ascii=False),'matching_norte_values':top[0],'overlapping_norte_values':top[1],'exact_86':top[0]==86,'decision':'SAME_EDITION_VALUES_VERIFIED' if top[0]==86 else 'RELATED_REPRESENTATION_NOT_EQUIVALENCE'})
  except Exception as e:matches.append({'candidate_id':None,'existing_fx':f'F{fid}','source_asset_id':STAT_IDS[fid],'geo_layer':None,'dimensions':None,'best_native_segment':None,'matching_norte_values':0,'overlapping_norte_values':0,'exact_86':False,'decision':'COMPARISON_UNAVAILABLE '+type(e).__name__})
 add('anacom-stat-reconciliation.csv',csvb(matches),BASE,'technical_reconciliation',{'rows':len(matches),'exact_86':sum(x['exact_86'] for x in matches)})
 # F261: all five factual ranking tables; no original PDF redistribution. Retain all national rows, associate exactly 86 Norte per criterion.
 try:
  b=data('ipic.pdf',IPIC);assert b.startswith(b'%PDF');p=work/'temporary-ipic.pdf';p.write_bytes(b);s=subprocess.check_output(['pdftotext','-layout',str(p),'-'],text=True);p.unlink();starts=list(re.finditer(r'^B\.[1-5] Ranking[^\n]*',s,re.M));assert len(starts)==5
  v=r'(?:\d{1,3}|n/a|na|[-–—])';num=r'(?:[01][,.]\d{3}|n/a|na|[-–—])';d=r'(?:[-+−]?\d{1,3}|n/a|na|[-–—])';reg=re.compile(r'^\s*(.+?)\s+(\d{1,3})\s+('+num+r')\s+('+d+r')\s+('+v+r')\s+('+num+r')\s+('+v+r')\s+('+num+r')\s*$',re.I);ip=[];summ=[]
  for i,t in enumerate(starts):
   part=s[t.end():starts[i+1].start() if i+1<len(starts) else len(s)];rr=[reg.match(x).groups() for x in part.splitlines() if reg.match(x)];assert len(rr)==len({x[0] for x in rr})==308;assert all(int(x[4])-int(x[1])==int(x[3].replace('−','-')) for x in rr if x[4].isdigit() and x[3].lstrip('+-−').isdigit());criterion='global' if i==0 else f'C{i}'
   for name,r25,s25,diff,r23,s23,r21,s21 in rr:
    z=byname.get(canon(name)); ip.append({'criterion':criterion,'municipality_report_name':name,'dico_norte':z['dico'] if z else None,'nuts3_norte':z['nuts3'] if z else None,'rank_2025':r25,'score_2025':s25.replace(',','.'),'rank_2023':r23,'score_2023':s23.replace(',','.'),'rank_2021':r21,'score_2021':s21.replace(',','.'),'rank_variation_2023_2025':diff,'source_annex':f'B.{i+1}'})
   nn=[z for z in ip if z['criterion']==criterion and z['dico_norte']];assert len(nn)==len({z['dico_norte'] for z in nn})==86
   for geo in ['PT11']+sorted({r['nuts3_norte'] for r in nn}):
    vv=[float(r['score_2025']) for r in nn if geo=='PT11' or r['nuts3_norte']==geo];summ.append({'criterion':criterion,'geo':geo,'year':2025,'municipalities':len(vv),'unweighted_mean_score':sum(vv)/len(vv),'min_score':min(vv),'max_score':max(vv)})
  pp={'candidate_id':'AMP-182','source_sha256':sha(b),'national_rows':len(ip),'norte_rows':sum(bool(x['dico_norte']) for x in ip),'norte_new_criterion_rows':344,'criterion_count':5,'nuts2_nuts3_mean_rows':len(summ),'scope':'C2 first header repeats 2023; annex and rank-change arithmetic establish 2025 first pair. 2025 latest date. Unweighted municipality scores; do not aggregate ranks.'};add('ipic-2025-annex-b-factual.csv',csvb(ip),IPIC,'source_factual_pdf_table',pp);add('ipic-2025-nuts3-nuts2.csv',csvb(summ),IPIC,'derived_territorial_summary',{'rows':len(summ)});results['AMP-182']={'state':'ACQUIRED_VALIDATED',**pp}
 except Exception as e:results['AMP-182']={'state':'HOLD','error':type(e).__name__+':'+str(e)[:160]}
 # CE existing exact raw bytes: two PT11 native rows, no NUTS III numeric rows in offered workbooks.
 try:
  b=data('ce-kpi.xlsx');c=data('ce-full.xlsx');assert sha(b)==EXISTING['ce-kpi.xlsx'][1] and sha(c)==EXISTING['ce-full.xlsx'][1];rr=sheet(b,'Data source');h=rr[0];sel=[dict(zip(h,r)) for r in rr[1:] if r[4]=='PT11'];assert len(sel)==2 and {r['Type'] for r in sel}=={'Overall','Rural'};p={'candidate_id':'AMP-183','native_asset_ids':[917513650,917513753],'exact_hash_reuse':True,'nuts2_rows':len(sel),'nuts3_numeric_rows':0,'period':'mid-2025'};add('ce-2025-norte-kpis.csv',csvb(sel),'https://ec.europa.eu/newsroom/dae/redirection/document/129743','derived_existing_source_subset',p);results['AMP-183']={'state':'REUSED_NUTS2_NUTS3_UNAVAILABLE',**p}
 except Exception as e:results['AMP-183']={'state':'HOLD','error':type(e).__name__+':'+str(e)[:160]}
 # ENTI exact preserved workbook, recent values by official code and reference date, not update date.
 try:
  b=data('enti.xlsx');assert sha(b)==EXISTING['enti.xlsx'][1];r=sheet(b);h=r[0];g=[];groups=collections.Counter();digital_ids={'02','03','08','11','12','19','22','23','24','25','30','31','32'}
  for x in r[1:]:
   geo=str(x[4]);ref=x[1];
   if not geo.startswith('PT11') or not hasattr(ref,'year') or ref.year<2024:continue
   level='NUTS2' if geo=='PT11' else 'NUTS3' if geo in {q['nuts3'] for q in n.values()} else 'municipality' if len(geo)==9 and geo[-4:] in n and geo[:5]==n[geo[-4:]]['nuts3'] else None
   assert level is not None;v={k:(a.date().isoformat() if isinstance(a,datetime.datetime) else a) for k,a in zip(h,x)};v.update(geography_level=level,digital_selected=str(x[2]).zfill(2) in digital_ids);g.append(v);groups[level]+=1
  assert len({(x['ID'],x['Geocode'],x['Data de referência']) for x in g})==len(g);p={'candidate_id':'AMP-180','source_asset_id':917495353,'exact_hash_reuse':True,'recent_norte_rows':len(g),'levels':dict(groups),'indicator_ids':len({x['ID'] for x in g}),'digital_selection_rows':sum(x['digital_selected'] for x in g),'digital_indicator_ids':sorted(digital_ids),'period':'2024–2026; source reference date, not update date'};add('enti-norte-2024plus.csv',csvb(g),'https://dados.gov.pt/pt/datasets/enti-indicadores-para-monitorizacao-e-avaliacao-da-implementacao-da-estrategia-nacional-de-territorios-inteligentes-1/','derived_existing_source_subset',p);results['AMP-180']={'state':'REUSED_VALIDATED',**p}
 except Exception as e:results['AMP-180']={'state':'HOLD','error':type(e).__name__+':'+str(e)[:160]}
 # September 2026 monthly service/day dataset -- official source aggregated at store/service/day; no individual event records.
 try:
  b=data('lojas.xlsx',LOJAS);r=sheet(b);assert list(r[0])==['Data','Distrito','Concelho','Loja','Servico','Atendimentos'];rr=[];dup=collections.Counter();geoagg=collections.Counter();names=set();unmatched=collections.Counter();national=0
  for day,dist,conc,loja,serv,val in r[1:]:
   if not day:continue
   assert isinstance(day,datetime.datetime) and (day.year,day.month)==(2026,9) and isinstance(val,(int,float)) and val>=0;national+=1;z=bydistrict.get((canon(dist),canon(conc))) or byname.get(canon(conc))
   if not z:unmatched[(str(dist),str(conc))]+=1;continue
   # exact normalized municipality within Norte, district additionally checked when present.
   assert canon(z['district'])==canon(dist);key=(day.date().isoformat(),z['dico'],loja,serv);dup[key]+=1;rr.append({'date':key[0],'dico':z['dico'],'municipality':z['name'],'nuts3':z['nuts3'],'shop':loja,'service':serv,'attendance':val});names.add(z['dico']);geoagg[(z['nuts3'],serv)]+=val;geoagg[('PT11',serv)]+=val
  assert rr;agg=[{'month':'2026-09','geo':k[0],'service':k[1],'attendance':v,'scope':'reported shops only; not unique residents; no sum across overlapping service categories'} for k,v in sorted(geoagg.items())];p={'candidate_id':'AMP-179','national_rows':national,'norte_rows':len(rr),'norte_municipalities':len(names),'norte_shop_count':len({x['shop'] for x in rr}),'norte_nuts3_count':len({x['nuts3'] for x in rr}),'daily_key_duplicate_rows':sum(v-1 for v in dup.values() if v>1),'period':'2026-09','scope':'Location of shop, not residence; reported service counts, potential service category overlaps.'};assert p['daily_key_duplicate_rows']==0;add('arte-lojas-202609.xlsx',b,LOJAS,'source_native_aggregate_workbook',p,'XLSX');add('arte-lojas-norte-202609.csv',csvb(rr),LOJAS,'derived_source_native_norte_join',p);add('arte-lojas-nuts3-202609.csv',csvb(agg),LOJAS,'derived_territorial_summary',{'rows':len(agg),'scope':p['scope']});results['AMP-179']={'state':'ACQUIRED_VALIDATED',**p}
 except Exception as e:results['AMP-179']={'state':'HOLD','error':type(e).__name__+':'+str(e)[:160]}
 try:
  b=data('euro.json',EURO);j=json.loads(b);dims=j['id'];size=j['size'];codes=[{i:c for c,i in j['dimension'][d]['category']['index'].items()} for d in dims];out=[]
  for k,v in j['value'].items():
   q=int(k);coords=[]
   for s in reversed(size):coords.append(q%s);q//=s
   assert q==0;d={dim:c[idx] for dim,c,idx in zip(dims,codes,reversed(coords))};assert d['geo']=='PT11' and int(d['time'])>=2024;out.append({**d,'value':v,'flag':j.get('status',{}).get(k)})
  p={'candidate_id':'AMP-098','rows':len(out),'years':sorted({z['time'] for z in out}),'geo':'PT11','code':'isoc_r_blt12_i','updated':j.get('updated')};add('eurostat-isoc-r-blt12-i-pt11.json',b,EURO,'source_native_jsonstat',p,'JSON');add('eurostat-isoc-r-blt12-i-pt11.csv',csvb(out),EURO,'derived_source_native_flattened',p);results['AMP-098']={'state':'ACQUIRED_VALIDATED',**p}
 except Exception as e:results['AMP-098']={'state':'HOLD','error':type(e).__name__+':'+str(e)[:160]}
 results['AMP-176']={'state':'HOLD_AGGREGATE_ONLY','reason':'Public catalog files are participation histories; official service statistics are in entity backoffice. No verified current public aggregated municipal/NUTS3 table; do not acquire individual events or free text.'}
 assert len(results)==19;info={'state':'ACQUIRED_VALIDATED' if any(r['state']=='ACQUIRED_VALIDATED' for r in results.values()) else 'HOLD','results':results,'reuse_existing':EXISTING,'source_stat_comparison':matches,'scope':'Municipal / NUTS III or NUTS II >=2024. Source-intake not external publication. No INE series newly acquired.'};add('target19-receipt.json',js(info),BASE,'technical_receipt',{'candidates':19},'JSON');return assets,info
if __name__=='__main__':
 if len(sys.argv)>1 and sys.argv[1]=='local':
  p=Path(sys.argv[2]);q=Path(sys.argv[3]);q.mkdir(exist_ok=True,parents=True);a,i=run(q,p);print(json.dumps(i,ensure_ascii=False,indent=2))
 elif len(sys.argv)>1 and sys.argv[1]=='readback':
  from mn_public_acquisition.digital_preintake_batch import copy_private_manifests
  copy_private_manifests()
 else:
  from mn_public_acquisition.digital_icnf_historical import preserve
  preserve('target19-20261222',run)

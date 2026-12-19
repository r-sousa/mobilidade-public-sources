#!/usr/bin/env python3
"""Read only public Carta Social result lists, public detail and official map markers.
A source response is never treated as proof of availability. All output goes to a private release."""
import csv, json, os, re, time, urllib.request, urllib.parse, urllib.error, http.cookiejar, hashlib, zipfile, subprocess, pathlib, sys
from lxml import html, etree
BASE='https://www.cartasocial.pt/resultados-da-pesquisa'
REPO='r-sousa/EU-transp-weekly'; BRANCH='mobilidade-norte-recovery-20260919'
P=pathlib.Path('carta-output');P.mkdir(exist_ok=True)
RUN=os.environ.get('GITHUB_RUN_ID','local');TAG='mn-carta-social-candidate-'+RUN
# DICOFRE municipality prefixes for all 86 Norte municipalities, from canonical crosswalk; labels from exact pilot.
MUNS=json.loads(pathlib.Path(__file__).with_name('mn_carta_norte_municipalities.json').read_text())
TYPES=[('1103',1,'Creche'),('2103',2,'Centro de Dia'),('2107',2,'Estrutura Residencial para Pessoas Idosas'),('2203',2,'Centro de Atividades e Capacitação para a Inclusão'),('2205',2,'Lar Residencial')]
last=0; attempts=[]; search_status=[]; list_rows=[]; details=[]; marks=[]; last_cp=0
op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def log(m):print(m,flush=True)
def get(url,data=None,kind='GET',key=''):
 global last
 for attempt in range(3):
  time.sleep(max(0,2.5-(time.monotonic()-last)))
  t=time.time()
  try:
   headers={'User-Agent':'Mozilla/5.0 (compatible; MobilidadeNorte research inventory)','Accept':'*/*'}
   if data is not None:headers.update({'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8','Faces-Request':'partial/ajax','X-Requested-With':'XMLHttpRequest','Referer':BASE})
   with op.open(urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data is not None else None,headers=headers),timeout=30) as r:
    b=r.read();attempts.append(dict(kind=kind,key=key,attempt=attempt+1,http=r.status,bytes=len(b),sha256=hashlib.sha256(b).hexdigest(),seconds=round(time.time()-t,3),utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())));return b
  except Exception as e:
   code=getattr(e,'code',None);attempts.append(dict(kind=kind,key=key,attempt=attempt+1,http=code,error=str(e)[:180],seconds=round(time.time()-t,3),utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())))
   if code not in (None,429,500,502,503,504):break
   h=getattr(e,'headers',None);ra=h.get('Retry-After','') if h else '';time.sleep(max(10*2**attempt,int(ra) if ra.isdigit() else 0))
  finally:last=time.monotonic()
 raise RuntimeError('REQUEST_FAILED')
def normal(x):return ' '.join(x.split())
def page(b):return html.fromstring(b.decode('utf-8'))
def save_json(name,v): (P/name).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def list_links(root,code,tp):
 out=[]
 for a in root.xpath('//a[contains(@href,"idEquipment=")]'):
  u=a.get('href');id=urllib.parse.parse_qs(urllib.parse.urlparse(u).query).get('_SocialLetterPortlet_WAR_cartasocialportlet_idEquipment',[''])[0]
  if not id.isdigit():continue
  name=normal(' '.join(a.xpath('.//*[contains(@class,"equipment-title")]/text()')))
  loc=normal(' '.join(a.xpath('.//*[contains(@class,"equipment-location")]/text()')))
  if not name:name=normal(a.text_content())
  out.append(dict(municipality_code=code,category_id=tp,equipment_id=id,name=name,location_label=loc,detail_url=u))
 return out
def one_search(m,t):
 code=m['municipality_code'];tp,vt,label=t;key=code+'-'+tp
 url=BASE+'?l='+code[:2]+'-'+code[2:]+'-00&tp='+tp+'&vt='+str(vt); root=page(get(url,kind='LIST',key=key))
 vals=root.xpath('//input[contains(@name,"letterType_input")]/@value');loc=root.xpath('//input[contains(@name,"comboCity_hinput")]/@value')
 if not vals or label.casefold() not in vals[0].casefold() or not loc or loc[0]!=code[:2]+'-'+code[2:]+'-00':raise RuntimeError('QUERY_IDENTITY_UNVERIFIED')
 txt=normal(root.text_content())
 if 'Não existem resultados para a localização pretendida' in txt:return [],0
 count=re.search(r'Equipamentos:\s*([\d., ]+)\s*·',txt)
 if not count:raise RuntimeError('COUNT_MISSING_OR_SERVER_ERROR')
 n=int(re.sub(r'\D','',count.group(1)));rows=list_links(root,code,tp)
 if n>len(rows):
  form=root.xpath('//form[contains(@id,"sidebarForm")]')[0]
  fields={i.get('name'):i.get('value','') for i in form.xpath('.//input[@name]')};target=form.get('id')+':j_idt50'; encoded=fields.pop('javax.faces.encodedURL')
  # Validate actual PrimeFaces DataList ID and paginator row count before using demonstrated public AJAX route.
  data_list=root.xpath('//*[contains(@id,"j_idt50_s")]')
  if not data_list or str(n) not in data_list[0].text_content():raise RuntimeError('PAGINATOR_UNVERIFIED')
  for start in range(10,n,10):
   d=fields|{'javax.faces.partial.ajax':'true','javax.faces.source':target,'javax.faces.partial.execute':target,'javax.faces.partial.render':target,target:target,target+'_pagination':'true',target+'_first':start,target+'_rows':10,target+'_encodeFeature':'true'}
   xml=etree.fromstring(get(encoded,d,'PAGINATION',key+'-'+str(start)))
   up=xml.xpath('//update[@id=$id]',id=target)
   if not up or not up[0].text:raise RuntimeError('PAGINATION_UNVERIFIED')
   rows+=list_links(html.fromstring(up[0].text),code,tp)
   vs=xml.xpath('//update[contains(@id,"javax.faces.ViewState")]')
   if vs and vs[0].text:fields['javax.faces.ViewState']=vs[0].text
 if len(rows)!=n or len({x['equipment_id'] for x in rows})!=n:raise RuntimeError('COUNT_RECONCILIATION_FAILED')
 return rows,n
def detail(id,u,mun):
 root=page(get(u,kind='DETAIL',key=id)); out={'equipment_id':id,'source_municipality_codes':sorted(mun),'detail_url':u,'fields':{},'responses':[]}
 # Only publicly displayed institutional address, owner and service data; no personal contacts.
 for key in ('Morada','Código Postal','Entidade proprietária','Natureza Jurídica'):
  for e in root.xpath('//*[normalize-space(text())=$key]',key=key):
   nxt=e.getnext()
   if nxt is not None and normal(nxt.text_content()):out['fields'][key]=normal(nxt.text_content());break
 for row in root.xpath('//tr'):
  t=[normal(x.text_content()) for x in row.xpath('./td')]
  if len(t)>=5 and re.search(r'\d{4}-\d{2}-\d{2}',t[-1]):out['responses'].append(dict(response=t[0],capacity=t[1],users=t[2],hours=t[3],source_last_update=t[-1]))
 links=root.xpath('//a[contains(@href,"equipment_maps.xhtml")]/@href')
 if not links:raise RuntimeError('DETAIL_MAP_LINK_MISSING')
 out['map_url']=links[0];return out
def marker(id,u):
 b=get(u,kind='MAP',key=id).decode('utf-8');pattern=r'new google\.maps\.Marker\(\{position:new google\.maps\.LatLng\(([-+0-9.]+),\s*([-+0-9.]+)\)'
 a=re.findall(pattern,b)
 if len(a)!=1:return {'equipment_id':id,'map_url':u,'status':'MARKER_COUNT_REVIEW','marker_count':len(a)}
 lat,lon=map(float,a[0]);return {'equipment_id':id,'map_url':u,'status':'SOURCE_MARKER_ONLY_QA_REQUIRED','latitude':lat,'longitude':lon}
def gh(*args):subprocess.run(['gh',*args],check=True,stdout=subprocess.DEVNULL)
def checkpoint(stage,force=False):
 global last_cp
 if not force and time.time()-last_cp<300:return
 sc={'stage':stage,'municipalities':len(MUNS),'category_queries':len(MUNS)*len(TYPES),'terminal_searches':len(search_status),'successful_searches':sum(x['status']=='OK' for x in search_status),'search_failures':sum(x['status']!='OK' for x in search_status),'membership_rows':len(list_rows),'distinct_equipment_ids':len({r['equipment_id'] for r in list_rows}),'detail_rows':len(details),'marker_rows':len(marks),'requests':len(attempts),'geographic_admission':False,'publication_authorized':False}
 for n,rows in [('search-status.json',search_status),('membership.json',list_rows),('detail.json',details),('markers.json',marks),('attempts.json',attempts),('status.json',sc)]:save_json(n,rows)
 z=pathlib.Path('MN-CARTA-SOCIAL-CHECKPOINT.zip')
 with zipfile.ZipFile(z,'w',zipfile.ZIP_DEFLATED) as a:
  for f in P.glob('*.json'):a.write(f,f.name)
 if os.environ.get('GITHUB_ACTIONS')=='true':
  if last_cp==0:gh('release','create',TAG,'--repo',REPO,'--target',BRANCH,'--prerelease','--title','Carta Social acquisition '+RUN,'--notes','Private cumulative checkpoint. Source-native candidate only. No geographic or routing admission.')
  gh('release','upload',TAG,str(z),'--repo',REPO,'--clobber')
 last_cp=time.time();log(json.dumps(sc))
def main():
 resume=os.environ.get('MN_RESUME_RUN_ID','').strip()
 if resume:
  if not resume.isdigit():raise ValueError('Resume run ID must be numeric')
  z=pathlib.Path('resume.zip')
  subprocess.run(['gh','release','download','mn-carta-social-candidate-'+resume,'--repo',REPO,'--pattern','MN-CARTA-SOCIAL-CHECKPOINT.zip','--output',str(z)],check=True)
  with zipfile.ZipFile(z) as a:
   for name,dest in [('attempts.json',attempts),('search-status.json',search_status),('membership.json',list_rows),('detail.json',details),('markers.json',marks)]:
    dest.extend(json.loads(a.read(name)))
  # Only repeat failed or not-attempted work. Complete list memberships remain frozen.
  search_status[:]=[x for x in search_status if x['status']=='OK']
  details[:]=[x for x in details if x.get('status')!='FAILED']
  marks[:]=[x for x in marks if x.get('status')!='FAILED']
 completed={(x['municipality_code'],x['category_id']) for x in search_status if x['status']=='OK'}
 consecutive=0
 for t in TYPES:
  for m in MUNS:
   if (m['municipality_code'],t[0]) in completed:continue
   try:
    rows,n=one_search(m,t);list_rows.extend(rows);search_status.append({'municipality_code':m['municipality_code'],'category_id':t[0],'status':'OK','reported_count':n,'rows':len(rows)});consecutive=0
   except Exception as e:
    search_status.append({'municipality_code':m['municipality_code'],'category_id':t[0],'status':'FAILED','error':str(e)});consecutive+=1
   checkpoint('ACQUIRING_LISTS')
   if consecutive>=5:checkpoint('BLOCKED_CONNECTIVITY_OR_SCHEMA',True);raise RuntimeError('Consecutive search failures; private checkpoint preserved')
 checkpoint('LISTS_COMPLETE' if all(x['status']=='OK' for x in search_status) else 'LISTS_COMPLETE_WITH_GAPS',True)
 ids={}
 for r in list_rows:
  a=ids.setdefault(r['equipment_id'],[r['detail_url'],set()]);a[1].add(r['municipality_code'])
 detail_ix={x['equipment_id']:x for x in details};marker_ix={x['equipment_id']:x for x in marks}
 for id,(url,mun) in ids.items():
  if id in detail_ix and id in marker_ix:continue
  try:
   d=detail_ix.get(id)
   if d is None:
    d=detail(id,url,mun);details.append(d)
   try:marks.append(marker(id,d['map_url']))
   except Exception as e:marks.append({'equipment_id':id,'status':'FAILED','error':str(e)})
  except Exception as e:details.append({'equipment_id':id,'status':'FAILED','error':str(e)})
  checkpoint('ACQUIRING_DETAILS_AND_MAPS')
 checkpoint('ACQUISITION_TERMINAL_QA_PENDING',True)
if __name__=='__main__':main()

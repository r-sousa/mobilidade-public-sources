#!/usr/bin/env python3
"""Targeted repair of Carta Social detail parsing; no new searches or coordinate replacement."""
import csv,collections,hashlib,json,os,pathlib,re,subprocess,time,zipfile
import mn_carta_social as src
R=src.REPO; BR=src.BRANCH;RUN=os.environ['GITHUB_RUN_ID'];TAG='mn-carta-social-address-recovery-'+RUN
P=pathlib.Path('address-recovery');P.mkdir(exist_ok=True)
def gh(*a):return subprocess.check_output(['gh',*a])
def js(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
z=P/'source.zip'
gh('release','download','mn-carta-social-candidate-50543487957','--repo',R,'--pattern','MN-CARTA-SOCIAL-CHECKPOINT.zip','--output',str(z))
assert sha(z)=='b4d6654363a6e3bb0d581ff6fd4d8f6449a5f0648a61c82096493b58b0f4a890'
with zipfile.ZipFile(z) as f:
    data={n:json.loads(f.read(n+'.json')) for n in ('status','membership','detail','markers')}
members=collections.defaultdict(list)
for r in data['membership']:members[r['equipment_id']].append(r)
original={r['equipment_id']:r for r in data['detail']}
assert len(members)==len(original)==1889
targets=[k for k in members if original[k].get('status')=='FAILED']
assert len(targets)==352
out=[];last_cp=0
def parse(k):
    m=members[k];url=m[0]['detail_url'];root=src.page(src.get(url,kind='DETAIL_TEXT_RETRY',key=k))
    o=dict(equipment_id=k,detail_url=url,fields={},responses=[],source_municipality_codes=sorted({x['municipality_code'] for x in m}))
    for key in ('Morada','Código Postal','Entidade proprietária','Natureza Jurídica'):
        for e in root.xpath('//*[normalize-space(text())=$key]',key=key):
            nxt=e.getnext()
            if nxt is not None and src.normal(nxt.text_content()):
                o['fields'][key]=src.normal(nxt.text_content());break
    for row in root.xpath('//tr'):
        t=[src.normal(x.text_content()) for x in row.xpath('./td')]
        if len(t)>=5 and re.search(r'\d{4}-\d{2}-\d{2}',t[-1]):
            o['responses'].append(dict(response=t[0],capacity=t[1],users=t[2],hours=t[3],source_last_update=t[-1]))
    links=root.xpath('//a[contains(@href,"equipment_maps.xhtml")]/@href')
    o['map_url']=links[0] if links else ''
    o['status']='ADDRESS_RECOVERED_MAP_AVAILABLE' if o['fields'].get('Morada') and links else 'ADDRESS_RECOVERED_WITHOUT_MAP' if o['fields'].get('Morada') else 'DETAIL_WITHOUT_ADDRESS' if o['fields'] or o['responses'] else 'PAGE_UNVERIFIED_OR_EMPTY'
    return o
def checkpoint(stage):
    global last_cp
    new={r['equipment_id']:r for r in out}
    address=[]
    for k,m in members.items():
        old=original[k];retry=new.get(k,{});r=retry if retry.get('fields',{}).get('Morada') else old
        fs=r.get('fields',{});pc=fs.get('Código Postal','')
        code=re.search(r'\b\d{4}[- ]\d{3}\b',pc+' '+fs.get('Morada',''))
        address.append(dict(equipment_id=k,facility_name=m[0]['name'],location_label=m[0]['location_label'],municipality_codes=sorted({x['municipality_code'] for x in m}),address=fs.get('Morada',''),postcode_raw=pc,postcode7=code.group(0).replace(' ','-') if code else '',address_source='CARTA_SOCIAL_TEXT_RETRY' if r is retry else 'CARTA_SOCIAL_ORIGINAL',address_present=bool(fs.get('Morada')),original_detail_state=old.get('status','OK'),retry_state=retry.get('status','NOT_ATTEMPTED'),retry_map_available=bool(retry.get('map_url'))))
    stats=dict(stage=stage,original_source_tag='mn-carta-social-candidate-50543487957',equipment=len(members),targets=len(targets),attempted=len(out),statuses=dict(collections.Counter(r['status'] for r in out)),all_equipment_address_present=sum(r['address_present'] for r in address),all_equipment_postcode7=sum(bool(r['postcode7']) for r in address),requests=len(src.attempts),official_coordinates_replaced=False,geocoding_performed=False,publication_authorized=False)
    js(P/'summary.json',stats);js(P/'address-candidates.json',address);js(P/'detail-retry.json',out);js(P/'attempts.json',src.attempts)
    bundle=P/'MN-CARTA-SOCIAL-ADDRESS-RECOVERY.zip'
    with zipfile.ZipFile(bundle,'w',zipfile.ZIP_DEFLATED) as f:
        for name in ('summary.json','address-candidates.json','detail-retry.json','attempts.json'):f.write(P/name,name)
    if not last_cp:gh('release','create',TAG,'--repo',R,'--target',BR,'--prerelease','--title','Carta Social targeted address recovery','--notes','Private non-replacing address recovery checkpoint; not a new official coordinate layer.')
    gh('release','upload',TAG,str(bundle),str(P/'summary.json'),'--repo',R,'--clobber')
    last_cp=time.time();print(json.dumps(stats),flush=True)
checkpoint('RUNNING')
bad=0
for k in targets:
    try:
        o=parse(k);bad=0
    except Exception as e:
        o=dict(equipment_id=k,status='REQUEST_OR_PARSE_FAILED',error=str(e)[:180]);bad+=1
    out.append(o)
    if time.time()-last_cp>=300:checkpoint('RUNNING')
    if bad>=5:
        checkpoint('BLOCKED_RETRY_CONSECUTIVE_FAILURES');raise RuntimeError('five consecutive request or parse failures')
checkpoint('ADDRESS_RECOVERY_TERMINAL_GEOCODING_PENDING')

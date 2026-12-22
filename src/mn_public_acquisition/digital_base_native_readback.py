"""Read back the narrow BASE asset into the private staging branch for exact contract QA.
Only the already filtered public institutional procurement records; no bulk extraction or new permissions."""
import os,hashlib,base64,json
from mn_public_acquisition.digital_preintake_batch import API,REPO,req,headers
import requests
TAG='mn-preintake-digital-resistance-continuation-base-cebe7ca240888a5d5b47'
NAME='base-2026__conet-contracts.jsonl'
BRANCH='mn-preintake-digital-20261221'
def main():
    token=os.environ.get('MN_PRIVATE_SINK_TOKEN','')
    if not token or req('GET',f'{API}/repos/{REPO}',token).json().get('private') is not True:raise RuntimeError('private_sink_unavailable')
    rel=req('GET',f'{API}/repos/{REPO}/releases/tags/{TAG}',token).json()
    assets=req('GET',f'{API}/repos/{REPO}/releases/{rel["id"]}/assets?per_page=100',token).json()
    def read(name):
        a=next(x for x in assets if x['name']==name)
        return req('GET',f'{API}/repos/{REPO}/releases/assets/{a["id"]}',token,headers={'Accept':'application/octet-stream'}).content,a
    man,ma=read('batch-manifest.json');m=json.loads(man)
    raw,a=read(NAME);rec=next(x for x in m['assets'] if x['asset_name']==NAME)
    if m['state']!='PRIVATE_ASSETS_READBACK_PASS' or m['tag']!=TAG or rec['sha256']!=hashlib.sha256(raw).hexdigest() or rec['bytes']!=len(raw) or len(raw)>1_000_000:raise RuntimeError('release_readback_mismatch')
    rows=[json.loads(line) for line in raw.splitlines() if line.strip()]
    if len(rows)!=m['results'][0]['metadata']['rows']:raise RuntimeError('row_count_mismatch')
    path='statistics/assessments/digital-preintake-20261221/native/'+NAME
    url=f'{API}/repos/{REPO}/contents/{path}'
    g=requests.get(url,params={'ref':BRANCH},headers=headers(token),timeout=90)
    if g.status_code==200:
        if base64.b64decode(g.json()['content'])!=raw:raise RuntimeError('immutable_conflict')
    elif g.status_code==404:
        req('PUT',url,token,json={'message':'Preserve verified filtered BASE CONET records in private staging','branch':BRANCH,'content':base64.b64encode(raw).decode()})
    else:raise RuntimeError('stage_read_failed')
    if base64.b64decode(req('GET',url,token,params={'ref':BRANCH}).json()['content'])!=raw:raise RuntimeError('stage_readback_mismatch')
    print('BASE_PRIVATE_NATIVE_READBACK_PASS rows='+str(len(rows)),flush=True)
if __name__=='__main__':main()

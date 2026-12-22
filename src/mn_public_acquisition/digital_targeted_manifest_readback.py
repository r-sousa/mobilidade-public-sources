"""Copy only named verified private batch manifests, not a paginated release listing."""
import os,hashlib,base64,json
from mn_public_acquisition.digital_preintake_batch import API,REPO,req,headers
import requests
TAGS=["mn-preintake-digital-resistance-continuation-mlab-subdivision1-8dd8a1aaaab880ad3382","mn-preintake-digital-resistance-continuation-ted-c98e57310c8429f5880d","mn-preintake-digital-resistance-continuation-mlab-country-3eaa534175ab7ab34a35","mn-preintake-digital-resistance-continuation-base-cebe7ca240888a5d5b47","mn-preintake-digital-resistance-continuation-mlab-city-de58296a37f0d9505088"]
BRANCH='mn-preintake-digital-20261221'
def main():
    token=os.environ.get('MN_PRIVATE_SINK_TOKEN','')
    if not token or req('GET',f'{API}/repos/{REPO}',token).json().get('private') is not True:raise RuntimeError('private_sink_unavailable')
    for tag in TAGS:
        rel=req('GET',f'{API}/repos/{REPO}/releases/tags/{tag}',token).json()
        assets=req('GET',f'{API}/repos/{REPO}/releases/{rel["id"]}/assets?per_page=100',token).json()
        a=next(x for x in assets if x['name']=='batch-manifest.json')
        raw=req('GET',f'{API}/repos/{REPO}/releases/assets/{a["id"]}',token,headers={'Accept':'application/octet-stream'}).content
        m=json.loads(raw)
        if m['state']!='PRIVATE_ASSETS_READBACK_PASS' or m['tag']!=tag or not all(q.get('readback_sha256_verified') for q in m['assets']):raise RuntimeError('manifest_identity_mismatch')
        if a.get('digest') and a['digest']!='sha256:'+hashlib.sha256(raw).hexdigest():raise RuntimeError('manifest_digest_mismatch')
        path='statistics/assessments/digital-preintake-20261221/receipts/'+tag+'.json'
        url=f'{API}/repos/{REPO}/contents/{path}'
        g=requests.get(url,params={'ref':BRANCH},headers=headers(token),timeout=90)
        if g.status_code==200:
            if base64.b64decode(g.json()['content'])!=raw:raise RuntimeError('immutable_conflict')
        elif g.status_code==404:
            req('PUT',url,token,json={'message':'Preserve named verified private batch manifest','branch':BRANCH,'content':base64.b64encode(raw).decode()})
        else:raise RuntimeError('stage_read_failed')
        if base64.b64decode(req('GET',url,token,params={'ref':BRANCH}).json()['content'])!=raw:raise RuntimeError('stage_readback_mismatch')
        print('TARGETED_MANIFEST_READBACK_PASS '+tag,flush=True)
if __name__=='__main__':main()

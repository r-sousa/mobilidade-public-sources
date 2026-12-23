"""Exact F85 release readback; no producer reacquisition."""
import base64, hashlib, json, os, requests, re, sys
from mn_public_acquisition.digital_icnf_historical import req, API, REPO
TAG="mn-preintake-digital-resistance-f85-communication-residual-20261223-c43b71beac9ca22a81e5"
if len(sys.argv)>1:
    assert re.fullmatch(r"mn-preintake-digital-resistance-f85-(?:publication-(?:documentation|tables|csv)|qualification)-20261223-[0-9a-f]{20}",sys.argv[1])
    TAG=sys.argv[1]
BRANCH="mn-preintake-digital-20261221"
token=os.environ["MN_PRIVATE_SINK_TOKEN"]
assert req("GET",f"{API}/repos/{REPO}",token).json().get("private") is True
rel=req("GET",f"{API}/repos/{REPO}/releases/tags/{TAG}",token).json()
assets=req("GET",f"{API}/repos/{REPO}/releases/{rel['id']}/assets?per_page=100",token).json()
manifest=next(a for a in assets if a["name"]=="batch-manifest.json")
def read(a):return req("GET",f"{API}/repos/{REPO}/releases/assets/{a['id']}",token,headers={"Accept":"application/octet-stream"}).content
raw=read(manifest); obj=json.loads(raw)
assert obj["tag"]==TAG and obj["release_id"]==rel["id"]
assert obj["canonical_mutation"] is False and obj["public_redistribution"] is False
for a in obj["assets"]:
    aa=next(x for x in assets if x["id"]==a["asset_id"])
    b=read(aa);assert len(b)==a["bytes"] and hashlib.sha256(b).hexdigest()==a["sha256"]
    print("ASSET_READBACK_PASS",a["asset_name"],a["asset_id"],len(b),a["sha256"])
path="statistics/assessments/digital-preintake-20261221/receipts/"+TAG+".json"
url=f"{API}/repos/{REPO}/contents/{path}"
h={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
g=requests.get(url,params={"ref":BRANCH},headers=h,timeout=60)
if g.status_code==404:
    req("PUT",url,token,json={"message":"Preserve exact F85 residual private manifest","branch":BRANCH,"content":base64.b64encode(raw).decode()})
elif g.status_code==200:assert base64.b64decode(g.json()["content"])==raw
else:raise RuntimeError("manifest_read_failed")
back=req("GET",url,token,params={"ref":BRANCH}).json()
assert base64.b64decode(back["content"])==raw
print("F85_EXACT_MANIFEST_READBACK_PASS",path,back["sha"])

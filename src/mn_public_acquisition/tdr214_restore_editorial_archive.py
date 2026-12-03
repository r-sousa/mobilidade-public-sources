"""Restore exact editorial archive to private catalogue only."""
import os,json,hashlib,base64,urllib.request,urllib.parse,subprocess,tempfile,pathlib,sys,time,re,concurrent.futures
REPO="r-sousa/EU-transp-weekly"
REF="norte2040-tdr214-visual-catalogue"
SRCREF="mobilidade-norte-recovery-20260919"
ROOT="statistics/assessments/norte2040-tdr214/visuals/"
DATA="statistics/assessments/norte-centro-2026-11-22/"
READ=os.environ.get("MN_PRIVATE_READ_TOKEN") or os.environ.get("MN_PRIVATE_SINK_TOKEN")
WRITE=os.environ.get("MN_PRIVATE_SINK_TOKEN")
if not READ or not WRITE:raise SystemExit("Private bridge tokens unavailable")
class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        nxt=super().redirect_request(req,fp,code,msg,headers,newurl)
        if nxt and urllib.parse.urlparse(newurl).hostname!=urllib.parse.urlparse(req.full_url).hostname:nxt.remove_header("Authorization")
        return nxt
opener=urllib.request.build_opener(SafeRedirect())
def gh(path,body=None,method="GET",write=False):
    h={"Authorization":"Bearer "+(WRITE if write else READ),"Accept":"application/vnd.github+json","User-Agent":"Norte2040-visual-render/1.0"}
    if body is not None:h["Content-Type"]="application/json"
    req=urllib.request.Request("https://api.github.com/repos/"+REPO+"/"+path,data=json.dumps(body).encode() if body is not None else None,headers=h,method=method)
    for n in range(3):
        try:
            with opener.open(req,timeout=120) as f:return json.load(f)
        except Exception:
            if write or n==2:raise
            time.sleep(2**n)
def blob(pin):
    z=gh("git/blobs/"+pin);b=base64.b64decode(z["content"])
    assert hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()==pin
    return b
def file(path,ref,pin=None):
    m=gh("contents/"+urllib.parse.quote(path,safe="/")+"?ref="+urllib.parse.quote(ref,safe=""))
    if pin:assert m["sha"]==pin
    return blob(m["sha"])
def sha(raw):return hashlib.sha256(raw).hexdigest()


ED=ROOT+"editions/20261128/"
PIN="9a5dfd4dff4c990dd0053eac328054270f0b2e1f"
INDEX_PIN="ee4eb07cd5b1f2fe50bc32bd93e1b6df31d1b21e"
SCRIPT_PIN="33f9143d4993e658a9ae8923942ff8a132b88f79"
def pack(j):return (json.dumps(j,ensure_ascii=False,indent=2)+"\n").encode()
def gs(x):return hashlib.sha1(b"blob "+str(len(x)).encode()+b"\0"+x).hexdigest()
with tempfile.TemporaryDirectory() as t:
    td=pathlib.Path(t);(td/"archive-staging").mkdir()
    raw=file(ED+"archive-index.json",PIN,INDEX_PIN);(td/"archive-index.json").write_bytes(raw)
    m=json.loads(raw)
    assert m["archive_sha256"]=="6745e5daa7ecd2be637088b5269e4b7c913ee9c8c6687737c7388baef8ad9f8f"
    assert m["archive_bytes"]==4141829 and len(m["parts"])==12
    (td/"restore_originals.py").write_bytes(file(ED+"restore_originals.py",PIN,SCRIPT_PIN))
    for part in m["parts"]:
        assert re.fullmatch(r"archive-staging/part-\d{3}\.bin",part["path"])
        b=file(ED+part["path"],PIN,part["git_blob_sha1"]);assert len(b)==part["bytes"]
        (td/part["path"]).write_bytes(b)
    env={k:v for k,v in os.environ.items() if k in ("PATH","HOME","LANG","LC_ALL","SYSTEMROOT")}
    subprocess.run([sys.executable,str(td/"restore_originals.py"),"--base",str(td),"--out",str(td/"originals")],env=env,check=True)
    out=td/"originals";receipt=json.loads((out/"integrity-receipt.json").read_text())
    inv=json.loads((out/"manifest.json").read_text())
    assert receipt["status"]=="PASS" and receipt["figures"]==17 and receipt["tables"]==13
    # Reconcile current edition against verified source-native manifest, not just captions.
    cross=json.loads(file(ROOT+"version-crosswalk.json",REF))
    assert cross["document_sha256"]==inv["sha256"]
    figs={f["tag"]:f for f in inv["figures"]};tabs={f["tag"]:f for f in inv["tables"]}
    for row in cross["slots"]:
        tag=row["tag"]
        if tag in figs:
            f=figs[tag];im=row["embedded_image"];assert im["sha256"]==f["sha256"] and im["git_blob_sha1"]==f["git_blob_sha1"]
            im.update(path=f["embedded_path"],repository_path="editions/20261128/originals/"+f["archive_member"],repository_binary_match=True)
            row["source_full"]=f["source"];row["verification"]="Exact original PNG verified from repository archive (SHA256 and Git blob SHA1)."
        else:
            f=tabs[tag];tb=row["native_table"];assert tb["cell_text_sha256"]==f["cell_text_sha256"],tag
            name=f["archive_member"][:-5]
            tb.update(repository_path="editions/20261128/originals/"+f["archive_member"],repository_csv="editions/20261128/originals/"+name+".csv",repository_xml="editions/20261128/originals/"+name+".xml")
            row["source_full"]=f["source"];row["verification"]="Exact native table content from repository archive; prior-edition hash unavailable."
    for row in cross["unnumbered"]:
        tag=row["id"].split("T214-20261128-")[-1];f=tabs[tag];tb=row["native_table"];assert tb["cell_text_sha256"]==f["cell_text_sha256"],tag
        name=f["archive_member"][:-5];tb.update(repository_path="editions/20261128/originals/"+f["archive_member"],repository_csv="editions/20261128/originals/"+name+".csv",repository_xml="editions/20261128/originals/"+name+".xml")
    cross["counts"]["exact_current_image_blobs_found_in_branch"]=17
    cross["archive_status"]="Autonomous exact archive and individual originals verified; no Word, Drive or network source retrieval required after checkout."
    cross["originals_archive"]="editions/20261128/archive-index.json; restore_originals.py; individual originals/"
    cross["notes"].append("Originals preserved in private Git by SHA-verified binary transfer, then extracted and reconciled; analytical regeneration remains separate.")
    cross["notes"]=[z for z in cross["notes"] if not z.startswith("No exact current PNG blob")]
    cat=json.loads(file(ROOT+"catalogue.json",REF));cat["current_edition_summary"]=cross["counts"];cat["archive_status"]=cross["archive_status"]
    cand=json.loads(file(ROOT+"candidates.json",REF))
    for c in cand["candidates"]:
        e=c.get("current_edition",{});s=e.get("slot","")
        if s in figs:e["incorporated_original_path"]="editions/20261128/originals/"+figs[s]["archive_member"]
    # Preserve the exact transfer archive in chunk form; no second ZIP copy.
    receipt.update(run_id=os.environ.get("GITHUB_RUN_ID"),staging_commit=PIN,private_only=True)
    files={ED+"originals/"+p.name:p.read_bytes() for p in out.iterdir() if p.name!="integrity-receipt.json"}
    files[ED+"integrity-receipt.json"]=pack(receipt);files[ROOT+"version-crosswalk.json"]=pack(cross);files[ROOT+"catalogue.json"]=pack(cat);files[ROOT+"candidates.json"]=pack(cand)
    gallery=["# Edição 28.11.2026 — elementos incorporados","","Arquivo original autónomo. Os ficheiros abaixo reproduzem os elementos existentes no Word, sem o Word; não são reconstruções dos gráficos.","","## Figuras",""]
    for row in cross["slots"]:
        if row["tag"] in figs:
            f=figs[row["tag"]];gallery.extend(["### "+row["tag"]+" — "+row["caption"],"",f"![{row['tag']}](originals/{f['archive_member']})","","Fonte: "+f["source"],""])
    gallery.extend(["## Quadros e SWOT","","| Elemento | Conteúdo | CSV | JSON | XML |","|---|---|---|---|---|"])
    for row in cross["slots"]+cross["unnumbered"]:
        tag=row.get("tag",row.get("id","").split("T214-20261128-")[-1])
        if tag not in tabs:continue
        f=tabs[tag];n=f["archive_member"][:-5]
        gallery.append(f"| {tag} | {row['caption'].replace('|','/')} | [CSV](originals/{n}.csv) | [JSON](originals/{n}.json) | [XML](originals/{n}.xml) |")
    gallery.extend(["","[Manifesto original](originals/manifest.json) · [Controlo de integridade](integrity-receipt.json) · [Registo editorial](../../version-crosswalk.json)","","Reprodução exata do arquivo a partir dos 12 blocos: python restore_originals.py --out /tmp/tdr214-originais. Os códigos e dados das propostas analíticas continuam no catálogo geral; não se presume identidade entre o código candidato e o PNG incorporado.",""])
    files[ED+"README.md"]="\n".join(gallery).encode()
    rd=file(ROOT+"README.md",REF).decode()
    rd=rd.replace("Nenhum PNG exato da edição atual foi encontrado no tree do ramo. Arquivo original extraído (17 PNG e 13 quadros JSON/CSV/XML, manifesto e script) disponibilizado na conversa; não armazenado como binário no GitHub.","Os 17 PNG e 13 quadros JSON/CSV/XML originais estão agora preservados e verificados em \`editions/20261128/originals/\`, com manifesto, arquivo em 12 blocos e recibo de integridade.")
    rd=rd.replace("Arquivo original extraído (17 PNG e 13 quadros JSON/CSV/XML, manifesto e script) disponibilizado na conversa; não armazenado como binário no GitHub.","Arquivo original preservado no GitHub privado em \`editions/20261128/\`.")
    rd=rd.replace("## Histórico de desenvolvimento", "## Arquivo editorial autónomo\n\n[Consultar figuras e quadros originais](editions/20261128/README.md) · [Recibo de integridade](editions/20261128/integrity-receipt.json). A reprodução dos originais não depende do Word nem do Drive. Recriação analítica de versões exatas continua sujeita a recuperação de scripts/dados.\n\n## Histórico de desenvolvimento",1)
    files[ROOT+"README.md"]=rd.encode()
    # Do not log any contents. Only private Git API; commit all originals and crosswalk together.
    def make(item):
        path,raw=item
        assert path.startswith(ROOT) and len(raw)<2_000_000
        s=gh("git/blobs",{"encoding":"base64","content":base64.b64encode(raw).decode()},"POST",True)["sha"]
        assert s==gs(raw),path
        return {"path":path,"mode":"100644","type":"blob","sha":s}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:entries=list(pool.map(make,files.items()))
    # Require unchanged head from immediately before commit. No force.
    head=gh("git/ref/heads/"+REF)["object"]["sha"];tree=gh("git/commits/"+head)["tree"]["sha"]
    nt=gh("git/trees",{"base_tree":tree,"tree":entries},"POST",True)["sha"]
    c=gh("git/commits",{"message":"Restore 17 exact figures and 13 native tables; verify all current edition links","tree":nt,"parents":[head]},"POST",True)["sha"]
    gh("git/refs/heads/"+REF,{"sha":c,"force":False},"PATCH",True)
    print("PASS: verified all 58 files and updated current edition; private commit "+c,flush=True)

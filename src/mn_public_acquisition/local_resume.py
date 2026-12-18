"""Run identical BI-CSP adapter with local checkpoint storage.
No remote write tokens or proxy details required. The orchestration layer
can publish validated checkpoint bundles to the existing private sink.
"""
import argparse, fcntl, gzip, json, os, shutil, sys, tempfile
from pathlib import Path
import bicsp_fresh as b

class LocalSink:
    def __init__(self,root,campaign):
        self.root=ROOT
        self.campaign=campaign
        self.root.mkdir(parents=True,exist_ok=True)
    def load(self):
        p=self.root/"CURRENT"
        if not p.exists(): raise RuntimeError("verified private checkpoint required")
        d=self.root/p.read_text().strip()
        s=json.loads(gzip.decompress((d/"state.json.gz").read_bytes()))
        if s["campaign_id"]!=self.campaign or not s["policy"]["fresh_acquisition"]:
            raise RuntimeError("campaign mismatch")
        return s
    def commit(self,state):
        files,qa=b.outputs(state)
        name="checkpoint-"+str(len(state["attempts"]))+"-"+b.sha(files["state.json.gz"])[:16]
        dest=self.root/name
        if not dest.exists():
            temp=Path(tempfile.mkdtemp(prefix=".checkpoint-",dir=self.root))
            for n,raw in files.items():(temp/n).write_bytes(raw)
            temp.rename(dest)
        new=self.root/"CURRENT.tmp";new.write_text(name+"\n");new.replace(self.root/"CURRENT")
        return qa

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--request",required=True);p.add_argument("--local-root",required=True)
    p.add_argument("--resume-interrupted",action="store_true",help="Manual takeover only after confirming previous worker has stopped; permits one additional bounded local window")
    a=p.parse_args();ROOT=Path(a.local_root).resolve()
    ROOT.mkdir(parents=True,exist_ok=True)
    with (ROOT/"worker.lock").open("a") as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        cfg=b.parse_cfg(a.request)
        cfg.update(transport="urllib",single_connectivity_pilot=False,checkpoint_every=1)
        if a.resume_interrupted:
            state=LocalSink(cfg["root"],cfg["campaign_id"]).load()
            if state["status"]!="COMPLETE_WITH_GAPS":
                cfg["max_windows"]=max(cfg["max_windows"],state["windows_started"]+1)
        b.GitHubSink=LocalSink
        sys.exit(b.run(cfg))

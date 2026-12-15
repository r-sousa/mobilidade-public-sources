"""Read a bounded rendering request, render SVG offline, and write to private staging."""
from base64 import b64decode, b64encode
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import platform
import re
import sys
import urllib.request
from urllib.error import HTTPError, URLError

BRANCH = "compute-render-validation-20261215"
ROOT = ".compute-validation"
STAGING = Path(os.environ.get("RUNNER_TEMP", ".")) / "isolated-render"

class MissingCredential(Exception):
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def api(token, endpoint="", body=None, method=None):
    if not token:
        raise MissingCredential
    repository = os.environ.get("GITHUB_REPOSITORY_OWNER", "") + "/EU-transp-weekly"
    if not re.fullmatch(r"[a-zA-Z0-9-]+/EU-transp-weekly", repository):
        raise ValueError("Invalid owner")
    opener = urllib.request.build_opener(NoRedirect())
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repository}{endpoint}",
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"},
        method=method,
    )
    with opener.open(req, timeout=30) as response:
        return json.load(response)

def get_connection(variable):
    token = os.environ.get(variable, "")
    if os.environ.get("GITHUB_REF_NAME") != BRANCH or not api(token)["private"]:
        raise ValueError("Bad ref or destination")
    return token

def read_request():
    token = get_connection("BRIDGE_READ")
    request_path = f"{ROOT}/request.json"
    head = api(token, "/git/ref/heads/" + BRANCH)["object"]["sha"]
    meta = api(token, f"/contents/{request_path}?ref={head}")
    raw = b64decode(meta["content"])
    if len(raw) > 16000:
        raise ValueError("Request too large")
    request = json.loads(raw)
    if request["object"] not in ("canary", "figure") or api(token, "/git/ref/heads/" + BRANCH)["object"]["sha"] != head:
        raise ValueError("Bad request or changed ref")
    STAGING.mkdir(mode=0o700, exist_ok=True)
    (STAGING / "request.json").write_bytes(raw)
    (STAGING / "parent").write_text(head, encoding="utf-8")

def fallback_request():
    STAGING.mkdir(mode=0o700, exist_ok=True)
    (STAGING / "parent").write_text("", encoding="utf-8")
    request = {
        "object": "sink-canary", "status": "Synthetic delivery test",
        "title": "Synthetic paired markers", "subtitle": "Two synthetic rows",
        "first_label": "Upper threshold", "second_label": "Higher threshold",
        "rows": [{"label": "Synthetic A", "long": "14", "very_long": "3"},
                 {"label": "Synthetic B", "long": "11", "very_long": "4"}],
        "footer": ["Synthetic fixture for an independent delivery check."],
    }
    (STAGING / "request.json").write_text(json.dumps(request), encoding="utf-8")

def svg_chart(request):
    rows = request["rows"]
    if len(rows) not in (2, 8) or len({row["label"] for row in rows}) != len(rows):
        raise ValueError("Invalid row set")
    values = [(row["label"], Decimal(row["long"]), Decimal(row["very_long"])) for row in rows]
    if any(not long.is_finite() or not very_long.is_finite() or
           not 0 <= very_long <= long <= 100 for _, long, very_long in values):
        raise ValueError("Invalid thresholds")
    text_lines = request["footer"]
    height = 220 + 45 * len(values) + 22 * len(text_lines)
    axis_left, axis_width, row_first = 380, 660, 150
    max_axis = 20 if max(v[1] for v in values) <= 20 else 100
    def pos(val):
        return axis_left + float(val) * axis_width / max_axis
    def txt(x, y, value, size=17, color="#263D4B", weight="normal", anchor="start"):
        return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
                f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(value))}</text>')
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1160" height="{height}" viewBox="0 0 1160 {height}" role="img" aria-labelledby="title description">',
        f'<title id="title">{escape(request["title"])}</title>',
        f'<desc id="description">{escape(request["subtitle"])}. {escape(" ".join(text_lines))}</desc>',
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
        '<g font-family="DejaVu Sans, sans-serif">',
        txt(30, 30, request["status"], 14, "#267479", "bold"),
        txt(30, 66, request["title"], 29, "#193C4C", "bold"),
        txt(30, 96, request["subtitle"], 17),
        '<circle cx="390" cy="122" r="6" fill="#287884"/>',
        txt(404, 128, request["first_label"], 15),
        '<rect x="578" y="116" width="12" height="12" fill="#A34224"/>',
        txt(600, 128, request["second_label"], 15),
    ]
    baseline = row_first + 45 * len(values)
    for tick in range(0, max_axis + 1, max_axis // 4):
        x = pos(tick)
        parts.append(f'<path d="M{x:.2f} {row_first}V{baseline}" stroke="#E2E9EC"/>')
        parts.append(txt(x, baseline + 23, f"{tick}%", 14, anchor="middle"))
    for number, (label, long, very_long) in enumerate(values):
        y = row_first + 25 + number * 45
        a, b = pos(long), pos(very_long)
        parts.extend([
            txt(30, y + 6, label),
            f'<path d="M{b:.2f} {y}H{a:.2f}" fill="none" stroke="#BCCED1" stroke-width="2.5"/>',
            f'<circle cx="{a:.2f}" cy="{y}" r="6" fill="#287884"/>',
            f'<rect x="{b-5:.2f}" y="{y-5}" width="10" height="10" fill="#A34224"/>',
            txt(a+11, y+5, f"{long:.2f}".replace(".", ","), 13, "#155761", "bold"),
            txt(b-10, y+5, f"{very_long:.2f}".replace(".", ","), 13, "#8B3218", "bold", "end"),
        ])
    for index, line in enumerate(text_lines):
        parts.append(txt(30, baseline + 50 + 21 * index, line, 14))
    parts.extend(("</g>", "</svg>"))
    return "\n".join(parts).encode("utf-8")

def render():
    raw = (STAGING / "request.json").read_bytes()
    request = json.loads(raw)
    svg = svg_chart(request)
    (STAGING / "figure.svg").write_bytes(svg)
    receipt = {"success": True, "purpose": request["object"], "rows": len(request["rows"]),
               "request_sha256": sha256(raw).hexdigest(),
               "svg_sha256": sha256(svg).hexdigest(), "input_commit": (STAGING / "parent").read_text(),
               "workflow_commit": os.environ.get("GITHUB_SHA"), "run_id": os.environ.get("GITHUB_RUN_ID"),
               "python": platform.python_version()}
    (STAGING / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")

def audit_public_indicator():
    url = "https://www.ine.pt/ine/json_indicador/pindica.jsp?lang=PT&op=2&varcd=0012883"
    request = urllib.request.Request(url, headers={"User-Agent": "Statistical reproducibility check/1.0"})
    with urllib.request.urlopen(request, timeout=40) as response:
        raw = response.read(64 * 1024 * 1024 + 1)
    if len(raw) > 64 * 1024 * 1024:
        raise ValueError("Source response exceeds limit")
    rows = json.loads(raw)[0]["Dados"]["2021"]
    duration_codes = {"Até 15 minutos": 0, "16 - 30 minutos": 1,
                      "31 - 60 minutos": 2, "61 - 90 minutos": 3, "Mais de 90 minutos": 4}
    groups = defaultdict(lambda: defaultdict(lambda: [0] * len(duration_codes)))
    for row in rows:
        duration = duration_codes.get(row["dim_5_t"])
        code = str(row["geocod"])
        if duration is not None and row["dim_4_t"] == "Total" and re.fullmatch(r"\d{4}", code):
            value = row.get("valor")
            if value not in (None, "", "x", "X", "..", "..."):
                groups[code][row["dim_3_t"]][duration] += int(value)
    if len(groups) < 280:
        raise ValueError("Municipal groups missing from source")
    payload = {"response_sha256": sha256(raw).hexdigest(), "run_id": os.environ.get("GITHUB_RUN_ID"),
               "workflow_commit": os.environ.get("GITHUB_SHA"), "municipalities": groups}
    STAGING.mkdir(mode=0o700, exist_ok=True)
    (STAGING / "audit.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

def write_result():
    receipt = json.loads((STAGING / "receipt.json").read_bytes())
    folder = receipt["purpose"]
    if folder not in ("canary", "sink-canary", "figure"):
        raise ValueError("Invalid destination")
    parent = None if folder == "sink-canary" else (STAGING / "parent").read_text()
    write_files(folder, ("figure.svg", "receipt.json"), parent)

def write_audit():
    write_files("independent-source-check", ("audit.json",), None)

def write_files(folder, names, expected_parent):
    token = get_connection("BRIDGE_SINK")
    destination = api(token, "/git/ref/heads/" + BRANCH)["object"]["sha"]
    if expected_parent is not None and destination != expected_parent:
        raise ValueError("Changed destination ref")
    head = destination
    current = api(token, "/git/commits/" + head)
    entries = []
    for name in names:
        blob = api(token, "/git/blobs", {"content": b64encode((STAGING / name).read_bytes()).decode(),
                                         "encoding": "base64"})
        entries.append({"path": f"{ROOT}/{folder}/{name}", "mode": "100644", "type": "blob", "sha": blob["sha"]})
    tree = api(token, "/git/trees", {"base_tree": current["tree"]["sha"], "tree": entries})
    commit = api(token, "/git/commits", {"message": "Store isolated computation proof",
                                         "tree": tree["sha"], "parents": [head]})
    ref = api(token, "/git/refs/heads/" + BRANCH, {"sha": commit["sha"], "force": False}, "PATCH")
    if ref["object"]["sha"] != commit["sha"]:
        raise ValueError("Unexpected destination commit")

def main():
    step = sys.argv[1]
    try:
        {"read": read_request, "render": render, "write": write_result, "fallback": fallback_request,
         "audit": audit_public_indicator, "write-audit": write_audit}[step]()
    except MissingCredential:
        print("Validation step failed: credential unavailable.")
        return 1
    except HTTPError as exc:
        print(f"Validation step failed: HTTP {exc.code}.")
        return 1
    except URLError:
        print("Validation step failed: endpoint not reachable.")
        return 1
    except Exception:
        print("Validation step failed: local integrity assertion.")
        return 1
    print("Validation step passed.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

"""Download the live site's data files into a local folder, for tools/sync_preview.py.

Since the repo merge (Dec 2026) there is no site repo to clone: the built site exists only on GitHub Pages.
File names are worked out from each set's meta.json (campaigns, countries); numbered files (pd, ph, gn, hs) are read until
the first 404. Usage: python tools/pull_live.py <out folder> [site url]"""
import json, sys, time, pathlib, concurrent.futures as cf
import requests

if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
    sys.exit(__doc__)
out = pathlib.Path(sys.argv[1])
base = (sys.argv[2] if len(sys.argv) > 2 else "https://arttumts.github.io/campaign-leaderboard/").rstrip("/") + "/"
S = requests.Session()

def get(rel):
    for wait in (1, 2, 4, 8, 16, 0):        # GitHub Pages / the proxy sometimes answers 503 to bursts
        try:
            r = S.get(base + rel, timeout=30)
            if r.status_code not in (429, 502, 503) or not wait:
                break
        except requests.ConnectionError:
            if not wait:
                raise
        time.sleep(wait)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    p = out / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(r.content)
    return r.content

def numbered(prefix):
    i = 0
    while get(f"{prefix}/{i}.json") is not None:
        i += 1
    return i

def one_set(root, main):
    meta = json.loads(get(f"{root}meta.json"))
    names = [f"{root}{n}.json" for n in ("top", "top-more", "top-pos", "cxc", "cxg", "ids", "players", "nocc")]
    if main:
        names += [f"{root}status.json", f"{root}top-mm10.json"] + [f"{root}c/{c['code']}m10.json" for c in meta.get("countries", [])]
    for i in range(len(meta["campaigns"])):
        names += [f"{root}camp/{i}.json", f"{root}camp/{i}m.json", f"{root}camp/{i}d.json"]
    for c in meta.get("countries", []):
        names += [f"{root}c/{c['code']}.json", f"{root}c/{c['code']}p.json"]
    if meta.get("tt"):
        names += [f"{root}tt/{i}.json" for i in range(-(-10000 // meta["tt"]))] + [f"{root}tt/f{i}.json" for i in range(64)]
    with cf.ThreadPoolExecutor(4) as ex:
        list(ex.map(get, names))
    n = {d: numbered(f"{root}{d}") for d in (("pd", "ph", "gn", "hs") if main else ("ph",))}
    print(f"{root or '(main) '}: {len(names)} files, numbered {n}")

one_set("data/", True)
for s in ("discovery", "training", "learn"):
    one_set(f"data/x/{s}/", False)
import shutil   # the pictures are in this repo as they are
shutil.copytree(pathlib.Path(__file__).resolve().parent.parent / "img", out / "img", dirs_exist_ok=True)

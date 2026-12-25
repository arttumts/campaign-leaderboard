"""Copy the current site data from a fresh clone of the site repo into the Claude preview folder and print what changed.
Usage: python tools/sync_preview.py <site clone> <preview dir>. Map pictures (data/tm, data/th) are left out on purpose.
The preview artifact holds at most 512 files, so the many small files are bundled (the page reads them from the bundles
when it runs as the preview): data/c/<code>p.json -> data/c-p.json, data/c/<code>m10.json -> data/c-m10.json, data/x/<set>/c/* -> data/x/<set>/b-c.json,
data/x/<set>/ph/* -> data/x/<set>/b-ph.json, data/gn/* -> data/b-gn.json, data/hs/* -> data/b-hs.json, data/tt/* (and each set's) -> b-tt.json."""
import sys, shutil, hashlib, json, pathlib, re
src, dst = map(pathlib.Path, sys.argv[1:3])
parts = ["data/meta.json", "data/status.json", "data/top.json", "data/top-more.json", "data/top-pos.json", "data/top-mm10.json", "data/cxc.json", "data/cxg.json", "data/ids.json", "data/players.json", "data/nocc.json",
         "data/camp", "data/c", "data/pd", "data/ph", "data/gn", "data/hs", "data/tt", "data/x", "img"]
BUNDLED = [(re.compile(r"^data/x/([a-z]+)/c/([a-z]+p?)\.json$"), "data/x/{}/b-c.json"),
           (re.compile(r"^data/x/([a-z]+)/ph/(\d+)\.json$"), "data/x/{}/b-ph.json"),
           (re.compile(r"^data/()c/([a-z]+p)\.json$"), "data/c-p.json"),
           (re.compile(r"^data/()c/([a-z]+m10)\.json$"), "data/c-m10.json"),
           (re.compile(r"^data/((?:x/[a-z]+/)?)tt/(f?\d+)\.json$"), "data/{}b-tt.json"),
           (re.compile(r"^data/()gn/(\d+)\.json$"), "data/b-gn.json"),
           (re.compile(r"^data/()hs/(\d+)\.json$"), "data/b-hs.json")]
h = lambda b: hashlib.sha256(b).hexdigest()
changed, bundles = [], {}
def put(rel, data):
    out = dst / rel
    if not out.exists() or h(out.read_bytes()) != h(data):
        out.parent.mkdir(parents=True, exist_ok=True); out.write_bytes(data); changed.append(rel)
for part in parts:
    for f in ([src / part] if (src / part).is_file() else sorted((src / part).rglob("*"))):
        if not f.is_file() or f.name == "LICENSE":
            continue
        rel = str(f.relative_to(src))
        for rx, name in BUNDLED:
            m = rx.match(rel)
            if m:
                bundles.setdefault(name.format(m.group(1)), {})[m.group(2)] = json.loads(f.read_bytes()); break
        else:
            put(rel, f.read_bytes())
for name, d in bundles.items():
    put(name, json.dumps(d, separators=(",", ":"), sort_keys=True).encode())
print("\n".join(changed))

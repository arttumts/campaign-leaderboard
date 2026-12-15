"""Copy the current site data from a fresh clone of the site repo into the Claude preview folder and print what changed.
Usage: python tools/sync_preview.py <site clone> <preview dir>. Map pictures (data/tm, data/th) are left out on purpose."""
import sys, shutil, hashlib, pathlib
src, dst = map(pathlib.Path, sys.argv[1:3])
parts = ["data/meta.json", "data/top.json", "data/top-grp.json", "data/top-pos.json", "data/cxc.json", "data/cxg.json", "data/camp", "data/c", "data/pd", "data/ph", "data/x", "flags", "img"]
h = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
changed = []
for part in parts:
    for f in ([src / part] if (src / part).is_file() else sorted((src / part).rglob("*"))):
        if not f.is_file() or f.name == "LICENSE":
            continue
        rel = f.relative_to(src); out = dst / rel
        if not out.exists() or h(out) != h(f):
            out.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(f, out); changed.append(str(rel))
print("\n".join(changed))

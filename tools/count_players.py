"""How many players the saved state holds beyond the site's (those with a top 1000 time), and how big their data would be.
Reads state/ only, no requests. Prints counts, never names or ids. Run by the "Count players" workflow."""
import collections, gzip, json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import numpy as np
import fetch

L = fetch.load_json
S = fetch.STATE
campaigns, extra = L(S / "campaigns.json", []), L(S / "extra_sets.json", {})
acc, names = L(S / "accounts.json.gz", None), L(S / "names.json.gz", {})
ids, zones = acc["ids"], acc["zones"]
print(f"accounts in state {len(ids):,}, names known {len(names):,}")
gz = lambda o: len(gzip.compress(json.dumps(o, separators=(",", ":"), ensure_ascii=False).encode()))

for label, cs in [("seasonal", campaigns)] + list(extra.items()):
    n_top, best = np.zeros(len(ids), int), np.full(len(ids), 99999)
    rows, C = collections.defaultdict(list), 0
    maps = [m for c in cs for m in c["maps"]]
    for mi, m in enumerate(maps):
        for i, p, t in fetch.merged_entries(L(fetch.MAPS_DIR / f"{m['uid']}.json.gz", {})):
            best[i] = min(best[i], p)
            if p <= 1000: n_top[i] += 1
            else: rows[i].append((mi, p, t)); C += 1
    have = best < 99999
    new = np.flatnonzero(have & (n_top == 0))
    print(f"\n{label}: {len(maps)} maps; on the site now {int((n_top > 0).sum()):,}; only ranks 1001-10000: {len(new):,}; total {int(have.sum()):,}")
    if not len(new): continue
    k = np.array([len(rows[i]) for i in new])
    print("  maps per new player: median", int(np.median(k)), "mean", round(float(k.mean()), 1), "max", int(k.max()),
          "|", ", ".join(f">={x}: {int((k >= x).sum()):,}" for x in (2, 3, 5, 10, 25, 50, 100)))
    print("  best rank:", ", ".join(f"<={x}: {int((best[new] <= x).sum()):,}" for x in (1500, 2000, 3000, 5000, 7500, 10000)))
    unk = [i for i in new if ids[i] not in names]
    print(f"  names missing: {len(unk):,} = {-(-len(unk) // 50):,} name requests")
    order = sorted(new, key=lambda i: (best[i], -len(rows[i])))
    fake = lambda i: names.get(ids[i]) or ids[i][:12]
    search = [[fake(i), (str(zones[i] or ""))[:2], ids[i].replace("-", "")[:10]] for i in order]
    print(f"  search list gzipped: {gz(search) / 1e6:.2f} MB for all")
    for x in (3, 10, 25):
        print(f"    with >= {x} maps: {gz([s for s, i in zip(search, order) if len(rows[i]) >= x]) / 1e6:.2f} MB")
    det = [[[mi, p, t] for mi, p, t in rows[i]] for i in order[:: max(1, len(order) // 20000)]]
    per = gz(det) / len(det)
    raw = len(json.dumps(det, separators=(",", ":"))) / len(det)
    print(f"  times: {sum(k):,} entries; about {raw * len(new) / 1e6:.0f} MB raw, {per * len(new) / 1e6:.0f} MB gzipped in all ({per:.0f} bytes a player)")
data = pathlib.Path("data")
if data.exists():
    print(f"\ndata/ now: {sum(f.stat().st_size for f in data.rglob('*') if f.is_file()) / 1e6:.0f} MB")

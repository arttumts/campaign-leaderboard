"""One-off: how good are Nadeo's "position by time" answers, inside and beyond rank 10,000? (~60 requests, nothing saved)
Usage: python tools/probe_far.py"""
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch import Nadeo, LIVE, record_times, map_points

api = Nadeo()
camps = []
for off in range(0, 40, 10):
    page = api.get(f"{LIVE}/api/campaign/official", params={"offset": off, "length": 10}).get("campaignList") or []
    camps += page
    if len(page) < 10:
        break
pick = sorted({0, len(camps) // 4, len(camps) // 2, 3 * len(camps) // 4, len(camps) - 1})
maps = [(camps[i]["name"], camps[i]["playlist"][0]["mapUid"]) for i in pick]


def rows(uid, offset, length=100):
    d = api.get(f"{LIVE}/api/token/leaderboard/group/Personal_Best/map/{uid}/top",
                params={"onlyWorld": "true", "length": length, "offset": offset})
    return d["tops"][0]["top"]


def positions(times):
    """{uid: time} -> {uid: world position}, one request."""
    qs = "&".join(f"scores[{u}]={t}" for u, t in times.items())
    data = api.get(f"{LIVE}/api/token/leaderboard/group/map?{qs}",
                   body={"maps": [{"mapUid": u, "groupUid": "Personal_Best"} for u in times]})
    out = {}
    for it in data if isinstance(data, list) else []:
        z = next((z for z in it.get("zones") or [] if z.get("zoneName") == "World"), None)
        if z:
            out[it["mapUid"]] = z["ranking"]["position"]
    return out


print("== known ranks: real first rank with that time -> answer")
t10k = {}
for off in (0, 900, 4900, 9900):
    real = {}
    for name, uid in maps:
        r = rows(uid, off)
        e = r[-1] if off else r[49]
        first = next(x for x in r if x["score"] == e["score"])
        real[uid] = (first["position"], e["position"], e["score"])
        if off == 9900:
            t10k[uid] = e["score"]
    ans = positions({u: v[2] for u, v in real.items()})
    for name, uid in maps:
        print(f"{name:12} {real[uid][2]:>7} ms  real {real[uid][0]}-{real[uid][1]}  answer {ans.get(uid)}")

print("== beyond 10,000: 20 grid times, then 12 check times against the interpolated curve")
grid = {u: [] for _, u in maps}
steps = [0] + [0.004 * (1000 ** (i / 18)) for i in range(19)]
for s in steps:
    q = {u: round(t10k[u] * (1 + s)) for _, u in maps}
    for u, p in positions(q).items():
        grid[u].append((q[u], p))
for name, uid in maps:
    print(name, grid[uid])


def interp(uid, t):
    g = grid[uid]
    for (t0, p0), (t1, p1) in zip(g, g[1:]):
        if t0 <= t <= t1:
            f = (t - t0) / max(1, t1 - t0)
            return math.exp(math.log(p0) * (1 - f) + math.log(p1) * f)
    return g[-1][1]


print("== real players: the 5,000th-5,100th of the next map, their times on this map")
for k, (name, uid) in enumerate(maps):
    aids = [r["accountId"] for r in rows(maps[(k + 1) % len(maps)][1], 5000)]
    mid = api.get(f"{LIVE}/api/token/map/{uid}")["mapId"]
    rec = record_times(api, mid, aids) or {}
    far = sorted(t for t, _ in rec.values() if t > t10k[uid])
    print(f"{name}: {len(rec)} of {len(aids)} have a time, {len(far)} beyond 10,000")
    for t in far[:: max(1, len(far) // 4)][:4]:
        real = positions({uid: t}).get(uid)
        if real:
            est = interp(uid, t)
            print(f"   {t} ms: answer {real}, curve {est:.0f} ({(est / real - 1) * 100:+.1f} %), "
                  f"points {map_points(real):.0f} / {map_points(max(1, round(est))):.0f}")
print("requests", api.requests)

"""One-off: ways to learn a rank beyond 10,000 with the server account (~40 requests, nothing saved)."""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch import Nadeo, LIVE, record_times

api = Nadeo()
page = api.get(f"{LIVE}/api/campaign/official", params={"offset": 0, "length": 10})["campaignList"]
G = f"{LIVE}/api/token/leaderboard/group"


def show(what, f, n=700):
    try:
        print(f"## {what}\n   {json.dumps(f())[:n]}", flush=True)
    except Exception as e:
        print(f"## {what}\n   failed: {str(e)[:200]}", flush=True)


for c in (page[0], page[5]):
    uid, group = c["playlist"][0]["mapUid"], c["seasonUid"]
    print("=====", c["name"], uid, group)
    top = lambda off, n=100, g="Personal_Best": api.get(f"{G}/{g}/map/{uid}/top", params={"onlyWorld": "true", "length": n, "offset": off})["tops"][0]["top"]
    e = top(4900)[-1]
    last = top(9900)[-1]
    print("rank 5000:", e["score"], e["position"], "rank 10000:", last["score"], last["position"])
    for label, t in (("rank 5000 time", e["score"]), ("10 % slower than rank 10,000", round(last["score"] * 1.1)), ("60 s", 60000)):
        for g in ("Personal_Best", group):
            show(f"surround {g[:8]} {label} {t}", lambda: api.get(f"{G}/{g}/map/{uid}/surround/1/1", params={"score": t, "onlyWorld": "true"}))
        show(f"position by time {label}, season group", lambda: api.get(f"{G}/map?scores[{uid}]={t}", body={"maps": [{"mapUid": uid, "groupUid": group}]}))
    show("medal records", lambda: api.get(f"{G}/Personal_Best/map/{uid}/medals"))
    show("top at offset 10000", lambda: top(10000, 5))
    show("top at offset 20000", lambda: top(20000, 5))
    mid = api.get(f"{LIVE}/api/token/map/{uid}")["mapId"]
    other = page[1]["playlist"][3]["mapUid"]
    aids = [r["accountId"] for r in api.get(f"{G}/Personal_Best/map/{other}/top", params={"onlyWorld": "true", "length": 100, "offset": 7000})["tops"][0]["top"]]
    rec = record_times(api, mid, aids) or {}
    far = [a for a, (t, _) in rec.items() if t > last["score"]]
    print("players beyond 10,000:", len(far), "of", len(aids))
    for a in far[:2]:
        show(f"season ranking of a player ({rec[a][0]} ms on map 1)", lambda: api.get(f"{G}/{group}", params={"accountId": a}), 500)
print("requests", api.requests)

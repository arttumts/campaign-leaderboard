"""One-off: print the top records of one map with their dates. Usage: python tools/probe_map.py <mapUid> [n]"""
import sys, os
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch import Nadeo, LIVE, CORE, record_times

uid, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 10
api = Nadeo()
top = api.get(f"{LIVE}/api/token/leaderboard/group/Personal_Best/map/{uid}/top", params={"onlyWorld": "true", "length": n})
rows = top["tops"][0]["top"]
info = api.get(f"{CORE}/maps/", audience="NadeoServices", params={"mapUidList": uid})
map_id = info[0]["mapId"]
print("map", info[0].get("name"), map_id)
times = record_times(api, map_id, [r["accountId"] for r in rows]) or {}
for r in rows:
    t = times.get(r["accountId"])
    d = datetime.fromtimestamp(t[1], timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if t else "?"
    print(r["position"], r["score"], r["accountId"], d, r.get("timestamp"))

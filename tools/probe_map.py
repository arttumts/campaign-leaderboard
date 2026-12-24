"""One-off: print records of one or more maps with their dates.
Usage: python tools/probe_map.py <mapUid>[,<mapUid>...] [n | from-to] [YYYY-MM-DD]
With a date only the records driven on or after it are printed, without account ids."""
import sys, os
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch import Nadeo, LIVE, CORE, record_times

uids = sys.argv[1].split(",")
span = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else "10"
first, last = map(int, span.split("-")) if "-" in span else (1, int(span))
since = datetime.fromisoformat(sys.argv[3]).replace(tzinfo=timezone.utc).timestamp() if len(sys.argv) > 3 and sys.argv[3] else 0
api = Nadeo()
for uid in uids:
    rows = []
    for off in range(first - 1, last, 100):
        top = api.get(f"{LIVE}/api/token/leaderboard/group/Personal_Best/map/{uid}/top",
                      params={"onlyWorld": "true", "length": min(100, last - off), "offset": off})
        page = (top.get("tops") or [{}])[0].get("top") or []
        rows += page
        if len(page) < min(100, last - off):
            break
    info = api.get(f"{CORE}/maps/", audience="NadeoServices", params={"mapUidList": uid})
    map_id, times = info[0]["mapId"], {}
    for n in range(0, len(rows), 150):
        times.update(record_times(api, map_id, [r["accountId"] for r in rows[n:n + 150]]) or {})
    print("map", uid, info[0].get("name"), map_id, len(rows), "records,", len(times), "dated", flush=True)
    for r in rows:
        t = times.get(r["accountId"])
        d = datetime.fromtimestamp(t[1], timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if t else "?"
        if since:
            if t and t[1] >= since:
                print(" ", r["position"], r["score"], d)
        else:
            print(r["position"], r["score"], r["accountId"], d, r.get("timestamp"))

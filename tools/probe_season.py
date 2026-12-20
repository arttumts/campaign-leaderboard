"""One-off: compare a past campaign's season leaderboard (group = the campaign's seasonUid) with the live
Personal_Best one, to check that the season leaderboard is frozen at the season end and how deep it goes.
Usage: python tools/probe_season.py [campaign name, default: the oldest campaign]"""
import sys, os
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch import Nadeo, LIVE

want = sys.argv[1] if len(sys.argv) > 1 else ""
api = Nadeo()
data = api.get(f"{LIVE}/api/token/campaign/official", params={"offset": 0, "length": 50})
camps = sorted(data.get("campaignList", []), key=lambda c: c.get("startTimestamp") or 0)
print("campaigns:", len(camps), "itemCount", data.get("itemCount"))
c = next((c for c in camps if want and want.lower() in c.get("name", "").lower()), camps[0])
ts = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M") if t else "-"
print("campaign", c.get("name"), "start", ts(c.get("startTimestamp")), "end", ts(c.get("endTimestamp")),
      "closed", ts(c.get("rankingSentTimestamp")))
print("keys", sorted(k for k in c if "id" in k.lower() or "uid" in k.lower() or "Timestamp" in k))
print("seasonUid", c.get("seasonUid"), "leaderboardGroupUid", c.get("leaderboardGroupUid"))
group = c.get("seasonUid") or c.get("leaderboardGroupUid")
uid = sorted(c["playlist"], key=lambda m: m["position"])[0]["mapUid"]
print("map 1", uid)
for g in ("Personal_Best", group):
    top = api.get(f"{LIVE}/api/token/leaderboard/group/{g}/map/{uid}/top",
                  params={"onlyWorld": "true", "length": 5, "offset": 0})["tops"][0]["top"]
    print(f"--- {g}: top 5")
    for r in top:
        print(" ", r["position"], r["score"], r["accountId"][:8], ts(r.get("timestamp")))
    for off in (990, 9990, 10000):
        t = api.get(f"{LIVE}/api/token/leaderboard/group/{g}/map/{uid}/top",
                    params={"onlyWorld": "true", "length": 10, "offset": off})["tops"][0]["top"]
        print(f"  offset {off}: {len(t)} rows" + (f", last #{t[-1]['position']} {t[-1]['score']} {ts(t[-1].get('timestamp'))}" if t else ""))
    times = [r.get("timestamp") or 0 for r in api.get(f"{LIVE}/api/token/leaderboard/group/{g}/map/{uid}/top",
             params={"onlyWorld": "true", "length": 100, "offset": 0})["tops"][0]["top"]]
    print(f"  top 100 newest record: {ts(max(times))}")

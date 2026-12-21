"""One-off: try Nadeo's player trophy endpoint (echelon, trophy points) on a few players.
Usage: python tools/probe_trophy.py [mapUid]  (players are taken from that map's top 100; default: a current campaign map)"""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch import Nadeo, LIVE

api = Nadeo()
uid = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else None
if not uid:
    try:
        camp = api.get(f"{LIVE}/api/campaign/official", params={"offset": 0, "length": 1})["campaignList"][0]
    except Exception:
        camp = api.get(f"{LIVE}/api/token/campaign/official", params={"offset": 0, "length": 1})["campaignList"][0]
    uid = camp["playlist"][0]["mapUid"]
    print("map", camp["name"], uid)
top = api.get(f"{LIVE}/api/token/leaderboard/group/Personal_Best/map/{uid}/top", params={"onlyWorld": "true", "length": 100})
aids = [r["accountId"] for r in top["tops"][0]["top"]]
print("players", len(aids))
for n in (1, 20, 100):
    try:
        res = api.get(f"{LIVE}/api/token/leaderboard/trophy/player", body={"listPlayer": [{"accountId": a} for a in aids[:n]]})
    except Exception as e:
        print(f"batch {n}: failed: {e}")
        continue
    rows = res.get("rankings", res) if isinstance(res, dict) else res
    print(f"batch {n}: got {len(rows) if isinstance(rows, list) else '?'} rows; keys {list(res.keys()) if isinstance(res, dict) else type(res).__name__}")
    if n == 1 or n == 20:
        print(json.dumps(res, indent=1)[:2500])

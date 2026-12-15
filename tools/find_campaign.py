"""One-off: look for a Nadeo campaign that isn't in the usual lists (e.g. the Learn campaign, tm.io /campaigns/learn/<id>).
Tries the live-services campaign endpoints and lists Nadeo's newest maps on Trackmania Exchange. Usage: find_campaign.py <id>"""
import sys, os, json, requests
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch import Nadeo, LIVE, CORE

cid = sys.argv[1] if len(sys.argv) > 1 else "166687"
api = Nadeo()
def show(label, url, **params):
    try:
        r = api.get(url, params=params or None, reauth=False)
        s = json.dumps(r)
        print(f"OK  {label}: {s[:1500]}")
        return r
    except Exception as e:
        print(f"--  {label}: {str(e)[:200]}")
for path in [f"/api/token/campaign/{cid}", f"/api/campaign/{cid}", "/api/campaign/learn", "/api/token/campaign/learn",
             "/api/campaign/learning", "/api/token/campaign/learning", "/api/campaign/official", "/api/token/campaign/official",
             f"/api/token/club/campaign/{cid}", "/api/token/campaign/training", "/api/campaign/training"]:
    show(path, LIVE + path, offset=0, length=3)
# the Learn campaign in full, without its playlist (media / picture fields, if any)
lr = show("learn full", LIVE + "/api/token/campaign/learn", offset=0, length=1)
if lr:
    for c in lr.get("campaignList", []):
        print("LEARN", json.dumps({k: v for k, v in c.items() if k != "playlist"}))
for club in (0, 150):
    show(f"club {club} campaign {cid}", f"{LIVE}/api/token/club/{club}/campaign/{cid}")
# the blog's media library: anything named "learn"
for q in ("learn", "learning", "tutorial", "december 2026", "update 2026"):
    try:
        r = requests.get("https://blog.trackmania.com/wp-json/wp/v2/media", timeout=30, params={"search": q, "per_page": 50, "_fields": "source_url,media_details.width,media_details.height,date"})
        for m in r.json() if r.ok else []:
            md = m.get("media_details") or {}
            print("WP", q, m.get("date"), md.get("width"), md.get("height"), m.get("source_url"))
    except Exception as e:
        print("WP error", q, e)
# Trackmania Exchange: newest maps uploaded by Ubisoft Nadeo (user 21)
try:
    h = {"User-Agent": os.environ.get("NADEO_USER_AGENT", "campaign-leaderboard")}
    r = requests.get("https://trackmania.exchange/api/maps", headers=h, timeout=30,
                     params={"authoruserid": 21, "count": 100, "order1": 6, "fields": "MapId,MapUid,Name,UploadedAt,Tags,Authors"})
    print("TMX", r.status_code)
    for m in r.json().get("Results", []):
        print("TMX", m.get("UploadedAt"), m.get("MapUid"), m.get("Name"))
except Exception as e:
    print("TMX error", e)

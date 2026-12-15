"""Manual helper (Actions → Grab images): downloads candidate pictures for the Discovery cars into ./grab/
(the official key art on blog.trackmania.com and the in-game media of the Discovery club campaigns) so they can be
looked at and picked. Nothing here goes on the site by itself."""
import json, os, sys, pathlib, requests
sys.path.insert(0, os.getcwd())
import fetch

out = pathlib.Path("grab"); out.mkdir(exist_ok=True)
UA = {"User-Agent": os.getenv("NADEO_USER_AGENT", "campaign-leaderboard image check")}
BLOG = "https://blog.trackmania.com//uploads/"
cands = []
for car, ym, names in [("snow", "2023/11", ["KEYART_SNOW_TXT_WEB", "KEYART_SNOW_WEB", "KEYART_SNOW", "KEYART_SNOW_TXT", "KEYART_SNOW_NOTXT_WEB"]),
                       ("rally", "2024/02", ["KEYART_RALLY_DATE_WEB", "KEYART_RALLY_WEB", "KEYART_RALLY", "KEYART_RALLY_TXT_WEB", "KEYART_RALLY_NOTXT_WEB"]),
                       ("desert", "2024/05", ["KEYART_DESERT_DATE", "KEYART_DESERT_DATE_WEB", "KEYART_DESERT_WEB", "KEYART_DESERT", "KEYART_DESERT_TXT_WEB"])]:
    for n in names:
        for ext in ("jpg", "png"):
            cands.append((f"blog_{car}_{n}.{ext}", f"{BLOG}{ym}/{n}.{ext}"))
api = fetch.Nadeo()
for club, cid, name in fetch.EXTRA_SETS["discovery"]["club"]:
    c = api.get(f"{fetch.LIVE}/api/token/club/{club}/campaign/{cid}")

    def walk(o, p=""):
        if isinstance(o, dict):
            for k, v in o.items(): yield from walk(v, f"{p}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o[:3]): yield from walk(v, f"{p}[{i}]")
        elif isinstance(o, str) and o.startswith("http") and any(x in o.lower() for x in (".jpg", ".png", ".jpeg", ".webp", "media", "image")):
            yield p, o
    for p, u in walk(c):
        print(name, p, u)
        cands.append((f"club_{name.split()[0].lower()}{p.replace('.', '_').replace('[', '_').replace(']', '')}.{u.split('?')[0].rsplit('.', 1)[-1][:4]}", u))
# Training maps' own thumbnails (no text) and a few other official pictures of the cars
try:
    tm = requests.get("https://arttumts.github.io/campaign-leaderboard/data/x/training/meta.json", timeout=30).json()
    mids = []
    def mwalk(o):
        if isinstance(o, dict):
            if isinstance(o.get("mid"), str): mids.append((o.get("name") or o.get("n") or o["mid"], o["mid"]))
            for v in o.values(): mwalk(v)
        elif isinstance(o, list):
            for v in o: mwalk(v)
    mwalk(tm)
    ids = list(dict.fromkeys(m for _, m in mids))
    for i in range(0, len(ids), 50):
        r = api.get(f"{fetch.CORE}/maps/", audience="NadeoServices", params={"mapIdList": ",".join(ids[i:i + 50])})
        for k, m in enumerate(r):
            if m.get("thumbnailUrl"):
                cands.append((f"training_{i + k + 1:02d}_{(m.get('name') or '').replace(' ', '_')[:30]}.jpg", m["thumbnailUrl"]))
except Exception as e:
    print("ERR training meta", e)
cands += [("ubi_20th_anniversary.jpg", "https://staticctf.ubisoft.com/J3yJr34U2pZ2Ieem48Dwy9uqj5PNUQTn/5Yqc2u89IMrUfnRMCJXeF4/d7ad4472eb678a5ac48f29d5ae51e06d/UN_Trackmania20YearAnniversary_Thumbnail.jpg"),
          ("yt_20th_anniversary.jpg", "https://i.ytimg.com/vi/z8RQqBqfhF4/maxresdefault.jpg"),
          ("learn_27NewsH-LEARN.jpg", "https://blog.trackmania.com//uploads/2026/12/27NewsH-LEARN.jpg"),
          ("learn_Update27-KV.jpg", "https://blog.trackmania.com//uploads/2026/12/Update27-KV.jpg"),
          ("learn_MainKV-Update27.jpg", "https://blog.trackmania.com//uploads/2026/12/MainKV-Update27.jpg")]
for fn, u in cands:
    try:
        r = requests.get(u, headers=UA, timeout=30)
        if r.ok and len(r.content) > 2000 and (r.headers.get("content-type", "").startswith("image") or r.content[:3] in (b"\xff\xd8\xff", b"\x89PN")):
            (out / fn).write_bytes(r.content); print("OK ", fn, len(r.content), u)
        else:
            print("-- ", r.status_code, u)
    except Exception as e:
        print("ERR", u, e)

# the blog's whole media library (WordPress): every upload whose name mentions a key art or one of the cars
for q in ("keyart", "snow", "rally", "desert", "winter", "spring", "summer", "fall", "campaign", "season", "wallpaper", "banner", "header", "trackmania", "royal", "nolog", "bg", "training", "anniversary", "trilogy", "original", "car", "update", "discovery", "stadium"):
    for page in range(1, 6):
        try:
            r = requests.get("https://blog.trackmania.com/wp-json/wp/v2/media", params={"search": q, "per_page": 100, "page": page}, headers=UA, timeout=30)
        except Exception as e:
            print("ERR media", q, e); break
        if not r.ok:
            print("-- media", q, page, r.status_code); break
        items = r.json()
        for it in items:
            u = it.get("source_url", "")
            print("MEDIA", q, it.get("date", "")[:10], it.get("media_details", {}).get("width"), "x", it.get("media_details", {}).get("height"), u)
            name = u.rsplit("/", 1)[-1]
            w = it.get("media_details", {}).get("width") or 0
            if w >= 1280 and it.get("mime_type", "").startswith("image") and not (out / f"wp_{name}").exists():
                try:
                    rr = requests.get(u, headers=UA, timeout=60)
                    if rr.ok: (out / f"wp_{name}").write_bytes(rr.content)
                except Exception as e:
                    print("ERR", u, e)
        if len(items) < 100:
            break

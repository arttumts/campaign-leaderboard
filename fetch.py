#!/usr/bin/env python3
"""
Trackmania 2020 – live all-time points for every official campaign (open / Personal_Best leaderboard).

Every map's top 1000 (DEPTH) is split into segments refreshed at different rates:

  A  ranks 1–100        every map, every run (daily)            1 request per map
  B  ranks 101–1000     current campaign every run,              9 requests per map
                        older maps on a 7-day rotation
  C  ranks 1001–DEPTH   only if DEPTH > 1000, 90-day rotation

Each run is capped by MAX_REQUESTS. With DEPTH=1000 the first full fetch is ~6,500 requests
(one run) and a normal daily run ~1,700 requests.

All fetched data lives in ./state (stored between runs as a GitHub release asset, not in git).
The script writes the site's data files to ./data.

Environment variables (GitHub Actions secrets):
  NADEO_LOGIN, NADEO_PASSWORD     dedicated server account (recommended)  OR
  UBI_EMAIL, UBI_PASSWORD         Ubisoft account
  NADEO_USER_AGENT                e.g. "campaign-leaderboard / you@email.com" (required by Nadeo)
  TM_OAUTH_ID, TM_OAUTH_SECRET    api.trackmania.com app, for display names

Tuning (optional):
  MAX_REQUESTS      Nadeo requests per run (default 12000)
  REQUEST_DELAY     seconds between Nadeo requests (default 1.5)
  B_DAYS / C_DAYS   rotation length in days for ranks 101–1000 / 1001–10000 (default 7 / 90)
  DEPTH             deepest rank fetched (default 1000, API maximum 10000)
  NAME_REQUESTS     display-name requests per run, 50 names each (default 1000)
"""

import base64
import gzip
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import requests

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state"
MAPS_DIR = STATE / "maps"
OUT = ROOT / "data"

MAX_REQUESTS = int(os.getenv("MAX_REQUESTS", "12000"))
REQUEST_DELAY = float(os.getenv("REQUEST_DELAY", "1.5"))
B_DAYS = float(os.getenv("B_DAYS", "7"))
C_DAYS = float(os.getenv("C_DAYS", "90"))
DEPTH = min(int(os.getenv("DEPTH", "1000")), 10000)
NAME_REQUESTS = int(os.getenv("NAME_REQUESTS", "1000"))
TAG_REQUESTS = int(os.getenv("TAG_REQUESTS", "300"))     # club-tag requests per run (150 players each), 0 = off
TAG_DAYS = float(os.getenv("TAG_DAYS", "7"))              # how often a player's club tag is re-checked
USER_AGENT = os.getenv("NADEO_USER_AGENT", "")
TOP_ROWS = 10000          # rows in the world list
COUNTRY_ROWS = 25000      # max rows per country file

CORE = "https://prod.trackmania.core.nadeo.online"
LIVE = "https://live-services.trackmania.nadeo.live"
UBI_APP_ID = "86263886-327a-4328-ac69-527f0d20a237"
TMX_API = "https://trackmania.exchange/api/maps"
TMX_DELAY = float(os.getenv("TMX_DELAY", "1.0"))

# segment -> (first offset, end offset)
SEGMENTS = {"A": (0, 100), "B": (100, min(DEPTH, 1000))}
if DEPTH > 1000:
    SEGMENTS["C"] = (1000, DEPTH)


# --------------------------------------------------------------------------- points
def map_points(position: int) -> float:
    """Nadeo's tiered formula: rank 1 = 40 000, 10 = 4 000, 100 = 2 000, 1000 = 1 000, 10 000 = 500.
    Ranks 1–10: 40 000 / rank. Otherwise, with tier = ceil(log10(rank)) and base = 4000 / 2^(tier-1):
    points = base * (1 + (10^tier - rank) / (9 * 10^(tier-1)))."""
    if position < 1:
        return 0.0
    if position <= 10:
        return 40000 / position
    tier = math.ceil(math.log10(position))
    base = 4000 / 2 ** (tier - 1)
    return base * (1 + (10 ** tier - position) / (9 * 10 ** (tier - 1)))


# --------------------------------------------------------------------------- Nadeo client
class Nadeo:
    def __init__(self):
        if not USER_AGENT:
            sys.exit("Set NADEO_USER_AGENT (project / contact), Nadeo requires it.")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = USER_AGENT
        self.tokens = {}
        self.ubi_ticket = None
        self.requests = 0

    def _ubi_ticket(self):
        email, pw = os.environ["UBI_EMAIL"], os.environ["UBI_PASSWORD"]
        r = self.s.post(
            "https://public-ubiservices.ubi.com/v3/profiles/sessions",
            headers={"Content-Type": "application/json", "Ubi-AppId": UBI_APP_ID,
                     "Authorization": "Basic " + base64.b64encode(f"{email}:{pw}".encode()).decode()},
            json={},
        )
        r.raise_for_status()
        return r.json()["ticket"]

    def token(self, audience: str, force=False) -> str:
        if not force and audience in self.tokens:
            return self.tokens[audience]
        if os.getenv("NADEO_LOGIN"):
            # strip: a secret pasted with a trailing space or newline would otherwise fail with 401
            login, pw = os.environ["NADEO_LOGIN"].strip(), os.environ.get("NADEO_PASSWORD", "").strip()
            if not pw:
                sys.exit("NADEO_PASSWORD is empty. Add it under Settings → Secrets and variables → Actions.")
            r = self.s.post(
                f"{CORE}/v2/authentication/token/basic",
                headers={"Authorization": "Basic " + base64.b64encode(f"{login}:{pw}".encode()).decode()},
                json={"audience": audience},
            )
        elif os.getenv("UBI_EMAIL"):
            if self.ubi_ticket is None or force:
                self.ubi_ticket = self._ubi_ticket()
            r = self.s.post(f"{CORE}/v2/authentication/token/ubiservices",
                            headers={"Authorization": f"ubi_v1 t={self.ubi_ticket}"},
                            json={"audience": audience})
        else:
            sys.exit("Set NADEO_LOGIN/NADEO_PASSWORD or UBI_EMAIL/UBI_PASSWORD.")
        if r.status_code == 401:
            sys.exit(f"Nadeo login failed (401 Unauthorized) for login '{os.getenv('NADEO_LOGIN', '').strip()}'. "
                     "Check that NADEO_LOGIN is the server/service account login exactly as shown on trackmania.com "
                     "and that NADEO_PASSWORD is that account's password.")
        r.raise_for_status()
        self.tokens[audience] = r.json()["accessToken"]
        return self.tokens[audience]

    def get(self, url, audience="NadeoLiveServices", params=None, reauth=True):
        r = None
        for attempt in range(6):
            r = self.s.get(url, params=params,
                           headers={"Authorization": f"nadeo_v1 t={self.token(audience)}"})
            self.requests += 1
            if r.status_code in (401, 403) and not reauth:
                r.raise_for_status()
            if r.status_code == 401:
                self.token(audience, force=True)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                wait = 30 * (attempt + 1)
                print(f"  HTTP {r.status_code}, backing off {wait}s …", flush=True)
                time.sleep(wait)
                continue
            r.raise_for_status()
            time.sleep(REQUEST_DELAY)
            return r.json()
        r.raise_for_status()
        raise RuntimeError(f"Giving up on {url}")


# --------------------------------------------------------------------------- state helpers
def load_json(path, default):
    try:
        if str(path).endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8") as f:
                return json.load(f)
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def save_json(path, data, compress=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if compress:
        with gzip.open(path, "wt", encoding="utf-8") as f:
            f.write(text)
    else:
        path.write_text(text, encoding="utf-8")


class Accounts:
    """accountId <-> integer index, plus each account's latest zoneId."""

    def __init__(self):
        d = load_json(STATE / "accounts.json.gz", {"ids": [], "zones": []})
        self.ids, self.zones = d["ids"], d["zones"]
        self.index = {a: i for i, a in enumerate(self.ids)}

    def idx(self, account_id, zone):
        i = self.index.get(account_id)
        if i is None:
            i = self.index[account_id] = len(self.ids)
            self.ids.append(account_id)
            self.zones.append(zone)
        elif zone:
            self.zones[i] = zone
        return i

    def save(self):
        save_json(STATE / "accounts.json.gz", {"ids": self.ids, "zones": self.zones}, compress=True)


def strip_format(name: str) -> str:
    return re.sub(r"\$([0-9a-fA-F]{3}|[lh]\[[^\]]*\]|.)", "", name or "").strip()


# --------------------------------------------------------------------------- fetching
def get_campaigns(api: Nadeo):
    campaigns, offset = [], 0
    while True:
        try:
            data = api.get(f"{LIVE}/api/campaign/official", params={"offset": offset, "length": 50})
        except requests.HTTPError:
            data = api.get(f"{LIVE}/api/token/campaign/official", params={"offset": offset, "length": 50})
        batch = data.get("campaignList", [])
        campaigns += batch
        offset += len(batch)
        if not batch or offset >= data.get("itemCount", 0):
            break
    out = []
    for c in campaigns:
        name = strip_format(c.get("name", ""))
        maps = sorted(c.get("playlist", []), key=lambda m: m["position"])
        out.append({"name": name, "start": c.get("startTimestamp"), "end": c.get("endTimestamp"),
                    "maps": [{"uid": m["mapUid"], "name": f"{name} - {m['position'] + 1:02d}"} for m in maps]})
    out.sort(key=lambda c: c["start"] or 0)
    save_json(STATE / "campaigns.json", out)
    return out


def fetch_segment(api: Nadeo, accounts: Accounts, uid: str, seg: str):
    start, end = SEGMENTS[seg]
    entries = []
    for offset in range(start, end, 100):
        data = api.get(f"{LIVE}/api/token/leaderboard/group/Personal_Best/map/{uid}/top",
                       params={"onlyWorld": "true", "length": 100, "offset": offset})
        top = (data.get("tops") or [{}])[0].get("top", [])
        entries += [[accounts.idx(t["accountId"], t.get("zoneId")), t["position"], t["score"]] for t in top]
        if len(top) < 100:
            break
    return entries


RANKS = os.getenv("RANKS", "")   # "top100" = ranks 1-100 of every map (daily run), "all" = ranks 1-1000 on every map (weekly run),
                                 # "current" = ranks 1-100 of the current campaign (hourly run)


def plan(campaigns, now):
    """Pick (map, segment) jobs for this run, most important first."""
    current = max(campaigns, key=lambda c: c["start"] or 0)
    all_maps = [m for c in campaigns for m in c["maps"]]
    cur_uids = {m["uid"] for m in current["maps"]}
    ages = {}
    for m in all_maps:
        st = load_json(MAPS_DIR / f"{m['uid']}.json.gz", {})
        ages[m["uid"]] = {s: (now - st[s]["t"]) / 86400 if s in st else 1e9 for s in SEGMENTS}

    if RANKS == "current":                 # hourly run: ranks 1-100 of the current campaign only
        return [(m, "A") for m in current["maps"] if ages[m["uid"]]["A"] > 0.02]
    jobs = []
    # A: every map, if older than ~a day (or missing)
    jobs += [(m, "A") for m in sorted(all_maps, key=lambda m: -ages[m["uid"]]["A"]) if ages[m["uid"]]["A"] > 0.8]
    if RANKS == "top100":
        return jobs
    if RANKS == "all":                     # every map's ranks 101-1000 (and deeper, if DEPTH > 1000)
        for seg in SEGMENTS:
            if seg != "A":
                jobs += [(m, seg) for m in sorted(all_maps, key=lambda m: -ages[m["uid"]][seg]) if ages[m["uid"]][seg] > 0.8]
        return jobs
    # B: current campaign daily, older maps on rotation
    jobs += [(m, "B") for m in current["maps"] if ages[m["uid"]]["B"] > 0.8]
    for seg, days in (("B", B_DAYS), ("C", C_DAYS)):
        if seg not in SEGMENTS:
            continue
        pool = sorted([m for m in all_maps if not (seg == "B" and m["uid"] in cur_uids)],
                      key=lambda m: -ages[m["uid"]][seg])
        quota = math.ceil(len(pool) / days)
        overdue = sum(1 for m in pool if ages[m["uid"]][seg] > days)
        jobs += [(m, seg) for m in pool[:max(quota, overdue)] if ages[m["uid"]][seg] > 0.8]
    return jobs


def map_info(api, uids):
    """mapUid -> {"at": author time ms, "name": map name}. Fetched once per map and cached (~7 requests in total).
    Names matter: since 2026 the last five maps of a campaign have their own names (e.g. "Egypt 2026")."""
    path = STATE / "mapinfo.json"
    info = load_json(path, {})
    missing = [u for u in uids if u not in info or "name" not in info[u] or "id" not in info[u]]
    for i in range(0, len(missing), 100):
        chunk = missing[i:i + 100]
        try:
            data = api.get(f"{LIVE}/api/token/map/get-multiple", params={"mapUidList": ",".join(chunk)})
            maps = data.get("mapList", []) if isinstance(data, dict) else data
        except requests.HTTPError:
            maps = api.get(f"{CORE}/maps/", audience="NadeoServices", params={"mapUidList": ",".join(chunk)})
        for m in maps or []:
            uid = m.get("uid") or m.get("mapUid")
            at = m.get("authorTime", m.get("authorScore"))
            if uid and at is not None:
                info[uid] = {"at": at, "name": strip_format(m.get("name", "")), "id": m.get("mapId") or m.get("id")}
    if missing:
        save_json(path, info)
    return info


def tmx_info(uids):
    """Map styles from Trackmania Exchange: mapUid -> {"id": TMX id, "tags": [tag ids]}, plus the tag catalog.
    The first time, every map uploaded by "Ubisoft Nadeo" is listed in pages of 100 (~11 requests for all
    official campaign maps). After that only maps that are still missing (a new campaign) are looked up one
    by one; maps not found on TMX are retried weekly. Everything is cached, so styles are fetched once."""
    path = STATE / "tmx.json"
    d = load_json(path, {"maps": {}, "tags": {}})
    now = time.time()
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    fields = "MapId,MapUid,Uploader.Name,Tags"

    def keep(m):
        d["maps"][m["MapUid"]] = {"id": m["MapId"], "tags": [t["TagId"] for t in m.get("Tags") or []], "t": now}
        for t in m.get("Tags") or []:
            d["tags"][str(t["TagId"])] = {"name": t["Name"], "color": t.get("Color") or ""}

    wanted = set(uids)
    if not d.get("bulk"):
        print("Listing Ubisoft Nadeo maps on Trackmania Exchange …", flush=True)
        after, pages = None, 0
        try:
            while pages < 60:
                params = {"fields": fields, "author": "Ubisoft Nadeo", "count": 100}
                if after:
                    params["after"] = after
                r = s.get(TMX_API, params=params, timeout=30)
                r.raise_for_status()
                j = r.json()
                pages += 1
                for m in j.get("Results", []):
                    if m.get("MapUid") in wanted:
                        keep(m)
                if not j.get("More") or not j.get("Results"):
                    break
                after = j["Results"][-1]["MapId"]
                time.sleep(TMX_DELAY)
            d["bulk"] = now
            print(f"  {pages} pages, styles for {sum(u in d['maps'] for u in wanted)}/{len(wanted)} maps", flush=True)
        except (requests.RequestException, ValueError) as e:
            print(f"  TMX listing failed ({e}), falling back to per-map lookups", flush=True)

    todo = [u for u in uids if u not in d["maps"]
            or (d["maps"][u]["id"] is None and now - d["maps"][u]["t"] > 7 * 86400)]
    if todo:
        print(f"Looking up styles for {len(todo)} maps on Trackmania Exchange …", flush=True)
    for u in todo:
        try:
            r = s.get(TMX_API, params={"fields": fields, "uid": u}, timeout=30)
            if r.status_code == 429:
                print("  TMX rate limited, continuing next run", flush=True)
                break
            r.raise_for_status()
            results = [m for m in r.json().get("Results", []) if m.get("MapUid") == u]
            results.sort(key=lambda m: (m.get("Uploader") or {}).get("Name") != "Ubisoft Nadeo")
            if results:
                keep(results[0])
            else:
                d["maps"][u] = {"id": None, "tags": [], "t": now}
        except (requests.RequestException, ValueError) as e:
            print(f"  TMX lookup failed for {u}: {e}", flush=True)
        time.sleep(TMX_DELAY)
    save_json(path, d)
    return d


def zone_countries(api):
    """zoneId -> (country name, flag code)."""
    zones = load_json(STATE / "zones.json", None)
    if zones is None and api:
        zones = api.get(f"{CORE}/zones/", audience="NadeoServices")
        save_json(STATE / "zones.json", zones)
    zones = zones or []
    codes = load_json(ROOT / "countries.json", {})
    by_id = {z["zoneId"]: z for z in zones}
    result = {}
    for zid, z in by_id.items():
        chain, cur = [], z
        while cur:
            chain.append(cur)
            cur = by_id.get(cur.get("parentId"))
        chain.reverse()                       # World, continent, country, region …
        country = chain[2] if len(chain) > 2 else None
        if not country:
            continue
        name = country["name"]
        code = codes.get(name.lower(), "")
        if not code:                          # try the 3-letter code in the flag path, e.g. .../FIN
            m = re.search(r"/([A-Z]{3})(?:\.|/|$)", country.get("icon", "") or "")
            code = codes.get(m.group(1).lower(), "") if m else ""
        result[zid] = (name, code)
    return result


def display_names(account_ids):
    path = STATE / "names.json.gz"
    names = load_json(path, {})
    cid, secret = os.getenv("TM_OAUTH_ID"), os.getenv("TM_OAUTH_SECRET")
    missing = [a for a in account_ids if a not in names][: NAME_REQUESTS * 50]
    if not missing or not (cid and secret):
        return names
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    r = s.post("https://api.trackmania.com/api/access_token",
               data={"grant_type": "client_credentials", "client_id": cid, "client_secret": secret})
    r.raise_for_status()
    s.headers["Authorization"] = "Bearer " + r.json()["access_token"]
    print(f"Fetching {len(missing)} display names …", flush=True)
    for i in range(0, len(missing), 50):
        chunk = missing[i:i + 50]
        r = s.get("https://api.trackmania.com/api/display-names", params=[("accountId[]", a) for a in chunk])
        if r.status_code == 429:
            print("  name API rate limited, stopping for this run")
            break
        if r.ok and isinstance(r.json(), dict):
            names.update(r.json())
        time.sleep(1.5)
    save_json(path, names, compress=True)
    return names


def club_tags(api, account_ids, now):
    """accountId -> club tag (with Trackmania $-formatting). Each player is re-checked every TAG_DAYS days,
    best world rank first, at most TAG_REQUESTS requests of 150 players per run. Openplanet notes that this
    endpoint may need a Ubisoft-account token: if the server account is refused, tags are skipped for 30 days."""
    path = STATE / "clubtags.json.gz"
    data = load_json(path, {"tags": {}, "checked": {}, "off_until": 0})
    tags, checked = data["tags"], data["checked"]
    if not api or TAG_REQUESTS <= 0 or data.get("off_until", 0) > now:
        return tags
    due = [a for a in account_ids if now - checked.get(a, 0) > TAG_DAYS * 86400][: TAG_REQUESTS * 150]
    if due:
        print(f"Checking club tags for {len(due)} players …", flush=True)
    for i in range(0, len(due), 150):
        chunk = due[i:i + 150]
        try:
            res = api.get(f"{CORE}/accounts/clubTags/", audience="NadeoServices",
                          params={"accountIdList": ",".join(chunk)}, reauth=False)
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else "?"
            print(f"  club tags refused (HTTP {code}); skipping them for 30 days", flush=True)
            if code in (401, 403):
                data["off_until"] = now + 30 * 86400
            break
        for a in chunk:
            checked[a] = now
            tags.pop(a, None)
        for t in res if isinstance(res, list) else []:
            if t.get("accountId") and t.get("clubTag"):
                tags[t["accountId"]] = t["clubTag"]
    save_json(path, data, compress=True)
    return tags


# --------------------------------------------------------------------------- building the site data
def merged_entries(state):
    """Union of a map's segments; a player keeps the entry from the freshest/highest segment."""
    seen, out = set(), []
    for seg in ("A", "B", "C"):
        for idx, pos, score in state.get(seg, {}).get("e", []):
            if idx not in seen:
                seen.add(idx)
                out.append((idx, pos, score))
    return out


def build(campaigns, map_states, account_ids, account_zones, countries, names, generated, now, mapinfo=None, tmx=None, tags=None):
    videos = load_json(STATE / "youtube.json", {"videos": {}})["videos"]
    mapinfo = mapinfo or {}
    tmx = tmx or {"maps": {}, "tags": {}}
    # styles used by official maps, most common first
    tag_count = {}
    for c in campaigns:
        for m in c["maps"]:
            for t in tmx["maps"].get(m["uid"], {}).get("tags", []):
                tag_count[t] = tag_count.get(t, 0) + 1
    style_ids = sorted(tag_count, key=lambda t: -tag_count[t])
    # Maps are grouped by their exact set of tags. Per-player points are stored per group, so the site can add up
    # any combination of included/excluded styles without counting a map with several tags twice.
    group_ix, groups, map_groups = {}, [], []
    n_acc, n_camp = len(account_ids), len(campaigns)
    total = np.zeros(n_acc, np.float64)
    camp = np.zeros((n_acc, n_camp), np.float32)
    stats = {k: np.zeros(n_acc, np.int32) for k in ("wr", "t3", "t10", "t100", "at", "maps")}
    best = np.full(n_acc, 10 ** 6, np.int32)

    maps_out, fresh = [], {s: [] for s in SEGMENTS}
    wrhist_all = load_json(STATE / "wrhist.json", {})
    def wr_date(uid, aid, score, seen):
        """[unix time, kind] of the current WR (kinds as in update_wr_history); kind 1 = not known, on or before"""
        h = wrhist_all.get(uid) or []
        if h and (h[-1][1], h[-1][2]) == (aid, score):
            return [int(h[-1][0]), h[-1][3] if len(h[-1]) > 3 else 0]
        return [int(seen), 1]
    map_entries = []          # per site map: (account idx, position, time) arrays, for the player and campaign views
    map_uids = []             # per site map: its uid
    for ci, c in enumerate(campaigns):
        for m in c["maps"]:
            st = map_states.get(m["uid"], {})
            for s in SEGMENTS:
                fresh[s].append((now - st[s]["t"]) / 86400 if s in st else None)
            entries = merged_entries(st)
            key = tuple(sorted(tmx["maps"].get(m["uid"], {}).get("tags", [])))
            if key not in group_ix:
                group_ix[key] = len(groups)
                groups.append({"tags": list(key), "maps": 0})
            g = group_ix[key]
            groups[g]["maps"] += 1
            if entries:
                idx = np.fromiter((e[0] for e in entries), np.int64, len(entries))
                pos = np.fromiter((e[1] for e in entries), np.int64, len(entries))
                pts = np.array([map_points(p) for p in pos])
                np.add.at(total, idx, pts)
                np.add.at(camp[:, ci], idx, pts.astype(np.float32))
                np.add.at(stats["maps"], idx, 1)
                for k, lim in (("wr", 1), ("t3", 3), ("t10", 10), ("t100", 100)):
                    np.add.at(stats[k], idx[pos <= lim], 1)
                at = mapinfo.get(m["uid"], {}).get("at")
                if at:
                    score = np.fromiter((e[2] for e in entries), np.int64, len(entries))
                    np.add.at(stats["at"], idx[score <= at], 1)
                np.minimum.at(best, idx, pos)
                map_groups.append((g, idx, pos, pts))
                map_entries.append((idx, pos, np.fromiter((e[2] for e in entries), np.int64, len(entries))))
            else:
                map_entries.append(None)
            a = st.get("A", {}).get("e", [])
            wr = min(a, key=lambda e: e[1]) if a else None
            tm = tmx["maps"].get(m["uid"], {})
            real = mapinfo.get(m["uid"], {}).get("name")
            map_uids.append(m["uid"])
            maps_out.append({"name": real or m["name"], "uid": m["uid"], "c": ci, "n": len(entries), "at": mapinfo.get(m["uid"], {}).get("at"),
                             "tmx": tm.get("id"), "tags": tm.get("tags", []),
                             "wr": account_ids[wr[0]] if wr else None, "wrTime": wr[2] if wr else None,
                             "wrDate": wr_date(m["uid"], account_ids[wr[0]], wr[2], st["A"]["t"]) if wr else None,
                             "yt": match_video(videos, real or m["name"], wr[2]) if wr and videos else None})
            man = MANUAL_VIDEOS.get(m["uid"])
            if wr and man and man["time"] == wr[2]:          # a video added by hand (e.g. not in the channel's uploads list)
                maps_out[-1]["yt"] = man["video"]
            if wr and videos and not maps_out[-1]["yt"]:
                old = older_video(videos, real or m["name"])
                if old and old[1] > wr[2]:          # a slower (older) WR's video
                    maps_out[-1]["ytOld"] = old

    order = np.argsort(-total, kind="stable")
    order = order[total[order] > 0]
    world_rank = np.zeros(n_acc, np.int32)
    world_rank[order] = np.arange(1, len(order) + 1)

    # best finish in a single campaign's ranking, and in how many campaigns it was reached
    camp_best = np.full(n_acc, 0, np.int32)
    camp_best_n = np.zeros(n_acc, np.int32)
    camp_best_ci = np.full(n_acc, -1, np.int32)     # campaign of the best finish (the latest one on ties)
    camp_rank_sum = np.zeros(n_acc, np.float64)
    camp_count = np.zeros(n_acc, np.int32)
    camp_rank = np.zeros((n_acc, n_camp), np.int32)  # rank in each campaign (0 = no points there)
    for ci in range(n_camp):
        col = np.round(camp[:, ci])                # rank on the points shown on the site
        o = np.argsort(-col, kind="stable")
        o = o[col[o] > 0]
        vals = col[o]                                  # descending
        # shared rank for equal points: 1 + number of players with strictly more points
        r = (np.searchsorted(-vals, -vals, side="left") + 1).astype(np.int32)
        camp_rank[o, ci] = r
        camp_rank_sum[o] += r
        camp_count[o] += 1
        cur = camp_best[o]
        better = (cur == 0) | (r < cur)
        same = r == cur
        camp_best_n[o[same]] += 1
        camp_best[o[better]] = r[better]
        camp_best_n[o[better]] = 1
        camp_best_ci[o[better | same]] = ci

    zone_info = [countries.get(z, ("", "")) if z else ("", "") for z in account_zones]

    # maps in the top 1000, a week ago: one snapshot per UTC day ({day: {account: maps}}), the change is shown on the site
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    week_ago = time.strftime("%Y-%m-%d", time.gmtime(now - 7 * 86400))
    hist = load_json(STATE / "mapcount_hist.json.gz", {})
    base_day = min((d for d in hist if week_ago <= d < day), default=None)
    base = hist.get(base_day, {}) if base_day else None
    maps_delta = np.zeros(n_acc, np.int32)
    if base is not None:
        for i, aid in enumerate(account_ids):
            if stats["maps"][i] or aid in base:
                maps_delta[i] = int(stats["maps"][i]) - base.get(aid, 0)
    if WRITE_SNAPSHOT:
        hist[day] = {aid: int(stats["maps"][i]) for i, aid in enumerate(account_ids) if stats["maps"][i]}
        cutoff = time.strftime("%Y-%m-%d", time.gmtime(now - 9 * 86400))
        save_json(STATE / "mapcount_hist.json.gz", {d: v for d, v in hist.items() if d >= cutoff}, compress=True)

    def row(i, crank=None):
        aid = account_ids[i]
        name, code = zone_info[i]
        r = [int(world_rank[i]), names.get(aid) or aid[:8], code, round(float(total[i])),
             int(stats["wr"][i]), int(stats["t10"][i]), int(stats["t100"][i]), int(stats["at"][i]),
             int(stats["maps"][i]), [int(camp_best[i]), int(camp_best_n[i]),
              round(float(camp_rank_sum[i] / camp_count[i]), 1) if camp_count[i] else 0, int(camp_best_ci[i])],
             [int(round(x)) for x in camp[i]],
             # [group, points, WRs, sum of positions, best position(, times at best if > 1)]; the number of maps comes from the map bitset
             [[g, int(round(v[0])), int(v[1]), int(v[2]), int(v[4])] + ([v[5]] if v[5] > 1 else []) for g, v in sorted(gacc.get(i, {}).items())],
             crank or 0, (tags or {}).get(aid, ""), top100.get(i, []), camp_rank[i].tolist(),
             base64.b64encode(map_bits[i].tobytes()).decode(), int(stats["t3"][i]), int(maps_delta[i])]
        return r

    by_country = {}
    for i in order:
        name, code = zone_info[i]
        if code:
            by_country.setdefault(code, {"name": name, "ids": []})["ids"].append(i)
    country_meta = []
    shown = np.zeros(n_acc, bool)
    shown[order[:TOP_ROWS]] = True
    for v in by_country.values():
        shown[v["ids"][:COUNTRY_ROWS]] = True

    # per-player points and WRs per tag group, only for players that appear on the site
    gacc = {}
    for g, idx, pos, pts in map_groups:
        mask = shown[idx]
        for i, p, ps in zip(idx[mask].tolist(), pts[mask].tolist(), pos[mask].tolist()):
            v = gacc.setdefault(i, {}).get(g)
            if v is None:     # [points, WRs, sum of positions, maps, best position, times at best]
                gacc[i][g] = [p, 1 if ps == 1 else 0, ps, 1, ps, 1]
            else:
                v[0] += p
                v[1] += ps == 1
                v[2] += ps
                v[3] += 1
                if ps < v[4]:
                    v[4], v[5] = ps, 1
                elif ps == v[4]:
                    v[5] += 1

    # every top-100 time of a player shown on the site: [map index, position, time] (for the WR / top 10 / top 100 lists)
    # top 10 times also carry when they were driven (unix time), if known for that exact time: [map, pos, time, ts]
    recdates = load_json(STATE / "recdates.json.gz", {})
    top100 = {}
    for mi, me in enumerate(map_entries):
        if me is None:
            continue
        idx, pos, score = me
        rd = recdates.get(map_uids[mi], {})
        for i, p, t in zip(idx.tolist(), pos.tolist(), score.tolist()):
            if p <= 100 and shown[i]:
                x = [mi, p, t]
                if p <= 10:
                    r = rd.get(account_ids[i])
                    if r and r[0] == t:
                        x.append(int(r[1]))
                top100.setdefault(i, []).append(x)

    # WR history per map (from wrhist.json, kept by the fetcher); a map without history yet shows its current WR
    # as the first known record. [unix time, name, country, time ms, kind] (kinds: see update_wr_history)
    wrhist = load_json(STATE / "wrhist.json", {})
    acc_ix = {a: i for i, a in enumerate(account_ids)}
    hist_ids = set()
    def wr_history_out(mi):
        uid = map_uids[mi]
        h = wrhist.get(uid)
        if not h:
            st = map_states.get(uid, {})
            a = st.get("A", {}).get("e", [])
            if not a:
                return []
            w = min(a, key=lambda e: e[1])
            h = [[st["A"]["t"], account_ids[w[0]], w[2], 1]]
        out = []
        for ev in h:
            aid = ev[1]
            hist_ids.add(aid)
            i = acc_ix.get(aid)
            out.append([int(ev[0]), names.get(aid) or aid[:8], zone_info[i][1] if i is not None else "", ev[2],
                        ev[3] if len(ev) > 3 else 0])
        return out

    # one file per campaign with every map's top times: [position, time, world rank] (loaded when a campaign is opened)
    (OUT / "camp").mkdir(parents=True, exist_ok=True)
    for old in (OUT / "camp").glob("*.json"):
        old.unlink()
    latest10 = []        # newest dated top 10 times, LATEST10 per campaign: [map, pos, time, ts, name, country]
    for ci in range(n_camp):
        mis = [mi for mi, m in enumerate(maps_out) if m["c"] == ci]
        e, l10 = [], []
        for mi in mis:
            me = map_entries[mi]
            rd = recdates.get(map_uids[mi], {})
            def entry(i, p, t):
                x = [p, t, int(world_rank[i])]
                if p <= 100:                                  # when it was driven, if known for this exact time
                    r = rd.get(account_ids[i])
                    if r and r[0] == t:
                        x.append(int(r[1]))
                return x
            e.append([] if me is None else
                     [entry(i, p, t) for i, p, t in sorted(zip(me[0].tolist(), me[1].tolist(), me[2].tolist()), key=lambda x: x[1])])
            if me is not None:
                for i, p, t in zip(me[0].tolist(), me[1].tolist(), me[2].tolist()):
                    r = rd.get(account_ids[i]) if p <= 10 else None
                    if r and r[0] == t:
                        l10.append([mi, p, t, int(r[1]), names.get(account_ids[i]) or account_ids[i][:8], zone_info[i][1]])
        latest10 += sorted(l10, key=lambda x: -x[3])[:LATEST10]
        # campaign top 100 by campaign points: [world rank, points, campaign rank]
        col = np.round(camp[:, ci])
        o = np.argsort(-col, kind="stable")[:100]
        o = o[col[o] > 0]
        ctop = [[int(world_rank[i]), int(col[i]), int((col > col[i]).sum()) + 1] for i in o]
        # names of everyone in the campaign top 100 or in a map's top 100: world rank -> [name, country, club tag]
        who = set(o.tolist())
        for mi in mis:
            me = map_entries[mi]
            if me is not None:
                who.update(i for i, p in zip(me[0].tolist(), me[1].tolist()) if p <= 100)
        pl = {}
        for i in who:
            aid = account_ids[i]
            pl[int(world_rank[i])] = [names.get(aid) or aid[:8], zone_info[i][1], (tags or {}).get(aid, "")]
        save_json(OUT / "camp" / f"{ci}.json", {"maps": mis, "e": e, "top": ctop, "players": pl,
                                                 "wrh": [wr_history_out(mi) for mi in mis]})

    # one bit per map (in site map order): is the player in that map's top DEPTH? Lets the site count
    # completion for any campaign/style filter combination.
    map_bits = np.zeros((n_acc, (len(maps_out) + 7) // 8), np.uint8)
    for mi, me in enumerate(map_entries):
        if me is not None:
            np.bitwise_or.at(map_bits, (me[0], mi >> 3), np.uint8(1 << (mi & 7)))
    country_rank = {i: k + 1 for v in by_country.values() for k, i in enumerate(v["ids"])}
    top_rows = [row(i, country_rank.get(i)) for i in order[:TOP_ROWS]]
    (OUT / "c").mkdir(parents=True, exist_ok=True)
    for old in (OUT / "c").glob("*.json"):
        old.unlink()
    camp_wins = (camp_rank == 1).sum(axis=1)          # campaigns each player finished #1 in (shared on ties)
    for code, v in by_country.items():
        ids = v["ids"]
        save_json(OUT / "c" / f"{code}.json", [row(i, k + 1) for k, i in enumerate(ids[:COUNTRY_ROWS])])
        country_meta.append({"code": code, "name": v["name"], "players": len(ids),
                             "points": round(float(total[ids].sum())), "wr": int(stats["wr"][ids].sum()),
                             "cwins": int(camp_wins[ids].sum())})
    country_meta.sort(key=lambda c: -c["points"])

    id_name = lambda a: names.get(a) or (a[:8] if a else None)
    acc_index = {a: i for i, a in enumerate(account_ids)}
    for m in maps_out:
        aid = m.pop("wr")
        m["wrName"] = id_name(aid)
        m["wrCode"] = zone_info[acc_index[aid]][1] if aid else ""

    def summary(vals, days):
        have = [v for v in vals if v is not None]
        return {"coverage": round(len(have) / max(len(vals), 1), 3),
                "maxAgeDays": round(max(have), 1) if have else None, "rotationDays": days}

    meta = {
        "generated": generated, "depth": DEPTH, "players": int(len(order)),
        "campaigns": [{"name": c["name"], "start": c["start"], "end": c["end"]} for c in campaigns],
        "maps": maps_out, "countries": country_meta,
        "styles": [{"id": t, "name": tmx["tags"].get(str(t), {}).get("name", str(t)),
                    "color": tmx["tags"].get(str(t), {}).get("color", ""), "maps": tag_count[t]} for t in style_ids],
        "groups": groups,
        "fresh": {s: summary(fresh[s], {"A": 1, "B": B_DAYS, "C": C_DAYS}[s]) for s in SEGMENTS},
        "countryRows": COUNTRY_ROWS,
        "latest10": sorted(latest10, key=lambda x: -x[3]),
    }
    save_json(OUT / "meta.json", meta)
    save_json(OUT / "top.json", top_rows)
    # accounts shown anywhere on the site, best world rank first (for display-name fetching)
    wr_ids = [a for a in (account_ids[i] for i in order if shown[i])]
    seen = set(wr_ids)
    wr_ids += [a for a in hist_ids if a not in seen]      # WR holders in the history need names too
    return meta, wr_ids


LATEST10 = 25        # newest top 10 times kept per campaign for the Maps tab's "Latest top 10s"


# --------------------------------------------------------------------------- main
WR_BACKFILL = int(os.getenv("WR_BACKFILL", "700"))   # max maps per run whose starting WR gets its exact date


def record_times(api, map_id, aids):
    """accountId -> (time ms, unix timestamp of that PB) on one map (one request, up to ~150 accounts).
    Returns None if the records endpoint refuses this account type."""
    try:
        res = api.get(f"{CORE}/v2/mapRecords/by-account/", audience="NadeoServices",
                      params={"accountIdList": ",".join(aids), "mapId": map_id}, reauth=False)
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code in (401, 403):
            return None
        raise
    out = {}
    for r in res if isinstance(res, list) else []:
        try:
            ts = int(datetime.fromisoformat(r["timestamp"]).timestamp())
            out[r["accountId"]] = (r["recordScore"]["time"], ts)
        except (KeyError, TypeError, ValueError):
            pass
    return out


def update_wr_history(api, campaigns, map_states, account_ids, mapinfo):
    """WR history per map in state/wrhist.json: [[unix time, accountId, time ms, kind], ...], oldest first.
    kind 0 = new WR seen by this site, dated by the record's own timestamp
         1 = WR when tracking started, date unknown (set on or before the given date)
         2 = (reserved for older WRs imported later)
         3 = new WR seen by this site, dated by when it was seen (the record timestamp was unavailable)
         4 = the WR when tracking started, dated by its record timestamp (history before it is not known)
    New WRs cost one request each; dating the starting WRs costs one request per map, once."""
    path = STATE / "wrhist.json"
    hist = load_json(path, {})
    ok = api is not None              # records endpoint usable (turned off on 401/403)
    new = rebuilt = 0
    for c in campaigns:
        for m in c["maps"]:
            uid = m["uid"]
            st = map_states.get(uid, {}).get("A")
            if not st or not st.get("e"):
                continue
            a = sorted(st["e"], key=lambda e: e[1])
            w = a[0]
            aid, score, seen = account_ids[w[0]], w[2], int(st["t"])
            h = hist.get(uid, [])
            map_id = mapinfo.get(uid, {}).get("id")
            pending = not h or all(ev[3] == 1 for ev in h)
            if pending and ok and map_id and rebuilt < WR_BACKFILL and api.requests < MAX_REQUESTS - 20:
                # first look at this map: date the current WR by its own record timestamp (exact). Older WRs are
                # not reconstructed: a WR that its holder later beat themselves can't be seen any more.
                rt = record_times(api, map_id, [aid])
                if rt is None:
                    ok = False
                    print("  record timestamps refused for this account; WR dates use detection time", flush=True)
                elif aid in rt:
                    hist[uid] = h = [[rt[aid][1], aid, score, 4]]
                    rebuilt += 1
                    continue
            if not h:
                hist[uid] = [[seen, aid, score, 1]]
            elif (h[-1][1], h[-1][2]) != (aid, score) and seen > h[-1][0]:
                ts = None
                if ok and map_id:
                    rt = record_times(api, map_id, [aid])
                    if rt is None:
                        ok = False
                    elif aid in rt:
                        ts = rt[aid][1]
                h.append([ts, aid, score, 0] if ts else [seen, aid, score, 3])
                new += 1
    save_json(path, hist)
    print(f"WR history: {new} new WRs, {rebuilt} starting WRs dated.", flush=True)


YT_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()
YT_HANDLE = os.getenv("YOUTUBE_HANDLE", "@Trackmania2020WorldRecords")


def youtube_videos():
    """Titles of every upload of the WR channel, cached in state/youtube.json ({videoId: title}).
    Uses the YouTube Data API (YOUTUBE_API_KEY): the first run lists the whole channel (50 per request),
    later runs stop at the first video already known. Without a key, the cache is used as is."""
    path = STATE / "youtube.json"
    data = load_json(path, {"playlist": None, "videos": {}})
    if not YT_KEY:
        return data["videos"]
    s = requests.Session()
    api = "https://www.googleapis.com/youtube/v3"
    try:
        if not data["playlist"]:
            r = s.get(f"{api}/channels", params={"part": "contentDetails", "forHandle": YT_HANDLE, "key": YT_KEY}, timeout=30)
            r.raise_for_status()
            data["playlist"] = r.json()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        token, added, pages = None, 0, 0
        while True:
            params = {"part": "snippet", "playlistId": data["playlist"], "maxResults": 50, "key": YT_KEY}
            if token:
                params["pageToken"] = token
            r = s.get(f"{api}/playlistItems", params=params, timeout=30)
            r.raise_for_status()
            j = r.json()
            pages += 1
            known = 0
            for it in j.get("items", []):
                vid = it["snippet"].get("resourceId", {}).get("videoId")
                if not vid:
                    continue
                if vid in data["videos"]:
                    known += 1
                else:
                    data["videos"][vid] = it["snippet"].get("title", "")
                    added += 1
            token = j.get("nextPageToken")
            if not token or (known and data.get("complete")):
                break
            time.sleep(0.3)
        if not token:
            data["complete"] = True                 # the whole channel has been listed once
        print(f"YouTube: {added} new videos ({pages} requests, {len(data['videos'])} known).", flush=True)
    except (requests.RequestException, KeyError, IndexError) as e:
        print(f"YouTube: skipped ({e})", flush=True)
    save_json(path, data)
    return data["videos"]


def fmt_ms(ms):
    """26207 -> "26.207", 67980 -> "1:07.980" (how the times appear in video titles)."""
    m, rest = divmod(ms, 60000)
    sec = f"{rest / 1000:06.3f}" if m else f"{rest / 1000:.3f}"
    return f"{m}:{sec}" if m else sec


# videos added by hand: {map uid: {"video": id, "time": WR time in ms, "map": name}}; used only while that time is the WR
MANUAL_VIDEOS = {k: v for k, v in load_json(ROOT / "videos-manual.json", {}).items() if not k.startswith("_")}
WRITE_SNAPSHOT = True     # rebuild.py (no new data) turns this off
_cheated = lambda title: "cheat" in title.lower()
_norm = lambda t: re.sub(r"\s+", " ", re.sub(r"[–—]", "-", t.lower()))


def _title_names(map_name):
    name = _norm(map_name)
    names = {name}
    mm = re.match(r"^(.*?) - 0?(\d+)$", name)          # "fall 2024 - 05" also as "- 5", "#05", "#5"
    if mm:
        base, n = mm.group(1), int(mm.group(2))
        names |= {f"{base} - {n:02d}", f"{base} - {n}", f"{base} #{n:02d}", f"{base} #{n}"}
    mm = re.match(r"^(\D+?) (\d{4})$", name)          # "japan 2026" is "summer 2026 - japan" in the video titles
    if mm:
        names.add(f"{mm.group(2)} - {mm.group(1)}")
    return names


def older_video(videos, map_name):
    """No video of the current WR yet: the video of the newest older WR on this map, as [video id, time ms], or None."""
    names, best = _title_names(map_name), None
    for vid, title in videos.items():
        tl = _norm(title)
        if _cheated(tl) or not any(re.search(re.escape(nm) + r"(?!\d)", tl) for nm in names):
            continue
        tm = re.search(r"(?<![\d:.])(?:(\d+):)?(\d{1,2})\.(\d{3})(?!\d)", tl)
        if tm:
            ms = int(tm.group(1) or 0) * 60000 + int(tm.group(2)) * 1000 + int(tm.group(3))
            if best is None or ms < best[1]:
                best = [vid, ms]
    return best


def match_video(videos, map_name, ms):
    """Video whose title names this map and this exact time, or None."""
    names, t = _title_names(map_name), fmt_ms(ms)
    alts = {t, "0:" + t, "00:" + t} if ":" not in t else {t, "0" + t}
    for vid, title in videos.items():
        tl = _norm(title)
        if not _cheated(tl) and any(re.search(re.escape(nm) + r"(?!\d)", tl) for nm in names) and any(re.search(r"(?<![\d:.])" + re.escape(a) + r"(?!\d)", tl) for a in alts):
            return vid
    return None


REC_DATES = int(os.getenv("REC_DATES", "700"))   # max maps per run whose top-100 record dates are refreshed


def update_record_dates(api, campaigns, map_states, account_ids, mapinfo):
    """When each top-100 time was driven: state/recdates.json.gz = {mapUid: {accountId: [time ms, unix time]}}.
    One request per map covers its whole top 100; a map is asked again only for players whose time changed or
    who are new in its top 100 (~650 requests the first time, then only maps where the top 100 moved)."""
    path = STATE / "recdates.json.gz"
    rec = load_json(path, {})
    asked = 0
    for c in campaigns:
        for m in c["maps"]:
            uid = m["uid"]
            st = map_states.get(uid, {}).get("A")
            map_id = mapinfo.get(uid, {}).get("id")
            if not st or not st.get("e") or not map_id:
                continue
            top = {account_ids[e[0]]: e[2] for e in st["e"] if e[1] <= 100}
            have = rec.setdefault(uid, {})
            for aid in [a for a in have if a not in top]:          # dropped out of the top 100
                del have[aid]
            need = [a for a, sc in top.items() if have.get(a, [None])[0] != sc]
            if not need or asked >= REC_DATES or api.requests >= MAX_REQUESTS - 20:
                continue
            rt = record_times(api, map_id, need)
            asked += 1
            if rt is None:
                print("  record timestamps refused for this account; skipping record dates", flush=True)
                break
            for aid, (tm, ts) in rt.items():
                have[aid] = [tm, ts]
    save_json(path, rec, compress=True)
    print(f"Record dates: refreshed {asked} maps.", flush=True)


def wr_only():
    """ONLY_WR=1: date the current WRs / update the WR history only (one request per map the first time)."""
    campaigns = load_json(STATE / "campaigns.json", None)
    acc = load_json(STATE / "accounts.json.gz", None)
    if not campaigns or not acc:
        raise SystemExit("No saved state: run a normal update first.")
    api, now = Nadeo(), time.time()
    generated = load_json(OUT / "meta.json", {}).get("generated", "")
    mapinfo = map_info(api, [m["uid"] for c in campaigns for m in c["maps"]])
    map_states = {m["uid"]: load_json(MAPS_DIR / f"{m['uid']}.json.gz", {}) for c in campaigns for m in c["maps"]}
    update_wr_history(api, campaigns, map_states, acc["ids"], mapinfo)
    update_record_dates(api, campaigns, map_states, acc["ids"], mapinfo)
    youtube_videos()
    names = load_json(STATE / "names.json.gz", {})
    countries, tmx = zone_countries(None), load_json(STATE / "tmx.json", {})
    tags = load_json(STATE / "clubtags.json.gz", {"tags": {}})["tags"]
    _, wanted = build(campaigns, map_states, acc["ids"], acc["zones"], countries, names, generated, now, mapinfo, tmx, tags)
    names = display_names(wanted)          # names for WR holders that aren't on the site yet
    build(campaigns, map_states, acc["ids"], acc["zones"], countries, names, generated, now, mapinfo, tmx, tags)
    meta = load_json(OUT / "meta.json", {})
    print(f"WR videos matched: {sum(1 for m in meta.get('maps', []) if m.get('yt'))}/{len(meta.get('maps', []))} maps.", flush=True)
    print(f"Done ({api.requests} Nadeo requests).", flush=True)


def tags_only():
    """ONLY_TAGS=1: fetch club tags only (~270 requests the first time), using the saved leaderboards.
    No leaderboard, name, map or TMX requests; "Last updated" keeps the time of the last leaderboard fetch."""
    campaigns = load_json(STATE / "campaigns.json", None)
    acc = load_json(STATE / "accounts.json.gz", None)
    if not campaigns or not acc:
        raise SystemExit("No saved state: run a normal update first.")
    api, now = Nadeo(), time.time()
    generated = load_json(OUT / "meta.json", {}).get("generated", "")
    countries = zone_countries(None)
    mapinfo, tmx = load_json(STATE / "mapinfo.json", {}), load_json(STATE / "tmx.json", {})
    names = load_json(STATE / "names.json.gz", {})
    map_states = {m["uid"]: load_json(MAPS_DIR / f"{m['uid']}.json.gz", {}) for c in campaigns for m in c["maps"]}
    _, wanted = build(campaigns, map_states, acc["ids"], acc["zones"], countries, names, generated, now, mapinfo, tmx)
    tags = club_tags(api, wanted, now)
    print(f"Club tags: {len(tags)} players have one ({api.requests} requests).", flush=True)
    build(campaigns, map_states, acc["ids"], acc["zones"], countries, names, generated, now, mapinfo, tmx, tags)


def main():
    if os.getenv("ONLY_TAGS") == "1":
        return tags_only()
    if os.getenv("ONLY_WR") == "1":
        return wr_only()
    MAPS_DIR.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    api = Nadeo()
    accounts = Accounts()
    now = time.time()

    print("Fetching campaigns …", flush=True)
    campaigns = get_campaigns(api)
    print(f"  {len(campaigns)} campaigns, {sum(len(c['maps']) for c in campaigns)} maps", flush=True)

    jobs = plan(campaigns, now)
    cost = {s: math.ceil((b - a) / 100) for s, (a, b) in SEGMENTS.items()}
    print(f"{len(jobs)} segments due, request budget {MAX_REQUESTS}", flush=True)
    done = 0
    try:
        for m, seg in jobs:
            if api.requests + cost[seg] > MAX_REQUESTS:
                print("Request budget reached, the rest continues next run.", flush=True)
                break
            path = MAPS_DIR / f"{m['uid']}.json.gz"
            st = load_json(path, {})
            st[seg] = {"t": now, "e": fetch_segment(api, accounts, m["uid"], seg)}
            save_json(path, st, compress=True)
            done += 1
            if done % 25 == 0:
                print(f"  {done}/{len(jobs)} segments, {api.requests} requests", flush=True)
                accounts.save()
    finally:
        accounts.save()
    print(f"Fetched {done} segments with {api.requests} requests.", flush=True)

    countries = zone_countries(api)
    mapinfo = map_info(api, [m["uid"] for c in campaigns for m in c["maps"]])
    tmx = tmx_info([m["uid"] for c in campaigns for m in c["maps"]])
    map_states = {m["uid"]: load_json(MAPS_DIR / f"{m['uid']}.json.gz", {}) for c in campaigns for m in c["maps"]}

    update_wr_history(api, campaigns, map_states, accounts.ids, mapinfo)
    update_record_dates(api, campaigns, map_states, accounts.ids, mapinfo)
    youtube_videos()
    names = load_json(STATE / "names.json.gz", {})
    _, wanted = build(campaigns, map_states, accounts.ids, accounts.zones, countries, names, "", now, mapinfo, tmx)
    names = display_names(wanted)
    tags = club_tags(api, wanted, now)
    generated = datetime.now(timezone.utc).isoformat(timespec="minutes")
    meta, _ = build(campaigns, map_states, accounts.ids, accounts.zones, countries, names, generated, now, mapinfo, tmx, tags)
    print(f"Done: {meta['players']} players with points, {len(meta['countries'])} countries.", flush=True)


if __name__ == "__main__":
    main()

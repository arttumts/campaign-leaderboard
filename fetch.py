#!/usr/bin/env python3
"""
Trackmania 2020 – virallisten kampanjoiden kokonaispisteet (avoin / Personal_Best-leaderboard).

Hakee jokaisen virallisen kampanjaradan top N -sijoitukset (oletus 1000), laskee niistä
pisteet Nadeon porrastetulla kaavalla ja kirjoittaa sivun käyttämän data/data.json-tiedoston.

Ratakohtaiset tulokset tallennetaan välimuistiin (cache/maps/), joten:
  * nykyisen kampanjan radat haetaan joka ajolla
  * vanhat radat haetaan uudelleen vain, jos välimuisti on vanhempi kuin OLD_MAP_MAX_AGE_DAYS

Ympäristömuuttujat (GitHub Actionsissa Secrets):
  NADEO_LOGIN, NADEO_PASSWORD     Dedicated server -tunnus (suositus)  TAI
  UBI_EMAIL, UBI_PASSWORD         Ubisoft-tunnus
  NADEO_USER_AGENT                Esim. "tm-pisteet / sinun@email.fi"  (Nadeo vaatii yhteystiedon)
  TM_OAUTH_ID, TM_OAUTH_SECRET    (valinnainen) api.trackmania.com -sovellus pelaajanimiä varten
  TOP_N                           montako sijoitusta per rata (oletus 1000, max 10000)
  OLD_MAP_MAX_AGE_DAYS            vanhojen ratojen päivitysväli päivinä (oletus 30)
  REQUEST_DELAY                   tauko pyyntöjen välissä sekunteina (oletus 0.4)
  MAX_MAPS_PER_RUN                (valinnainen) rajoita montako rataa haetaan yhdellä ajolla
"""

import base64
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "cache"
MAP_CACHE = CACHE / "maps"
OUT = ROOT / "data" / "data.json"

TOP_N = min(int(os.getenv("TOP_N", "1000")), 10000)
OLD_MAP_MAX_AGE_DAYS = float(os.getenv("OLD_MAP_MAX_AGE_DAYS", "30"))
REQUEST_DELAY = float(os.getenv("REQUEST_DELAY", "0.4"))
MAX_MAPS_PER_RUN = int(os.getenv("MAX_MAPS_PER_RUN", "0")) or None
USER_AGENT = os.getenv("NADEO_USER_AGENT", "tm-campaign-points (set NADEO_USER_AGENT with contact info)")
PLAYERS_IN_OUTPUT = int(os.getenv("PLAYERS_IN_OUTPUT", "10000"))

CORE = "https://prod.trackmania.core.nadeo.online"
LIVE = "https://live-services.trackmania.nadeo.live"
UBI_APP_ID = "86263886-327a-4328-ac69-527f0d20a237"


# --------------------------------------------------------------------------- pisteet
def map_points(position: int) -> float:
    """Nadeon porrastettu kaava: top1 = 40 000, top10 = 4 000, top100 = 2 000,
    top1000 = 1 000, top10000 = 500 … ja lineaarinen väli porrasten sisällä.
    Sijat 1–10: 40 000 / sija. Muuten: base = 4000 / 2^(tier-1),
    pisteet = base * (1 + (10^tier - sija) / (9 * 10^(tier-1))), tier = ceil(log10(sija)).
    Muuta tätä funktiota, jos haluat käyttää omaa kaavaasi."""
    if position < 1:
        return 0.0
    if position <= 10:
        return 40000 / position
    tier = math.ceil(math.log10(position))
    base = 4000 / 2 ** (tier - 1)
    return base * (1 + (10 ** tier - position) / (9 * 10 ** (tier - 1)))


# --------------------------------------------------------------------------- auth
class Nadeo:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = USER_AGENT
        self.tokens = {}
        self.ubi_ticket = None

    def _ubi_ticket(self):
        email, pw = os.environ["UBI_EMAIL"], os.environ["UBI_PASSWORD"]
        r = self.s.post(
            "https://public-ubiservices.ubi.com/v3/profiles/sessions",
            headers={
                "Content-Type": "application/json",
                "Ubi-AppId": UBI_APP_ID,
                "Authorization": "Basic " + base64.b64encode(f"{email}:{pw}".encode()).decode(),
            },
            json={},
        )
        r.raise_for_status()
        return r.json()["ticket"]

    def token(self, audience: str, force=False) -> str:
        if not force and audience in self.tokens:
            return self.tokens[audience]
        if os.getenv("NADEO_LOGIN"):
            login, pw = os.environ["NADEO_LOGIN"], os.environ["NADEO_PASSWORD"]
            r = self.s.post(
                f"{CORE}/v2/authentication/token/basic",
                headers={"Authorization": "Basic " + base64.b64encode(f"{login}:{pw}".encode()).decode()},
                json={"audience": audience},
            )
        elif os.getenv("UBI_EMAIL"):
            if self.ubi_ticket is None or force:
                self.ubi_ticket = self._ubi_ticket()
            r = self.s.post(
                f"{CORE}/v2/authentication/token/ubiservices",
                headers={"Authorization": f"ubi_v1 t={self.ubi_ticket}"},
                json={"audience": audience},
            )
        else:
            sys.exit("Set NADEO_LOGIN/NADEO_PASSWORD or UBI_EMAIL/UBI_PASSWORD.")
        r.raise_for_status()
        self.tokens[audience] = r.json()["accessToken"]
        return self.tokens[audience]

    def get(self, url, audience="NadeoLiveServices", params=None):
        for attempt in range(5):
            r = self.s.get(url, params=params,
                           headers={"Authorization": f"nadeo_v1 t={self.token(audience)}"})
            if r.status_code == 401:
                self.token(audience, force=True)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                wait = 5 * (attempt + 1)
                print(f"  {r.status_code}, waiting {wait}s …")
                time.sleep(wait)
                continue
            r.raise_for_status()
            time.sleep(REQUEST_DELAY)
            return r.json()
        r.raise_for_status()


# --------------------------------------------------------------------------- data
def strip_format(name: str) -> str:
    return re.sub(r"\$([0-9a-fA-F]{3}|[lh]\[[^\]]*\]|.)", "", name or "").strip()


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
        out.append({
            "id": c.get("id"),
            "seasonUid": c.get("seasonUid"),
            "name": name,
            "start": c.get("startTimestamp"),
            "end": c.get("endTimestamp"),
            "maps": [{"uid": m["mapUid"], "name": f"{name} - {m['position'] + 1:02d}"} for m in maps],
        })
    out.sort(key=lambda c: c["start"] or 0)
    return out


def fetch_map_top(api: Nadeo, uid: str):
    entries = []
    for offset in range(0, TOP_N, 100):
        data = api.get(
            f"{LIVE}/api/token/leaderboard/group/Personal_Best/map/{uid}/top",
            params={"onlyWorld": "true", "length": 100, "offset": offset},
        )
        tops = (data.get("tops") or [{}])[0].get("top", [])
        entries += [{"a": t["accountId"], "p": t["position"], "s": t["score"], "z": t.get("zoneId")}
                    for t in tops]
        if len(tops) < 100:
            break
    return entries


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def zone_countries(api: Nadeo):
    """zoneId -> maan nimi (World > maanosa > maa > alue)."""
    cache = CACHE / "zones.json"
    zones = load_json(cache, None)
    if zones is None:
        zones = api.get(f"{CORE}/zones/", audience="NadeoServices")
        cache.write_text(json.dumps(zones), encoding="utf-8")
    by_id = {z["zoneId"]: z for z in zones}
    result = {}
    for zid in by_id:
        chain, cur = [], by_id.get(zid)
        while cur:
            chain.append(cur["name"])
            cur = by_id.get(cur.get("parentId"))
        chain.reverse()
        result[zid] = chain[2] if len(chain) > 2 else (chain[-1] if chain else "")
    return result


def display_names(account_ids):
    cache_path = CACHE / "names.json"
    names = load_json(cache_path, {})
    cid, secret = os.getenv("TM_OAUTH_ID"), os.getenv("TM_OAUTH_SECRET")
    missing = [a for a in account_ids if a not in names]
    if missing and cid and secret:
        s = requests.Session()
        s.headers["User-Agent"] = USER_AGENT
        r = s.post("https://api.trackmania.com/api/access_token",
                   data={"grant_type": "client_credentials", "client_id": cid, "client_secret": secret})
        r.raise_for_status()
        s.headers["Authorization"] = "Bearer " + r.json()["access_token"]
        print(f"Fetching {len(missing)} display names …")
        for i in range(0, len(missing), 50):
            chunk = missing[i:i + 50]
            r = s.get("https://api.trackmania.com/api/display-names",
                      params=[("accountId[]", a) for a in chunk])
            if r.ok and isinstance(r.json(), dict):
                names.update(r.json())
            time.sleep(REQUEST_DELAY)
        cache_path.write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")
    return names


# --------------------------------------------------------------------------- koonti
def build(campaigns, map_tops, countries, names, generated):
    players = {}
    maps_out = []
    camp_index = {}
    for ci, c in enumerate(campaigns):
        for m in c["maps"]:
            camp_index[m["uid"]] = ci

    n_camp = len(campaigns)
    for c in campaigns:
        for m in c["maps"]:
            top = map_tops.get(m["uid"], [])
            ci = camp_index[m["uid"]]
            wr = top[0] if top else None
            maps_out.append({
                "uid": m["uid"], "name": m["name"], "c": ci, "n": len(top),
                "wr": wr["a"] if wr else None, "wrTime": wr["s"] if wr else None,
            })
            for e in top:
                p = players.get(e["a"])
                if p is None:
                    p = players[e["a"]] = {
                        "id": e["a"], "zone": e.get("z"), "total": 0.0,
                        "camp": [0.0] * n_camp, "maps": 0, "wr": 0, "t10": 0, "t100": 0, "best": 10 ** 9,
                    }
                pts = map_points(e["p"])
                p["total"] += pts
                p["camp"][ci] += pts
                p["maps"] += 1
                p["wr"] += e["p"] == 1
                p["t10"] += e["p"] <= 10
                p["t100"] += e["p"] <= 100
                p["best"] = min(p["best"], e["p"])

    ranked = sorted(players.values(), key=lambda p: -p["total"])
    out_players = []
    for rank, p in enumerate(ranked[:PLAYERS_IN_OUTPUT], 1):
        out_players.append({
            "r": rank, "id": p["id"], "name": names.get(p["id"]) or p["id"][:8],
            "country": countries.get(p["zone"], ""),
            "total": round(p["total"]), "camp": [round(x) for x in p["camp"]],
            "maps": p["maps"], "wr": p["wr"], "t10": p["t10"], "t100": p["t100"], "best": p["best"],
        })

    id_to_name = {p["id"]: p["name"] for p in out_players}
    for m in maps_out:
        if m["wr"]:
            m["wrName"] = id_to_name.get(m["wr"]) or names.get(m["wr"]) or m["wr"][:8]

    return {
        "generated": generated,
        "topN": TOP_N,
        "totalPlayers": len(players),
        "campaigns": [{"name": c["name"], "start": c["start"], "end": c["end"], "maps": len(c["maps"])}
                      for c in campaigns],
        "maps": maps_out,
        "players": out_players,
    }


def main():
    MAP_CACHE.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    api = Nadeo()

    print("Fetching campaigns …")
    campaigns = get_campaigns(api)
    print(f"  {len(campaigns)} campaigns, {sum(len(c['maps']) for c in campaigns)} maps")
    now = time.time()
    current = max(campaigns, key=lambda c: c["start"] or 0)

    # Päivitettävät radat: nykyinen kampanja aina, vanhat vain jos välimuisti on vanha.
    todo = []
    for c in campaigns:
        for m in c["maps"]:
            f = MAP_CACHE / f"{m['uid']}.json"
            cached = load_json(f, None)
            age_days = (now - cached["fetched"]) / 86400 if cached else 1e9
            if c is current or age_days > OLD_MAP_MAX_AGE_DAYS:
                todo.append((age_days, m, f))
    todo.sort(key=lambda t: -t[0])  # vanhin välimuisti ensin
    if MAX_MAPS_PER_RUN:
        todo = todo[:MAX_MAPS_PER_RUN]

    print(f"Updating {len(todo)} maps (top {TOP_N}) …")
    for i, (_, m, f) in enumerate(todo, 1):
        print(f"  [{i}/{len(todo)}] {m['name']}")
        top = fetch_map_top(api, m["uid"])
        f.write_text(json.dumps({"fetched": now, "top": top}), encoding="utf-8")

    map_tops = {}
    for c in campaigns:
        for m in c["maps"]:
            cached = load_json(MAP_CACHE / f"{m['uid']}.json", None)
            if cached:
                map_tops[m["uid"]] = cached["top"][:TOP_N]

    print("Fetching countries …")
    countries = zone_countries(api)

    ids = set()
    for top in map_tops.values():
        ids.update(e["a"] for e in top)
    # nimet vain listalle päätyville + WR-haltijoille
    prelim = build(campaigns, map_tops, countries, {}, "")
    wanted = [p["id"] for p in prelim["players"]] + [m["wr"] for m in prelim["maps"] if m["wr"]]
    names = display_names(list(dict.fromkeys(wanted)))

    data = build(campaigns, map_tops, countries, names, datetime.now(timezone.utc).isoformat(timespec="minutes"))
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Done: {OUT} – {data['totalPlayers']} players, {len(data['players'])} listed")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Trackmania 2020 – live all-time points for every official campaign (open / Personal_Best leaderboard).

Every map's top DEPTH is split into segments refreshed at different rates (points and completion count the top 1000):

  A  ranks 1–100        every map, every run (daily)            1 request per map
  B  ranks 101–1000     every map weekly,                        9 requests per map
                        the current campaign every night, and a new one
                        from an hour after its start (NEW_B_DAYS)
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
import functools
import gzip
import json
import math
import os
import re
import sys
import time
import unicodedata
import zlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import requests

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state"
MAPS_DIR = STATE / "maps"
FROZEN_DIR = STATE / "frozen"     # season-end (frozen) leaderboards of ended seasonal campaigns, one file per map
OUT = ROOT / "data"

MAX_REQUESTS = int(os.getenv("MAX_REQUESTS", "12000"))
REQUEST_DELAY = float(os.getenv("REQUEST_DELAY", "1.5"))
B_DAYS = float(os.getenv("B_DAYS", "7"))
C_DAYS = float(os.getenv("C_DAYS", "90"))
DEPTH = min(int(os.getenv("DEPTH", "1000")), 10000)
SCORE_DEPTH = 1000              # ranks that count for points and completion; ranks below it (up to DEPTH) are fetched
                                # only to show a player's rank and time on the maps where they're outside the top 1000
F_PER_RUN = int(os.getenv("F_PER_RUN", "60"))   # most maps whose frozen season-end ranks 1-10,000 are fetched in one nightly run (100 requests each)
FROZEN_DEPTH = 10000
C_WAIT_DAYS = 21      # a campaign ending within this many days gets its ranks 1001-DEPTH only after it has ended
C_PER_RUN = int(os.getenv("C_PER_RUN", "90"))   # most maps whose ranks 1001-DEPTH are fetched in one run (90 requests each)
NAME_REQUESTS = int(os.getenv("NAME_REQUESTS", "1000"))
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
    """Nadeo's campaign points per map: rank 1 = 40 000, 10 = 4 000, 100 = 2 000, 1000 = 1 000, 10 000 = 500.
    Ranks 1–10: 40 000 / rank. Otherwise, with tier = ceil(log10(rank)) (2 for ranks 11-100, 3 for 101-1000, ...):
    points = 4000 * 5^(tier-1) / rank + 3600 / 2^(tier-1), i.e. 20000/rank + 1800, 100000/rank + 900, 500000/rank + 450 ...
    (the community formula by zanaptak, as used by geri43's Season Point Calculator; checked against the in-game
    campaign leaderboard in Dec 2026)."""
    if position < 1:
        return 0.0
    if position <= 10:
        return 40000 / position
    tier = math.ceil(math.log10(position))
    return 4000 * 5 ** (tier - 1) / position + 3600 / 2 ** (tier - 1)


# --------------------------------------------------------------------------- Nadeo client
class Nadeo:
    def __init__(self):
        if not USER_AGENT:
            sys.exit("Set NADEO_USER_AGENT (project / contact), Nadeo requires it.")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = USER_AGENT
        self.s.request = functools.partial(self.s.request, timeout=60)      # without a limit a dead connection would hang the run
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

    def get(self, url, audience="NadeoLiveServices", params=None, reauth=True, body=None):
        r = None
        for attempt in range(6):
            try:
                h = {"Authorization": f"nadeo_v1 t={self.token(audience)}"}
                self.requests += 1
                r = (self.s.post(url, params=params, json=body, headers=h) if body is not None
                     else self.s.get(url, params=params, headers=h))
            except (requests.ConnectionError, requests.Timeout) as e:
                if attempt == 5:
                    raise
                print(f"  {type(e).__name__}, trying again in {30 * (attempt + 1)}s …", flush=True)
                time.sleep(30 * (attempt + 1))
                continue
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
# saved files that can't be fetched again (or only at a great cost): a damaged one stops the run, so an empty one never replaces it
KEEP = {"accounts.json.gz", "wrhist.json", "recdates.json.gz", "recdates2.json.gz", "names.json.gz"}


def load_json(path, default):
    try:
        if str(path).endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8") as f:
                return json.load(f)
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, EOFError, ValueError, zlib.error) as e:
        if Path(path).name in KEEP:
            sys.exit(f"{path} is damaged ({type(e).__name__}); stopping before anything is overwritten.")
        return default


def save_json(path, data, compress=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if not path.is_relative_to(STATE):
        path.write_text(text, encoding="utf-8")
        return
    tmp = path.with_name(path.name + ".tmp")          # a run stopped in the middle leaves the old file as it was
    if compress:
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            f.write(text)
    else:
        tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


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
        out.append({"name": name, "start": c.get("startTimestamp"), "end": c.get("endTimestamp"), "id": c.get("id"),
                    "season": c.get("seasonUid") or c.get("leaderboardGroupUid"),
                    "maps": [{"uid": m["mapUid"], "name": f"{name} - {m['position'] + 1:02d}"} for m in maps]})
    # one listed before its start would become the "current" campaign with empty leaderboards
    out = [c for c in out if (c["start"] or 0) <= time.time()]
    out.sort(key=lambda c: c["start"] or 0)
    if not out:
        sys.exit("Nadeo answered without any campaigns; stopping, the saved data stays as it is.")
    save_json(STATE / "campaigns.json", out)
    return out


# Other official Nadeo campaigns, each shown as its own separate set on the site (own points, ranking and pages):
# the alt-car Discovery campaigns (club "UBISOFT NADEO"), the Learn campaign (Update 2027, December 2026: its own
# campaign type in live-services, taken with "live": [(path, name)]) and the Training maps (Nadeo-made, 2021).
EXTRA_SETS = {
    "discovery": {"title": "Discovery", "club": [(150, 55779, "Snow Discovery"), (150, 61394, "Rally Discovery"),
                                                 (150, 68071, "Desert Discovery")]},
    "learn": {"title": "Learn", "start": 1797350400, "live": [("/api/token/campaign/learn", "Learn")]},   # out 15 Dec 2026, 18:00 Finnish time (Nadeo's own start says 1 Dec)
    "training": {"title": "Training", "start": 1593561600, "uids": [         # with the game, 1 July 2020
        "olsKnq_qAghcVAnEkoeUnVHFZei", "btmbJWADQOS20ginP9DJ0i8sh3f", "lNP8O0sqatiHqecUXrhH65rpQ8a", "ga3zTKvSo7yJca60Ry_Z003L031",
        "xSOA3Fs8k3bGNHFQhwskyAjN3Nh", "LcBa4OZLeElnJksgbBEpQggitsh", "vTqUpE1iiXupNABp5Mfx0YOf33j", "OeJCW8sHENIcYscK8o5zVHAxADd",
        "us4gaCDQSxmjVMtp5nYfReezTqh", "DyNBxhQ6006991FwvVOaBX9Gcv1", "PhJGvGjkCaw299rBhVsEhNJKX1", "AJFJd6yABuSMfgJGc8UpWRwUVa0",
        "Nw8BZ8CtZZcFO547WnqdPzp8ydi", "eOA1X_xnvKbdDSuyymweOZzSrQ3", "0hI2P3y8sENgIkruI_X7s3efES", "RlZ2HVhAwN5nD7I1lLciKhPsbb7",
        "EnMnBg3D4Uvb5bz8VLod73z6n47", "TVUF91YlnL78BFJwG5ADkNlymqe", "SsCdL6nGC__n8UrYnsX8xaqnjCh", "Yakz8xDlVWDfVCfXxW2_paCaHil",
        "f1tlOzXvdELVhwrhPpoJDsg9xs8", "OHRxJCE_cKxEGOGmhF9z6Hf0YZb", "qQEgNKxDhXtTsxWYRW0V4pvpER7", "1rwAkLrbqhN47zCsVvJJFJimlcf",
        "TkyKsOEG7gHqVqjjc3A1Qj5rPgi"]},
}


def get_extra_sets(api):
    """{set key: campaigns (same shape as get_campaigns)}. Club campaigns are asked once and then kept in the state."""
    path = STATE / "extra_sets.json"
    saved = load_json(path, {})
    out = {}
    for key, spec in EXTRA_SETS.items():
        camps = []
        if "uids" in spec:
            camps.append({"name": spec["title"], "start": spec.get("start", 0), "end": 0,
                          "maps": [{"uid": u, "name": f"{spec['title']} - {i + 1:02d}"} for i, u in enumerate(spec["uids"])]})
        for lpath, name in spec.get("live", []):          # a campaign of its own type (e.g. Learn): asked every run, it may grow
            old = next((c for c in saved.get(key, []) if c.get("name") == name), None)
            try:
                c = api.get(f"{LIVE}{lpath}", params={"offset": 0, "length": 1})["campaignList"][0]
                maps = sorted(c.get("playlist", []), key=lambda m: m["position"])
                camps.append({"id": c["id"], "name": name, "start": spec.get("start") or c.get("startTimestamp") or c.get("publicationTimestamp") or 0, "end": 0,
                              "maps": [{"uid": m["mapUid"], "name": f"{name} - {m['position'] + 1:02d}"} for m in maps]})
            except Exception as e:
                print(f"  could not read {name}: {e}", flush=True)
                if old:
                    camps.append(old)
        for club, cid, name in spec.get("club", []):
            old = next((c for c in saved.get(key, []) if c.get("id") == cid), None)
            if old and old["maps"]:
                camps.append(old)
                continue
            try:
                c = api.get(f"{LIVE}/api/token/club/{club}/campaign/{cid}")["campaign"]
                maps = sorted(c.get("playlist", []), key=lambda m: m["position"])
                camps.append({"id": cid, "name": name, "start": c.get("startTimestamp") or c.get("publicationTimestamp") or 0, "end": 0,
                              "maps": [{"uid": m["mapUid"], "name": f"{name} - {m['position'] + 1:02d}"} for m in maps]})
            except Exception as e:                       # keep going; the set fills in on a later run
                print(f"  could not read {name}: {e}", flush=True)
                if old:
                    camps.append(old)
        out[key] = camps
    save_json(path, out)
    return out


def all_sets(campaigns, extra):
    """[(output folder, campaigns)]: the seasonal campaigns in data/, each extra set in data/x/<key>/."""
    return [(OUT, campaigns)] + [(OUT / "x" / k, cs) for k, cs in extra.items() if cs]


# --------------------------------------------------------------------------- players below every top 1000
# Players with ranks 1001-10,000 only (no points, not on the leaderboards) are found by the top bar search and have a small
# profile. There are far more of them than ranked players, so their data is split into small files (seasonal set only):
#   data/dn/<2 letters>.json  search: [name, country, short id] of the names with a word starting with those letters
#   data/dp/<n>.json          profiles: {short id: [name, country, rest of the id, [map, rank, time, map, rank, time, ...]]},
#                             n = the first 10 bits of the account id
LEET = str.maketrans("0123456789l", "oizeas6tbgi")      # look-alike digits as letters, as in the site's gsFold


def fold_name(name):
    """A name as the site's search compares it (gsFold in index.html, its second form): keep the two the same."""
    t = unicodedata.normalize("NFKD", name.lower())
    for a, b in (("ø", "o"), ("æ", "ae"), ("ß", "ss"), ("ł", "l"), ("@", "a"), ("$", "s"), ("!", "i")):
        t = t.replace(a, b)
    return "".join(ch for ch in t if unicodedata.category(ch)[0] in "LN").translate(LEET)


def name_keys(name):
    """The dn/ files a name goes in: by its start and by the start of each later word ("AR_Mudda": ar, mu)."""
    starts = [0] + [m.start() for m in re.finditer(r"(?<=[\W_])[^\W_]|(?<=[a-z])[A-Z]|(?<=[A-Za-z])(?=\d)\d", name)][:4]
    keys = set()
    for s in starts:
        k = fold_name(name[s:])
        if s and k == "tm":          # the common "TM" ending would put tens of thousands of names in one file
            continue
        k = k[:2]
        if len(k) == 2:
            keys.add("".join(ch if "a" <= ch <= "z" or ch == "6" else "_" for ch in k))
    return keys


def deep_players(campaigns, map_states):
    """{account index: [map, rank, time, ...]} of the players with ranks below SCORE_DEPTH only, best rank first."""
    ranked, times, best, mi = set(), {}, {}, 0
    for c in campaigns:
        for m in c["maps"]:
            for i, p, t in merged_entries(map_states.get(m["uid"], {})):
                if p <= SCORE_DEPTH:
                    ranked.add(i)
                else:
                    times.setdefault(i, []).extend((mi, p, t))
                    best[i] = min(best.get(i, p), p)
            mi += 1
    return {i: times[i] for i in sorted((i for i in times if i not in ranked), key=lambda i: (best[i], -len(times[i])))}


def build_deep(campaigns, map_states, account_ids, account_zones, countries, names, out=OUT):
    for d in ("dn", "dp"):
        (out / d).mkdir(parents=True, exist_ok=True)
        for old in (out / d).glob("*.json"):
            old.unlink()
    search, prof, n = {}, {}, 0
    for i, ts in deep_players(campaigns, map_states).items():
        aid = account_ids[i]
        name = names.get(aid)
        if not name:                 # its display name hasn't been fetched yet
            continue
        n += 1
        h, code = aid.replace("-", ""), countries.get(account_zones[i], ("", ""))[1] if account_zones[i] else ""
        for k in name_keys(name):
            search.setdefault(k, []).append([name, code, h[:10]])
        prof.setdefault(int(h[:3], 16) >> 2, {})[h[:10]] = [name, code, h[10:], ts]
    for k, v in search.items():
        save_json(out / "dn" / f"{k}.json", v)
    for k, v in prof.items():
        save_json(out / "dp" / f"{k}.json", v)
    big = max(search.items(), key=lambda x: len(x[1]), default=("-", []))
    print(f"Players below the top {SCORE_DEPTH}: {n:,} with a name, {len(search)} search files (largest {big[0]}: {len(big[1]):,}), {len(prof)} profile files", flush=True)


def build_far_ranks(campaigns, map_states, account_ids, out=OUT):
    """rk/<n>.json: every rank (1-DEPTH) of the players below the world list, as {short id: [map, rank, ...]}, for the points
    calculator. The players in top.json have theirs in top-pos.json and pd/."""
    (out / "rk").mkdir(parents=True, exist_ok=True)
    for old in (out / "rk").glob("*.json"):
        old.unlink()
    far = {x[2] for x in load_json(out / "players.json", [])}
    short, files, mi = [a.replace("-", "")[:10] for a in account_ids], {}, 0
    for c in campaigns:
        for m in c["maps"]:
            for i, p, _ in merged_entries(map_states.get(m["uid"], {})):
                h = short[i]
                if h in far:
                    files.setdefault(int(h[:3], 16) >> 6, {}).setdefault(h, []).extend((mi, p))
            mi += 1
    for k, v in files.items():
        save_json(out / "rk" / f"{k}.json", v)


# --------------------------------------------------------------------------- the profile's "Most points to gain"
GAIN_RANKS = [*range(1, 11), 12, 14, 16, 18, 20, 25, 30, 35, 40, 50, 60, 70, 80, 90, 100, 125, 150, 175, 200, 250, 300, 400, 500, 600, 700, 800, 900, 1000]
GAIN_ROWS = 20            # maps per player
GAIN_CUT = 0.15           # a small improvement = at most this share of the player's gap to the WR (the gap counts as 50 ms at least)
GAIN_MIN = 50             # points


def points_to_gain(map_entries, deep_entries, shown_ix, n_acc):
    """Per player (in the order of shown_ix) the maps where a small improvement gives the most points, best first:
    [[map, rank, time ms, rank to reach, time needed ms], ...]. Points as on the site: ranks below SCORE_DEPTH have none.
    For each map the best target rank is the one with the most points for the improvement it takes, as a share of the
    player's gap to the WR (so it suits every level)."""
    slot = np.full(n_acc, -1, np.int64)
    slot[shown_ix] = np.arange(len(shown_ix))
    value = lambda p: map_points(int(p)) if p <= SCORE_DEPTH else 0.0
    worth = np.array([value(p) for p in range(1, DEPTH + 2)])             # by rank - 1
    rows = []
    for mi, me in enumerate(map_entries):
        if me is None:
            continue
        o = np.argsort(me[1], kind="stable")
        pos, score = me[1][o], me[2][o]
        cand = np.array([q for q in GAIN_RANKS if q <= min(pos[-1], SCORE_DEPTH)])
        if not len(cand):
            continue
        need = score[np.searchsorted(pos, cand)] - 1                       # a time that beats the one now at that rank
        ix, p, t = me
        deep = deep_entries[mi]
        if deep:
            d = np.array([e[:3] for e in deep], np.int64)
            ix, p, t = np.concatenate([ix, d[:, 0]]), np.concatenate([p, d[:, 1]]), np.concatenate([t, d[:, 2]])
        keep = slot[ix] >= 0
        ix, p, t = ix[keep], p[keep], t[keep]
        gap = np.maximum(t - score[0], 50).astype(float)[:, None]
        cut = np.maximum(t[:, None] - need[None, :], 1)
        gain = worth[cand - 1][None, :] - worth[np.minimum(p, DEPTH + 1) - 1][:, None]
        val = np.where((cand[None, :] < p[:, None]) & (cut <= GAIN_CUT * gap) & (gain >= GAIN_MIN), gain / (cut / gap + 0.05), 0)
        best = val.argmax(axis=1)
        top = val[np.arange(len(p)), best]
        ok = top > 0
        rows.append(np.column_stack([slot[ix[ok]], np.full(int(ok.sum()), mi), p[ok], t[ok], cand[best[ok]],
                                     np.minimum(need[best[ok]], t[ok] - 1), top[ok]]))
    out = [[] for _ in shown_ix]
    if rows:
        a = np.concatenate(rows)
        a = a[np.lexsort((-a[:, 6], a[:, 0]))]
        for r in a:
            l = out[int(r[0])]
            if len(l) < GAIN_ROWS:
                l.append([int(x) for x in r[1:6]])
    return out


# --------------------------------------------------------------------------- rank and points history
# It starts with 2027 (the owner's choice); earlier years aren't shown.
HISTORY_START = os.getenv("HISTORY_START", "2027-01-01")
HISTORY_DAY0 = int(datetime.fromisoformat(HISTORY_START + "T00:00:00+00:00").timestamp()) // 86400      # days since 1970, UTC
HISTORY_ROWS = 12000      # players a day (more than TOP_ROWS, so a newcomer to the list has a past)
HISTORY_DAILY = 90        # every day is kept this long, after that one a week (Mondays) and the first


def update_history(now, order, total):
    """state/history.npz: for each UTC day the accounts of the world list in order (i<day>) and their points (p<day>).
    A later run of the same day replaces it."""
    path, day = STATE / "history.npz", int(now // 86400)
    hist = {}
    if path.exists():
        with np.load(path) as z:
            hist = {k: z[k] for k in z.files}
    if WRITE_SNAPSHOT and day >= HISTORY_DAY0:
        ix = order[:HISTORY_ROWS]
        hist[f"i{day}"], hist[f"p{day}"] = ix.astype(np.uint32), np.round(total[ix]).astype(np.uint32)
        days = {int(k[1:]) for k in hist}
        for d in days:
            if day - d > HISTORY_DAILY and d % 7 != 4 and d != min(days):          # day 4 after 1970-01-01 was a Monday
                del hist[f"i{d}"], hist[f"p{d}"]
        tmp = path.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, **hist)
        tmp.replace(path)
    return hist


def build_history(out, hist, shown_ix, n_acc):
    """hs/<n>.json, PH_ROWS players a file like ph/: d = the days (since 1970), r and p = per player the rank and points on
    each (0 = not on the list). Returns the first day, or None."""
    (out / "hs").mkdir(parents=True, exist_ok=True)
    for old in (out / "hs").glob("*.json"):
        old.unlink()
    days = sorted(int(k[1:]) for k in hist if k[0] == "i")
    if not days:
        return None
    rank, pts = np.zeros((len(shown_ix), len(days)), np.int64), np.zeros((len(shown_ix), len(days)), np.int64)
    for j, d in enumerate(days):
        ix, r, v = hist[f"i{d}"].astype(np.int64), np.zeros(n_acc, np.int64), np.zeros(n_acc, np.int64)
        r[ix], v[ix] = np.arange(1, len(ix) + 1), hist[f"p{d}"]
        rank[:, j], pts[:, j] = r[shown_ix], v[shown_ix]
    for k in range(0, len(shown_ix), PH_ROWS):
        part = slice(k, k + PH_ROWS)
        save_json(out / "hs" / f"{k // PH_ROWS}.json", {
            "d": days, "r": rank[part].tolist(), "p": pts[part].tolist()})
    return days[0]


MONTH = 30                # days in the front page's "This month"


def recap(days, now, wrhist, map_uids, maps_delta, gained, world_rank, who):
    """The front page's "This week" / "This month", from the last days: the new WRs (their number, the newest as [map, name], the players
    with the most), the WR beaten by the least ("close") and the one that had stood the longest ("old"), both as [map, player's name,
    country, id, time, ms it was beaten by, seconds it had stood, whose it was], and the players with the most points gained and the most
    new maps in the top 1000 as [name, country, id, number] (None until that's known). None without any new WRs."""
    start, wrs, by_wr, beaten = now - days * 86400, [], {}, []
    for mi, uid in enumerate(map_uids):
        evs = wrhist.get(uid) or []
        evs = [e for k, e in enumerate(evs) if not any(x[2] >= e[2] for x in evs[k + 1:])]      # a WR followed by a slower one was taken off the leaderboard
        for k, ev in enumerate(evs):
            kind = ev[3] if len(ev) > 3 else 0
            if ev[0] < start or kind not in (0, 3, 4):
                continue
            wrs.append((ev[0], mi, ev[1]))
            by_wr[ev[1]] = by_wr.get(ev[1], 0) + 1
            was = evs[k - 1] if k else None
            if was and was[2] > ev[2]:
                known = (was[3] if len(was) > 3 else 0) != 1                    # 1: the date of the one it beat isn't known
                beaten.append((mi, ev[1], ev[2], was[2] - ev[2], ev[0] - was[0] if known else 0, was[1], ev[0]))
    if not wrs:
        return None
    wrs.sort(reverse=True)
    show = lambda x: None if x is None else [x[0], *who(x[1]), *x[2:5], who(x[5])[0]]
    # of equally close ones the newest that beat another player
    close = min(beaten, key=lambda x: (x[3], x[1] == x[5], -x[6]), default=None)
    old = max((x for x in beaten if x[4]), key=lambda x: x[4], default=None)
    def most(delta):
        if delta is None:
            return None
        i = min(np.nonzero((delta > 0) & (world_rank > 0))[0].tolist(), key=lambda i: (-int(delta[i]), int(world_rank[i])), default=None)
        return None if i is None else [*who(i), int(delta[i])]
    return {"wr": len(wrs), "wrs": [[mi, who(aid)[0]] for _, mi, aid in wrs[:8]],
            "wrTop": [[*who(a), n] for a, n in sorted(by_wr.items(), key=lambda x: -x[1])[:8]],
            "close": show(close), "old": show(old), "gain": most(gained), "up": most(maps_delta)}


def period_changes(now, maps, total, account_ids, week_hist):
    """Changes per player: maps in the top 1000 over MONTH days, points over 7 days and over MONTH days; each None until that much is known.
    state/mapcount_month.npz: per UTC day the accounts with any (i<day>), how many maps (n<day>; started from the week's snapshots,
    mapcount_hist) and their points (p<day>, from 25.12.2026 on)."""
    path, day, hist = STATE / "mapcount_month.npz", int(now // 86400), {}
    if path.exists():
        with np.load(path) as z:
            hist = {k: z[k] for k in z.files}
    elif week_hist:
        index = {a: i for i, a in enumerate(account_ids)}
        for d, per in week_hist.items():
            got = [(index[a], n) for a, n in per.items() if a in index]
            k = int(datetime.fromisoformat(d + "T00:00:00+00:00").timestamp()) // 86400
            hist[f"i{k}"], hist[f"n{k}"] = np.array([x[0] for x in got], np.uint32), np.array([x[1] for x in got], np.uint16)
    pts = np.round(total).astype(np.int64)
    if WRITE_SNAPSHOT:
        ix = np.nonzero(maps)[0]
        hist[f"i{day}"], hist[f"n{day}"], hist[f"p{day}"] = ix.astype(np.uint32), maps[ix].astype(np.uint16), pts[ix].astype(np.uint32)
        hist = {k: v for k, v in hist.items() if int(k[1:]) >= day - MONTH}
        tmp = path.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, **hist)
        tmp.replace(path)
    def change(key, value, days):
        base = min((int(k[1:]) for k in hist if k[0] == key and int(k[1:]) >= day - days), default=day)
        if base > day - days + (2 if days == MONTH else 1):                    # a missed day or two is fine
            return None
        was = np.zeros(len(account_ids), np.int64)
        was[hist[f"i{base}"].astype(np.int64)] = hist[f"{key}{base}"]
        return value - was
    return change("n", maps.astype(np.int64), MONTH), change("p", pts, 7), change("p", pts, MONTH)


def build_all(campaigns, extra, map_states, acc, countries, names, generated, now, mapinfo, tmx, ech=None):
    """Build every set; returns the seasonal meta and the accounts any set shows (for display names)."""
    meta, wanted, seen = None, [], set()
    for out, cs in all_sets(campaigns, extra):
        m, w = build(cs, map_states, acc["ids"], acc["zones"], countries, names, generated, now, mapinfo, tmx,
                     out=out, ech=ech, snap="mapcount_hist" if out == OUT else f"mapcount_hist_{out.name}")
        meta = meta or m
        wanted += [a for a in w if a not in seen]
        seen.update(w)
    build_deep(campaigns, map_states, acc["ids"], acc["zones"], countries, names)
    build_far_ranks(campaigns, map_states, acc["ids"])
    return meta, wanted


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


# Season-end leaderboards: a seasonal campaign's own leaderboard group (its seasonUid) stops taking records when the
# season ends, so it keeps the standings as they were at the end (checked Dec 2026: Summer
# 2024's newest top-100 record there is from 1 Oct 2024, while Personal_Best has 2026 records). Only the official
# seasonal campaigns have one (not Discovery, Training or Learn). Each map is fetched once, ranks 1-10,000.
def frozen_jobs(campaigns, now):
    jobs = []
    for c in campaigns:
        if not c.get("season") or not c.get("end") or c["end"] + 86400 > now:   # still running (or ended under a day ago)
            continue
        jobs += [(m, c["season"]) for m in c["maps"] if not (FROZEN_DIR / f"{m['uid']}.json.gz").exists()]
    return jobs


def fetch_frozen(api: Nadeo, accounts: Accounts, uid: str, group: str):
    entries = []
    for offset in range(0, FROZEN_DEPTH, 100):
        data = api.get(f"{LIVE}/api/token/leaderboard/group/{group}/map/{uid}/top",
                       params={"onlyWorld": "true", "length": 100, "offset": offset})
        top = (data.get("tops") or [{}])[0].get("top", [])
        entries += [[accounts.idx(t["accountId"], t.get("zoneId")), t["position"], t["score"]] for t in top]
        if len(top) < 100:
            break
    return entries


RANKS = os.getenv("RANKS", "")   # "top100" = ranks 1-100 of every map and 1-1000 of the current campaign (daily run), "all" = ranks 1-1000 on every map (weekly run),
                                 # "current" = ranks 1-100 of the current campaign (hourly run)


NEW_B_DAYS = 2            # a new campaign's ranks 101-1000: an hour after its start, then every ~6 hours for this many days (hourly runs);
                          # after that the current campaign's are fetched every night
HOT_SETS = ("learn",)     # new extra sets fetched like the current campaign: ranks 1-100 every hour, 1-1000 every ~6 hours


def plan(campaigns, now, extra_maps=(), hot_maps=()):
    """Pick (map, segment) jobs for this run, most important first. Extra-set maps are fetched like old campaigns,
    except hot_maps (HOT_SETS), which the hourly run also takes."""
    current = max(campaigns, key=lambda c: c["start"] or 0)
    all_maps = [m for c in campaigns for m in c["maps"]] + list(extra_maps)
    cur_uids = {m["uid"] for m in current["maps"]}
    ages = {}
    for m in all_maps:
        st = load_json(MAPS_DIR / f"{m['uid']}.json.gz", {})
        ages[m["uid"]] = {s: (now - st[s]["t"]) / 86400 if s in st else 1e9 for s in SEGMENTS}
    # ranks 1001-DEPTH of a campaign about to end wait for its end (+ a day), then come first in the next nightly runs
    wait = set()
    for c in campaigns:
        done = (c.get("end") or 0) + 86400
        if not c.get("end") or "C" not in SEGMENTS:
            continue
        if now < done:
            if done - now < C_WAIT_DAYS * 86400:
                wait |= {m["uid"] for m in c["maps"]}
        else:
            for m in c["maps"]:
                if ages[m["uid"]]["C"] > (now - c["end"]) / 86400:      # last fetched before the campaign ended
                    ages[m["uid"]]["C"] = 1e9
    deep_maps = [m for m in all_maps if m["uid"] not in wait]

    current_b = [(m, "B") for m in current["maps"] if ages[m["uid"]]["B"] > 0.24]      # older than ~6 hours
    if RANKS == "current":                 # hourly run: ranks 1-100 of the current campaign (and of the hot sets),
        hot = list(hot_maps)               # plus ranks 101-1000 of a new campaign and of the hot sets every ~6 hours
        new = 3600 <= now - (current["start"] or 0) < NEW_B_DAYS * 86400
        return ([(m, "A") for m in current["maps"] + hot if ages[m["uid"]]["A"] > 0.02]
                + (current_b if new else []) + [(m, "B") for m in hot if ages[m["uid"]]["B"] > 0.24])
    jobs = []
    # A: every map, if older than ~a day (or missing)
    jobs += [(m, "A") for m in sorted(all_maps, key=lambda m: -ages[m["uid"]]["A"]) if ages[m["uid"]]["A"] > 0.8]
    if RANKS == "top100":                  # daily run: also the current campaign's ranks 101-1000, and ranks 1001-DEPTH of the maps due on their rotation
        return jobs + current_b + deep_jobs(deep_maps, ages)
    if RANKS == "all":                     # weekly run: every map's ranks 101-1000
        return jobs + current_b + [(m, "B") for m in sorted(all_maps, key=lambda m: -ages[m["uid"]]["B"]) if m["uid"] not in cur_uids and ages[m["uid"]]["B"] > 0.8]
    # B: current campaign daily, older maps on rotation
    jobs += [(m, "B") for m in current["maps"] if ages[m["uid"]]["B"] > 0.8]
    pool = sorted([m for m in all_maps if m["uid"] not in cur_uids], key=lambda m: -ages[m["uid"]]["B"])
    quota = math.ceil(len(pool) / B_DAYS)
    overdue = sum(1 for m in pool if ages[m["uid"]]["B"] > B_DAYS)
    jobs += [(m, "B") for m in pool[:max(quota, overdue)] if ages[m["uid"]]["B"] > 0.8]
    return jobs + deep_jobs(deep_maps, ages)


def deep_jobs(all_maps, ages):
    """Ranks 1001-DEPTH (segment C) on a C_DAYS rotation, oldest first: ~1/C_DAYS of the maps a day, and while
    maps are overdue (the first fill) up to C_PER_RUN maps a run."""
    if "C" not in SEGMENTS:
        return []
    pool = sorted(all_maps, key=lambda m: -ages[m["uid"]]["C"])
    quota = math.ceil(len(pool) / C_DAYS)
    overdue = sum(1 for m in pool if ages[m["uid"]]["C"] > C_DAYS)
    return [(m, "C") for m in pool[:min(max(quota, overdue), C_PER_RUN)] if ages[m["uid"]]["C"] > 0.8]


# a campaign's WR comparison video (day 1 / 7 / 90): YouTube id by campaign name, from the comparison playlist
# (comparison_videos) with campaign-videos.json (added by hand) taking precedence
class _CampVideos(dict):
    def get(self, k, d=None):
        if not self:
            self.update(load_json(STATE / "campvideos.json", {}))
            self.update({k2: v for k2, v in load_json(ROOT / "campaign-videos.json", {}).items() if not k2.startswith("_")})
            self.setdefault("", None)
        return super().get(k, d)
CAMP_VIDEOS = _CampVideos()

_CHAMP = {}


def champion(name):
    """[time ms, players with it] of the map's Champion medal, copied by hand from champion-medals.com into
    champion-manual.json (they ask not to be scraped); None for a map not copied yet."""
    if not _CHAMP:
        _CHAMP.update(load_json(ROOT / "champion-manual.json", {}).get("maps", {}) or {"": None})
    v = _CHAMP.get(name)
    return v[:2] if v else None


def map_info(api, uids):
    """mapUid -> {"at": author time ms, "name": map name}. Fetched once per map and cached (~7 requests in total).
    Names matter: since 2026 the last five maps of a campaign have their own names (e.g. "Egypt 2026")."""
    path = STATE / "mapinfo.json"
    info = load_json(path, {})
    missing = [u for u in uids if u not in info or "name" not in info[u] or "id" not in info[u] or "gold" not in info[u]]
    for i in range(0, len(missing), 100):
        chunk = missing[i:i + 100]
        try:
            data = api.get(f"{LIVE}/api/token/map/get-multiple", params={"mapUidList": ",".join(chunk)})
            maps = data.get("mapList", []) if isinstance(data, dict) else data
        except requests.HTTPError:
            try:
                maps = api.get(f"{CORE}/maps/", audience="NadeoServices", params={"mapUidList": ",".join(chunk)})
            except requests.RequestException as e:                 # asked again next run
                print(f"  map info failed ({e})", flush=True)
                break
        for m in maps or []:
            uid = m.get("uid") or m.get("mapUid")
            at = m.get("authorTime", m.get("authorScore"))
            if uid and at is not None:
                info[uid] = {"at": at, "name": strip_format(m.get("name", "")), "id": m.get("mapId") or m.get("id"),
                             # medal times and the upload date, for the map page
                             "gold": m.get("goldTime", m.get("goldScore")), "silver": m.get("silverTime", m.get("silverScore")),
                             "bronze": m.get("bronzeTime", m.get("bronzeScore")),
                             "up": m.get("uploadTimestamp") or m.get("timestamp")}
    if missing:
        save_json(path, info)
    return info


def tmx_info(uids):
    """Map styles from Trackmania Exchange: mapUid -> {"id": TMX id, "tags": [tag ids]}, plus the tag catalog.
    The first time, every map uploaded by "Ubisoft Nadeo" is listed in pages of 100 (~11 requests for all
    official campaign maps). After that only maps that are still missing (a new campaign) are looked up one
    by one; maps not found on TMX are retried daily for two weeks (a new campaign's maps get there some time after its
    start), then weekly. Everything is cached, so styles are fetched once."""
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

    wait = lambda v: 86400 if now - v.get("new", 0) < 14 * 86400 else 7 * 86400
    todo = [u for u in uids if u not in d["maps"]
            or (d["maps"][u]["id"] is None and now - d["maps"][u]["t"] > wait(d["maps"][u]) - 3600)]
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
                d["maps"][u] = {"id": None, "tags": [], "t": now, "new": d["maps"].get(u, {}).get("new", now)}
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


ECH_PER_RUN = int(os.getenv("ECH_PER_RUN", "200"))    # trophy requests per daily/weekly run (100 players each); each player monthly
ECH_MAX_AGE = 30 * 86400


def update_echelons(api, account_ids, now):
    """Trophy echelons (0-9) from Nadeo's player trophy endpoint, 100 players a request: players never fetched first,
    then the oldest; each refreshed after a month. state/echelons.json.gz: {accountId: [echelon, fetched at]}"""
    path = STATE / "echelons.json.gz"
    ech = load_json(path, {})
    if not (RANKS in ("top100", "all") or os.getenv("ECHELON") == "1"):
        return ech
    due = [a for a in account_ids if now - ech.get(a, [0, 0])[1] > ECH_MAX_AGE]
    due.sort(key=lambda a: ech.get(a, [0, 0])[1])
    due = due[: ECH_PER_RUN * 100]
    print(f"Fetching trophy echelons for {len(due)} players …", flush=True)
    got = 0
    try:
        for i in range(0, len(due), 100):
            if api.requests + 1 > MAX_REQUESTS:
                break
            chunk = due[i:i + 100]
            res = api.get(f"{LIVE}/api/token/leaderboard/trophy/player", body={"listPlayer": [{"accountId": a} for a in chunk]})
            for p in res.get("rankings", []):
                if p.get("accountId") and p.get("echelon") is not None:
                    ech[p["accountId"]] = [int(p["echelon"]), int(now)]
                    got += 1
            # players the endpoint leaves out (no trophy ranking) wait a month too, instead of being asked every run
            for a in chunk:
                if ech.get(a, [0, 0])[1] != int(now):
                    ech[a] = [ech.get(a, [None])[0], int(now)]
    except requests.HTTPError as e:
        print(f"  trophy request failed ({e}), the rest waits for the next run", flush=True)
    save_json(path, ech, compress=True)
    print(f"  {got} echelons updated, {len(ech)} known", flush=True)
    return ech


def display_names(account_ids):
    path = STATE / "names.json.gz"
    names = load_json(path, {})
    cid, secret = os.getenv("TM_OAUTH_ID"), os.getenv("TM_OAUTH_SECRET")
    missing = [a for a in account_ids if a not in names][: NAME_REQUESTS * 50]
    if not missing or not (cid and secret):
        return names
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    try:
        r = s.post("https://api.trackmania.com/api/access_token", timeout=60,
                   data={"grant_type": "client_credentials", "client_id": cid, "client_secret": secret})
        r.raise_for_status()
        s.headers["Authorization"] = "Bearer " + r.json()["access_token"]
        print(f"Fetching {len(missing)} display names …", flush=True)
        for i in range(0, len(missing), 50):
            chunk = missing[i:i + 50]
            r = s.get("https://api.trackmania.com/api/display-names", params=[("accountId[]", a) for a in chunk], timeout=60)
            if r.status_code == 429:
                print("  name API rate limited, stopping for this run")
                break
            if r.ok and isinstance(r.json(), dict):
                names.update(r.json())
            time.sleep(1.5)
    except (requests.RequestException, KeyError, ValueError) as e:        # the missing names wait for the next run
        print(f"  display names stopped ({type(e).__name__})", flush=True)
    save_json(path, names, compress=True)
    return names


# --------------------------------------------------------------------------- building the site data
def settle(st, old_top=()):
    """Ranks 101-1000 once the top 100 has been fetched without them (hourly and nightly runs; theirs come later): those who have moved up into
    the top 100 leave, those of the previous top 100 (old_top) who have been pushed out of it come in, and everyone gets their rank again in the
    order of the times. Otherwise the pushed-out players would have no time on the map until the next fetch of ranks 101-1000."""
    top, b = st.get("A", {}).get("e", []), st.get("B", {}).get("e")
    if not top or not b:
        return
    last, have = max(e[2] for e in top), {e[0] for e in top}
    rest = [e for e in b if e[0] not in have]
    have |= {e[0] for e in rest}
    # a time faster than the last one of the top 100 that is no longer there was taken off the leaderboard
    rest += [e for e in old_top if e[0] not in have and e[2] >= last]
    rest.sort(key=lambda e: (e[2], e[1]))
    rest = [[e[0], len(top) + k, e[2]] for k, e in enumerate(rest, 1)]
    room = max(SEGMENTS["B"][1] - len(top), 0)
    st["B"]["e"], out = rest[:room], rest[room:]
    if out and st.get("C", {}).get("e"):                 # pushed out of the top 1000
        gone = {e[0] for e in out}
        st["C"]["e"] = out + [e for e in st["C"]["e"] if e[0] not in gone]


def merged_entries(state):
    """Union of a map's segments; a player keeps the entry from the freshest/highest segment."""
    seen, out = set(), []
    for seg in ("A", "B", "C"):
        for idx, pos, score in state.get(seg, {}).get("e", []):
            if idx not in seen:
                seen.add(idx)
                out.append((idx, pos, score))
    return out


def build(campaigns, map_states, account_ids, account_zones, countries, names, generated, now, mapinfo=None, tmx=None,
          out=OUT, snap="mapcount_hist", ech=None):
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
    group_ix, groups = {}, []
    n_acc, n_camp = len(account_ids), len(campaigns)
    total = np.zeros(n_acc, np.float64)
    camp = np.zeros((n_acc, n_camp), np.float64)
    tiers = np.zeros((n_acc, n_camp, len(TIER_LIMITS)), np.int16)   # per campaign: maps in the top 250 / 500 / 750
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
    def wr_prev(uid, score):
        """time of the WR before the current one (from the WR history), or None"""
        h = wrhist_all.get(uid) or []
        if len(h) >= 2 and h[-1][2] == score and h[-2][2] > score:
            return int(h[-2][2])
        return None
    map_entries = []          # per site map: (account idx, position, time) arrays, for the player and campaign views
    deep_entries = []         # per site map: (account idx, position, time) of ranks below SCORE_DEPTH
    map_uids = []             # per site map: its uid
    map_scope = []            # per site map: (campaign index, tag group), for the Countries tab filters
    for ci, c in enumerate(campaigns):
        for m in c["maps"]:
            st = map_states.get(m["uid"], {})
            for s in SEGMENTS:
                fresh[s].append((now - st[s]["t"]) / 86400 if s in st else None)
            entries = merged_entries(st)
            deep = [e for e in entries if e[1] > SCORE_DEPTH]          # ranks 1001-DEPTH: shown, not scored
            entries = [e for e in entries if e[1] <= SCORE_DEPTH]
            deep_entries.append(deep)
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
                np.add.at(camp[:, ci], idx, pts)
                np.add.at(stats["maps"], idx, 1)
                for k, lim in (("wr", 1), ("t3", 3), ("t10", 10), ("t100", 100)):
                    np.add.at(stats[k], idx[pos <= lim], 1)
                for j, lim in enumerate(TIER_LIMITS):
                    np.add.at(tiers[:, ci, j], idx[pos <= lim], 1)
                at = mapinfo.get(m["uid"], {}).get("at")
                if at:
                    score = np.fromiter((e[2] for e in entries), np.int64, len(entries))
                    np.add.at(stats["at"], idx[score <= at], 1)
                np.minimum.at(best, idx, pos)
                map_entries.append((idx, pos, np.fromiter((e[2] for e in entries), np.int64, len(entries))))
            else:
                map_entries.append(None)
            a = st.get("A", {}).get("e", [])
            wr = min(a, key=lambda e: e[1]) if a else None
            tm = tmx["maps"].get(m["uid"], {})
            real = mapinfo.get(m["uid"], {}).get("name")
            map_uids.append(m["uid"])
            map_scope.append((ci, g))
            mi_ = mapinfo.get(m["uid"], {})
            maps_out.append({"name": real or m["name"], "uid": m["uid"], "c": ci, "n": len(entries), "at": mi_.get("at"),
                             "med": [mi_.get("gold"), mi_.get("silver"), mi_.get("bronze")] if mi_.get("gold") else None,
                             "up": mi_.get("up"),
                             "ch": champion(real or m["name"]),
                             # the slowest time still in the top 1000 (None while fewer than 1000 players have a time)
                             "cut": max((e[2] for e in entries), default=None) if any(e[1] >= SCORE_DEPTH for e in entries) else None,
                             # the times of ranks 10 and 100 (the end of the top 10 and the top 100)
                             "t10": max((e[2] for e in entries if e[1] <= 10), default=None) if len(entries) >= 10 else None,
                             "t100": max((e[2] for e in entries if e[1] <= 100), default=None) if len(entries) >= 100 else None,
                             "mid": mapinfo.get(m["uid"], {}).get("id"),     # Nadeo map id: thumbnail = core.trackmania.nadeo.live/maps/<id>/thumbnail.jpg
                             "tmx": tm.get("id"), "tags": tm.get("tags", []),
                             "wr": account_ids[wr[0]] if wr else None, "wrTime": wr[2] if wr else None,
                             "wrDate": wr_date(m["uid"], account_ids[wr[0]], wr[2], st["A"]["t"]) if wr else None,
                             "wrPrev": wr_prev(m["uid"], wr[2]) if wr else None,     # the previous WR's time, if known
                             "yt": match_video(videos, real or m["name"], wr[2]) if wr and videos else None})
            if m["uid"] in MAP_TAGS:
                maps_out[-1]["mark"] = {"trick": "trick", "undone cut": "undone"}.get(MAP_TAGS[m["uid"]]["kind"], "cut")     # ("cut" is the #1000 time)
                if MAP_TAGS[m["uid"]].get("gone"):
                    maps_out[-1]["gone"] = MAP_TAGS[m["uid"]]["gone"]          # why: "wood" or "water"
            man = MANUAL_VIDEOS.get(m["uid"])
            if wr and man and man.get("time") == wr[2]:          # a video added by hand (e.g. not in the channel's uploads list)
                maps_out[-1]["yt"] = man["video"]
            if wr and videos and not maps_out[-1]["yt"]:
                old = older_video(videos, real or m["name"])
                if old and old[1] > wr[2]:          # a slower (older) WR's video
                    maps_out[-1]["ytOld"] = old
                    if man and man.get("olderAsWr"):    # shown as the WR video, marked as an older WR's
                        maps_out[-1]["ytAsWr"] = 1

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
    hist = load_json(STATE / f"{snap}.json.gz", {})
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
        save_json(STATE / f"{snap}.json.gz", {d: v for d, v in hist.items() if d >= cutoff}, compress=True)

    # the same per campaign ({day: {account: {campaign index: maps}}}), so the site can show the change with a campaign
    # filter on. None (not shown) until a snapshot from a week ago exists.
    camp_maps = np.zeros((n_acc, n_camp), np.int32)
    for mi, me in enumerate(map_entries):
        if me is not None:
            np.add.at(camp_maps, (me[0], maps_out[mi]["c"]), 1)
    hist_c = load_json(STATE / f"{snap}_camp.json.gz", {})
    base_c_day = min((d for d in hist_c if week_ago <= d < day), default=None)
    camp_delta = None
    if base_c_day:
        aidx = {aid: i for i, aid in enumerate(account_ids)}
        base_arr = np.zeros((n_acc, n_camp), np.int32)
        for aid, per in hist_c[base_c_day].items():
            i = aidx.get(aid)
            if i is not None:
                for ci, n in per.items():
                    if int(ci) < n_camp:
                        base_arr[i, int(ci)] = n
        camp_delta = camp_maps - base_arr
    if WRITE_SNAPSHOT:
        snap_c = {}
        for i, ci in zip(*np.nonzero(camp_maps)):
            snap_c.setdefault(account_ids[i], {})[str(int(ci))] = int(camp_maps[i, ci])
        hist_c[day] = snap_c
        save_json(STATE / f"{snap}_camp.json.gz", {d: v for d, v in hist_c.items() if d >= cutoff}, compress=True)

    def camp_delta_row(i):
        """[campaign, change, campaign, change, …] for the campaigns whose count changed; None without a base"""
        if camp_delta is None:
            return None
        nz = np.nonzero(camp_delta[i])[0]
        return [x for ci in nz for x in (int(ci), int(camp_delta[i, ci]))]

    def row(i, crank=None):
        aid = account_ids[i]
        name, code = zone_info[i]
        r = [int(world_rank[i]), names.get(aid) or aid[:8], code, round(float(total[i])),
             int(stats["wr"][i]), int(stats["t10"][i]), int(stats["t100"][i]), int(stats["at"][i]),
             int(stats["maps"][i]), [int(camp_best[i]), int(camp_best_n[i]),
              round(float(camp_rank_sum[i] / camp_count[i]), 1) if camp_count[i] else 0, int(camp_best_ci[i]), int(camp_count[i])],
             [int(round(x)) for x in camp[i]],
             0,          # was the points per style: the site adds them up from the ranks (top-pos.json, c/<code>p.json, tt/)
             crank or 0, "", top100.get(i, []), camp_rank[i].tolist(),
             base64.b64encode(map_bits[i].tobytes()).decode(), int(stats["t3"][i]), int(maps_delta[i]),
             # short, stable player id for links (first 10 hex digits of the account id), so a link survives rank and name changes
             aid.replace("-", "")[:10], camp_delta_row(i),
             # trophy echelon (0-9), shown on the profile; None until fetched
             (ech or {}).get(aid, [None])[0]]
        # players outside top.json (they're only in their country's file): the rest of the account id, for trackmania.io links
        if world_rank[i] > TOP_ROWS:
            r.append(aid.replace("-", "")[10:])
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

    # every top-100 time of a player shown on the site: [map index, position, time] (for the WR / top 10 / top 100 lists)
    # top 10 times also carry when they were driven (unix time), if known for that exact time: [map, pos, time, ts]
    recdates = load_json(STATE / "recdates.json.gz", {})
    fardates = load_json(STATE / "recdates2.json.gz", {})       # the same for ranks 101-1000, by account index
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
            row = [int(ev[0]), names.get(aid) or aid[:8], zone_info[i][1] if i is not None else "", ev[2],
                   ev[3] if len(ev) > 3 else 0]
            # this WR's video: the channel hides (unlists) a video once its WR is beaten, but the link still works
            # and youtube.json keeps every video it has ever listed, so older WRs keep their video
            man = MANUAL_VIDEOS.get(uid)
            vid = man["video"] if man and man.get("time") == ev[2] else (match_video(videos, maps_out[mi]["name"], ev[2]) if videos else None)
            if vid:
                row.append(vid)
            out.append(row)
        return out

    # one file per campaign with every map's top times: [position, time, world rank] (loaded when a campaign is opened)
    (out / "camp").mkdir(parents=True, exist_ok=True)
    for old in (out / "camp").glob("*.json"):
        old.unlink()
    latest10 = []        # newest dated top 10 times, LATEST10 per campaign: [map, pos, time, ts, name, country]
    more_ids = []
    own = {}             # account -> its top 1000 times in map order, flat: rank, time ms, unix minutes when driven (0 = not known), rank, …
    for ci in range(n_camp):
        mis = [mi for mi, m in enumerate(maps_out) if m["c"] == ci]
        e, l10, far = [], [], []
        for mi in mis:
            me = map_entries[mi]
            fd, rows = fardates.get(map_uids[mi], {}), []
            if me is not None:
                for i, p, t in sorted(zip(me[0].tolist(), me[1].tolist(), me[2].tolist()), key=lambda x: x[1]):
                    if p > 100:                               # unix minutes, 0 = not known for this exact time
                        r = fd.get(str(i)) or recdates.get(map_uids[mi], {}).get(account_ids[i])
                        rows.append(int(r[1]) // 60 if r and r[0] == t else 0)
            far.append(rows if any(rows) else [])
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
                days = [x[3] // 60 if len(x) > 3 else 0 for x in e[-1] if x[0] <= 100] + rows
                # broken by a physics update, and nobody has driven a top 1000 time there since: the day of the update (Timeline, Campaign completion;
                # maybe: a top 1000 time may be possible, only the map's own page says so)
                broken = BROKEN_MAPS.get(map_uids[mi], {})
                since = broken.get("since")
                if since and max(days, default=0) * 60 < datetime.fromisoformat(since).timestamp():
                    maps_out[mi]["maybe" if broken.get("maybe") else "imp"] = since[:10]
                # the WR was driven on physics that has changed since: the fastest time on the current physics, x = the WR is out of reach, q = maybe
                ph = PHYSICS_MAPS.get(map_uids[mi])
                if ph and days:
                    ranked = [(*x, d * 60) for x, d in zip(sorted(zip(me[0].tolist(), me[1].tolist(), me[2].tolist()), key=lambda x: x[1]), days)]
                    gone, maybe = (ph.get(k) == ranked[0][2] for k in ("impossible", "maybe"))
                    hit = next((x for x in ranked if x[3] and current_physics(ph["update"], x[3])), None)
                    if hit is not ranked[0] and (gone or maybe or ranked[0][3]):
                        i, p, t, d = hit or (None, 0, 0, 0)
                        b = {"p": p, "t": t, "d": d, "n": names.get(account_ids[i]) or account_ids[i][:8], "cc": zone_info[i][1]} if hit else ph.get("best", {})
                        maps_out[mi]["phys"] = {"u": ph["update"], **b, **({"x": 1} if gone else {"q": 1} if maybe else {})}
                for (i, p, t), d in zip(sorted(zip(me[0].tolist(), me[1].tolist(), me[2].tolist()), key=lambda x: x[1]), days):
                    own.setdefault(i, []).extend((p, t, d))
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
        # names of everyone in the campaign top 100 or in a map's top 100: world rank -> [name, country]
        who = set(o.tolist())
        for mi in mis:
            me = map_entries[mi]
            if me is not None:
                who.update(i for i, p in zip(me[0].tolist(), me[1].tolist()) if p <= 100)
        pl = {}
        for i in who:
            aid = account_ids[i]
            pl[int(world_rank[i])] = [names.get(aid) or aid[:8], zone_info[i][1]]
        # when this campaign's leaderboards were last fetched (newest segment of any of its maps), for the campaign page
        upd = max((map_states.get(m["uid"], {}).get(sg, {}).get("t", 0) for m in campaigns[ci]["maps"] for sg in ("A", "B")), default=0)
        # and per map (the map page's "Last update")
        mt = [int(max((map_states.get(m["uid"], {}).get(sg, {}).get("t", 0) for sg in ("A", "B")), default=0)) for m in campaigns[ci]["maps"]]
        save_json(out / "camp" / f"{ci}.json", {"maps": mis, "e": e, "top": ctop, "players": pl, "np": int((col > 0).sum()), "upd": int(upd), "mt": mt,
                                                 "wrh": [wr_history_out(mi) for mi in mis]})
        # when the times of ranks 101-1000 were driven, per map in the order of e: loaded with a map's rows below the top 100
        if any(far):
            save_json(out / "camp" / f"{ci}d.json", far)
        # loaded when the visitor asks for more than the top 100: campaign ranks 101-1000 and the names of everyone
        # else in a map's top 1000 or the campaign top 1000
        o2 = np.argsort(-col, kind="stable")[100:SCORE_DEPTH]
        o2 = o2[col[o2] > 0]
        more = {i for i in o2.tolist()}
        for mi in mis:
            me = map_entries[mi]
            if me is not None:
                more.update(me[0].tolist())
        more -= who
        more_ids.extend(account_ids[i] for i in more)
        save_json(out / "camp" / f"{ci}m.json", {
            "top": [[int(world_rank[i]), int(col[i]), int((col > col[i]).sum()) + 1] for i in o2],
            "players": {int(world_rank[i]): [names.get(account_ids[i]) or account_ids[i][:8], zone_info[i][1]] for i in more}})

    # one bit per map (in site map order): is the player in that map's top 1000? Lets the site count
    # completion for any campaign/style filter combination.
    map_bits = np.zeros((n_acc, (len(maps_out) + 7) // 8), np.uint8)
    for mi, me in enumerate(map_entries):
        if me is not None:
            np.bitwise_or.at(map_bits, (me[0], mi >> 3), np.uint8(1 << (mi & 7)))
    # the same for the top DEPTH (10,000): the site's Completion "10k" view; loaded only when picked (top-mm10.json, c/<code>m10.json)
    map_bits10 = map_bits.copy()
    for mi, deep in enumerate(deep_entries):
        if deep:
            ix = np.fromiter((int(e[0]) for e in deep), np.int64, len(deep))
            np.bitwise_or.at(map_bits10, (ix, mi >> 3), np.uint8(1 << (mi & 7)))
    bits10 = lambda i: base64.b64encode(map_bits10[i].tobytes()).decode()
    # each shown player's position on every map they're in the top 1000 of, in map order (the same order as the bits
    # above), as base64 of little-endian uint16: lets the site add up points for a campaign AND style filter together
    pa, pm, pp = [], [], []
    for mi, me in enumerate(map_entries):
        if me is None:
            continue
        idx, pos = me[0], me[1]
        k = shown[idx]
        pa.append(idx[k]); pm.append(np.full(int(k.sum()), mi, np.int32)); pp.append(pos[k])
    map_pos = {}
    if pa:
        pa, pm, pp = np.concatenate(pa), np.concatenate(pm), np.concatenate(pp).astype("<u2")
        o = np.lexsort((pm, pa))
        pa, pp = pa[o], pp[o]
        cuts = np.flatnonzero(np.diff(pa)) + 1
        for a, chunk in zip(pa[np.r_[0, cuts]].tolist(), np.split(pp, cuts)):
            map_pos[a] = base64.b64encode(chunk.tobytes()).decode()
    country_rank = {i: k + 1 for v in by_country.values() for k, i in enumerate(v["ids"])}
    top_rows = [row(i, country_rank.get(i)) for i in order[:TOP_ROWS]]
    # profile extras, in files of PH_ROWS players (same order as top.json): per campaign the maps in the
    # top 250 / 500 / 750, as [campaign, n250, n500, n750] for campaigns with any
    (out / "ph").mkdir(parents=True, exist_ok=True)
    for old in (out / "ph").glob("*.json"):
        old.unlink()
    shown_ix = order[:TOP_ROWS]
    # the rest of each account id after the 10 characters in the player's row (same order as top.json), for trackmania.io links
    save_json(out / "ids.json", [account_ids[i].replace("-", "")[10:] for i in shown_ix])
    for k in range(0, len(shown_ix), PH_ROWS):
        save_json(out / "ph" / f"{k // PH_ROWS}.json",
                  [[[ci, *map(int, tiers[i, ci])] for ci in range(n_camp) if tiers[i, ci, -1]] for i in shown_ix[k:k + PH_ROWS]])
    # ranks 1001-DEPTH of the same players, in files of PH_ROWS players like ph/: per player [[map, rank, time ms], ...]
    # (only maps where they're outside the top 1000), for the profile's Missing list
    (out / "pd").mkdir(parents=True, exist_ok=True)
    for old in (out / "pd").glob("*.json"):
        old.unlink()
    if any(deep_entries):
        slot = {int(i): j for j, i in enumerate(shown_ix)}
        per = [[] for _ in shown_ix]
        for mi, deep in enumerate(deep_entries):
            for i, p, t in deep:
                j = slot.get(i)
                if j is not None:
                    per[j].append([mi, int(p), int(t)])
        for k in range(0, len(per), PH_ROWS):
            save_json(out / "pd" / f"{k // PH_ROWS}.json", per[k:k + PH_ROWS])
    month_maps, week_pts, month_pts = period_changes(now, stats["maps"], total, account_ids, hist) if out == OUT else (None, None, None)
    def week_who(x):
        """[name, country, short id] of an account (its index or id)"""
        i = acc_ix.get(x) if isinstance(x, str) else x
        aid = account_ids[i] if i is not None else x
        return [names.get(aid) or aid[:8], zone_info[i][1] if i is not None else "", aid.replace("-", "")[:10]]
    # every player's own top 1000 times (see own), for the profile's Latest top 1000s and the completion page: TT_ROWS players a file in
    # the order of top.json, the players below it in f<n>.json by short id (n = its first 6 bits, 64 files)
    (out / "tt").mkdir(parents=True, exist_ok=True)
    for old in (out / "tt").glob("*.json"):
        old.unlink()
    tt_rows, below = TT_ROWS if out == OUT else 500, {}
    for k in range(0, len(shown_ix), tt_rows):
        save_json(out / "tt" / f"{k // tt_rows}.json", [own.get(int(i), []) for i in shown_ix[k:k + tt_rows]])
    for i in order[TOP_ROWS:].tolist():
        aid = account_ids[i].replace("-", "")
        below.setdefault(int(aid[:3], 16) >> 6, {})[aid[:10]] = own.get(i, [])
    for k, v in below.items():
        save_json(out / "tt" / f"f{k}.json", v)
    # the maps where a small improvement gives the most points, in files like ph/; and the history (from 2027). Seasonal only
    first_day = None
    if out == OUT:
        (out / "gn").mkdir(parents=True, exist_ok=True)
        for old in (out / "gn").glob("*.json"):
            old.unlink()
        gains = points_to_gain(map_entries, deep_entries, shown_ix, n_acc)
        for k in range(0, len(gains), PH_ROWS):
            save_json(out / "gn" / f"{k // PH_ROWS}.json", gains[k:k + PH_ROWS])
        first_day = build_history(out, update_history(now, order, total), shown_ix, n_acc)
    (out / "c").mkdir(parents=True, exist_ok=True)
    for old in (out / "c").glob("*.json"):
        old.unlink()
    camp_wins = (camp_rank == 1).sum(axis=1)          # campaigns each player finished #1 in (shared on ties)
    for code, v in by_country.items():
        ids = v["ids"]
        save_json(out / "c" / f"{code}.json", [row(i, k + 1) for k, i in enumerate(ids[:COUNTRY_ROWS])])
        save_json(out / "c" / f"{code}p.json", [map_pos.get(i, "") for i in ids[:COUNTRY_ROWS]])
        if any(deep_entries):
            save_json(out / "c" / f"{code}m10.json", [bits10(i) for i in ids[:COUNTRY_ROWS]])
        country_meta.append({"code": code, "name": v["name"], "players": len(ids),
                             "points": round(float(total[ids].sum())), "wr": int(stats["wr"][ids].sum()),
                             "cwins": int(camp_wins[ids].sum()),
                             "top": [names.get(account_ids[ids[0]]) or account_ids[ids[0]][:8], account_ids[ids[0]].replace("-", "")[:10]]})      # its #1 player
    country_meta.sort(key=lambda c: -c["points"])
    # everyone below the world list, in rank order (TOP_ROWS + 1 on), as [name, country, short id]: the top bar search and
    # links find them here, and their rows are in their country's file, or in nocc.json for players without one
    far = order[TOP_ROWS:]
    in_file = {int(i) for v in by_country.values() for i in v["ids"][:COUNTRY_ROWS]}
    save_json(out / "players.json", [[names.get(account_ids[i]) or account_ids[i][:8], zone_info[i][1], account_ids[i].replace("-", "")[:10]] for i in far])
    save_json(out / "nocc.json", [row(i) for i in far if int(i) not in in_file])

    # Countries tab filters (any campaigns or styles, included or excluded, and top 10 / top 50 per country), loaded only
    # when one is used: per country, every scoring player as [points, WRs], each a flat [index, value, index, value, ...]
    # list; cxc.json per campaign, cxg.json per tag group (in the same player order, so the two line up)
    n_grp = len(groups)
    keys, vals, wkeys = [], [], []
    wr_c = []
    for mi, (ci, g) in enumerate(map_scope):
        me = map_entries[mi]
        if me is None:
            continue
        pts = np.array([map_points(p) for p in me[1].tolist()], np.float64)
        keys.append(me[0] * n_grp + g)
        vals.append(pts)
        w = me[0][me[1] == 1]
        wkeys.append(w * n_grp + g)
        wr_c.append(w * n_camp + ci)
    def sparse(k, v, width):
        if not k:
            return {}
        k = np.concatenate(k)
        v = np.ones(len(k)) if v is None else np.concatenate(v)
        u, inv = np.unique(k, return_inverse=True)
        tot = np.bincount(inv, v)
        out = {}
        for key, t in zip(u.tolist(), tot.tolist()):
            out.setdefault(key // width, []).extend([key % width, round(t)])
        return out
    gp, gw, cw = sparse(keys, vals, n_grp), sparse(wkeys, None, n_grp), sparse(wr_c, None, n_camp)
    cxc, cxg = {}, {}
    for code, v in by_country.items():
        rc, rg = [], []
        for i in v["ids"]:
            cp = [x for ci in np.nonzero(camp[i] > 0)[0].tolist() for x in (ci, round(float(camp[i, ci])))]
            if not cp:
                continue
            rc.append([cp, cw[i]] if i in cw else [cp])
            rg.append([gp.get(i, []), gw[i]] if i in gw else [gp.get(i, [])])
        if rc:
            cxc[code], cxg[code] = rc, rg
    save_json(out / "cxc.json", cxc)
    save_json(out / "cxg.json", cxg)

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

    speedruns = load_json(STATE / "speedrun.json", {}).get("records", {})
    if out == OUT:                # every speedrun.com leaderboard (the other sets' too), for the Speedruns page
        save_json(out / "speedruns.json", {"_at": load_json(STATE / "speedrun.json", {}).get("fetched", 0), **speedruns})          # _at = when
    meta = {
        "generated": generated, "depth": SCORE_DEPTH, "deep": DEPTH if "C" in SEGMENTS else 0, "players": int(len(order)),
        "campaigns": [{"name": c["name"], "start": c["start"], "end": c["end"], "id": c.get("id"),
                       "cv": CAMP_VIDEOS.get(c["name"]),
                       "sr": (lambda r: r and {k: r[k] for k in "tpu"})(speedruns.get(c["name"]))} for c in campaigns],
        "maps": maps_out, "countries": country_meta,
        "styles": [{"id": t, "name": tmx["tags"].get(str(t), {}).get("name", str(t)),
                    "color": tmx["tags"].get(str(t), {}).get("color", ""), "maps": tag_count[t]} for t in style_ids],
        "groups": groups,
        "fresh": {s: summary(fresh[s], {"A": 1, "B": B_DAYS, "C": C_DAYS}[s]) for s in SEGMENTS},
        "countryRows": COUNTRY_ROWS,
        "latest10": sorted(latest10, key=lambda x: -x[3]),
        "week": recap(7, now, wrhist, map_uids, maps_delta, week_pts, world_rank, week_who),
        "month": recap(MONTH, now, wrhist, map_uids, month_maps, month_pts, world_rank, week_who) if out == OUT else None,
        "tt": tt_rows,            # players per file in tt/
        "more": int(out == OUT),  # 1: part of each row of top.json is in top-more.json
        # the front page's standings card: [world rank, name, country, short id, points] in the newest campaign
        "stand": [[int(world_rank[i]), *week_who(i), int(np.round(camp[i, -1]))] for i in np.argsort(-camp[:, -1], kind="stable")[:STAND].tolist() if camp[i, -1] > 0]
        if out == OUT else None,
        "hist": first_day,        # the first day of hs/ (days since 1970), None before there is any
        # different players with at least one top 10 / top 100 time, and their countries (top.json alone misses a few)
        "holders": {k: [int((stats[k] > 0).sum()), len({zone_info[int(i)][1] for i in np.nonzero(stats[k] > 0)[0]} - {"", None})]
                    for k in ("t10", "t100")},
    }
    save_json(out / "meta.json", meta)
    (out / "top-grp.json").unlink(missing_ok=True)       # an older format's file
    save_json(out / "top-pos.json", [map_pos.get(i, "") for i in order[:TOP_ROWS]])     # positions per map, see map_pos
    if any(deep_entries):
        save_json(out / "top-mm10.json", [bits10(i) for i in order[:TOP_ROWS]])
    if out == OUT:
        # the front page, the ranking and the search need a fifth of a row's data: the rest comes from top-more.json (same order) right after
        save_json(out / "top.json", [[0 if k in ROW_LATER else v for k, v in enumerate(r)] for r in top_rows])
        more = [[r[k] for k in ROW_LATER] for r in top_rows]
        save_json(out / "top-more.json", more)
        (out / "rw").mkdir(parents=True, exist_ok=True)      # the same in files of RW_ROWS players, for a profile opened from a link
        for old in (out / "rw").glob("*.json"):
            old.unlink()
        for k in range(0, len(more), RW_ROWS):
            save_json(out / "rw" / f"{k // RW_ROWS}.json", more[k:k + RW_ROWS])
    else:
        save_json(out / "top.json", top_rows)
    # accounts shown anywhere on the site, best world rank first (for display-name fetching)
    wr_ids = [a for a in (account_ids[i] for i in order if shown[i])]
    seen = set(wr_ids)
    wr_ids += [a for a in hist_ids if a not in seen]      # WR holders in the history need names too
    seen.update(hist_ids)
    wr_ids += [a for a in more_ids if a not in seen and a not in names]   # then the rest of the top 1000s (camp/<ci>m.json)
    return meta, wr_ids


ROW_LATER = (10, 14, 15, 16, 20)     # campaign points, top 100 times, campaign ranks, map bits, the week's change per campaign: see top-more.json
STAND = 50                           # players of the newest campaign's standings on the front page
LATEST10 = 25                   # newest top 10 times kept per campaign for the Maps tab's "Latest top 10s"
TIER_LIMITS = (250, 500, 750)   # extra per-campaign tiers for the profile page (top 10/50/100 come from the row itself)
RW_ROWS = 50                    # players per file of rw/ (also in index.html)
TT_ROWS = 50                    # players per file of their own top 1000 times (tt/)
PH_ROWS = 200                   # players per profile-extras file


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
            # WRs that are no longer on the board (Nadeo removed the records, e.g. a cheater's): every recorded WR
            # faster than today's WR is gone, so drop it, and the WR before it is current again
            removed = 0
            while h and h[-1][2] < score:
                h.pop(); removed += 1
            if removed:
                print(f"  {m.get('name', uid)}: {removed} removed WR(s) dropped from the history", flush=True)
                if not h:
                    hist.pop(uid, None)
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


COMPARE_PLAYLIST = os.getenv("COMPARE_PLAYLIST", "PLmaxLy04iiBnE8N8qC3wvHAvlyGeGADAC")


def comparison_videos():
    """Campaign WR comparison videos ("Summer 2026 WR Comparison - Day 1 vs Day 7 vs Day 90") from their YouTube
    playlist, cached in state/campvideos.json ({campaign name: video id}); a few requests a run, none without a key."""
    path = STATE / "campvideos.json"
    data = load_json(path, {})
    if not YT_KEY or not COMPARE_PLAYLIST:
        return data
    s, token, pages = requests.Session(), None, 0
    try:
        while pages < 10:
            params = {"part": "snippet", "playlistId": COMPARE_PLAYLIST, "maxResults": 50, "key": YT_KEY}
            if token:
                params["pageToken"] = token
            r = s.get("https://www.googleapis.com/youtube/v3/playlistItems", params=params, timeout=30)
            r.raise_for_status()
            j = r.json(); pages += 1
            for it in j.get("items", []):
                sn = it.get("snippet", {})
                vid = sn.get("resourceId", {}).get("videoId")
                m = re.match(r"\s*(.+?)\s+WR\s+Comparison", sn.get("title", ""), re.I)
                if vid and m:
                    data[m.group(1).strip()] = vid
            token = j.get("nextPageToken")
            if not token:
                break
        print(f"Comparison videos: {len(data)} campaigns ({pages} requests).", flush=True)
    except (requests.RequestException, KeyError) as e:
        print(f"Comparison videos: skipped ({type(e).__name__})", flush=True)
    save_json(path, data)
    return data


SPEEDRUN_DAYS = 14          # speedrun.com records are checked every two weeks (new runs are rare)
SPEEDRUN_TOP = 5            # runs kept of each leaderboard
SPEEDRUN_V = 2              # raise when more is wanted from speedrun.com: the next run fetches everything again


def speedrun_target(category, label):
    """The campaign on this site that a speedrun.com leaderboard is of (its category and subcategory), or None:
    "Seasonal Campaign" / "Fall 2026", "Discovery Campaign" / "Rally", "Training", "Learn"."""
    cat, lab = category.strip().lower(), label.strip()
    if "seasonal" in cat:
        return lab if re.fullmatch(r"(Winter|Spring|Summer|Fall) \d{4}", lab) else None
    if "+" in cat or "+" in lab:                 # several campaigns in one run
        return None
    if "discovery" in cat or "discovery" in lab.lower():
        return next((f"{car} Discovery" for car in ("Snow", "Rally", "Desert") if car.lower() in f"{cat} {lab.lower()}"), None)
    for name in ("Training", "Learn"):
        if any(re.fullmatch(rf"{name.lower()}(ing)?( campaign| maps)?( \(?20\d\d\)?)?", x) for x in (cat, lab.lower())):
            return name
    return None


def speedrun_records(force=False):
    """Full-campaign speedruns from speedrun.com (Trackmania 2020: the leaderboards speedrun_target knows), cached in
    state/speedrun.json as {"v": SPEEDRUN_V, "fetched": unix time, "records": {campaign name: {t, p, u, top}}}:
    t = the best time in ms, p = runner(s), u = the leaderboard's page, top = the SPEEDRUN_TOP best runs as
    [time in ms, runner(s), country code, date, the run's page]. Checked every SPEEDRUN_DAYS days, ~35 requests."""
    path = STATE / "speedrun.json"
    data = load_json(path, {"fetched": 0, "records": {}})
    if data.get("v") == SPEEDRUN_V:          # what a visitor has fetched since with the Speedruns page's button (the site's own server, worker/)
        try:
            r = requests.get("https://api.tmpoints.com/speedruns", params={"since": data.get("fetched", 0)}, timeout=20)
            if r.status_code == 200:
                d = r.json()
                data = {**data, "fetched": int(d["at"]), "records": {**data["records"], **d["records"]}}
                save_json(path, data)
                print(f"Speedrun records: {len(d['records'])} campaigns from the Speedruns page's button.", flush=True)
        except (requests.RequestException, KeyError, ValueError, TypeError) as e:
            print(f"Speedrun records: the button's not read ({type(e).__name__})", flush=True)
    age = time.time() - data.get("fetched", 0)
    if not force and data.get("v") == SPEEDRUN_V and age < SPEEDRUN_DAYS * 86400:
        return data["records"]
    if not force and data.get("retry", 0) > time.time():
        return data["records"]
    api = "https://www.speedrun.com/api/v1"
    s = requests.Session()
    s.headers["User-Agent"] = "campaign-leaderboard (github.com/arttumts/campaign-leaderboard)"
    def get(url, **params):
        for _ in range(3):
            r = s.get(api + url, params=params, timeout=30)
            if r.status_code == 420 or r.status_code == 429:       # speedrun.com's rate limit
                time.sleep(30); continue
            r.raise_for_status(); time.sleep(0.8)
            return r.json()["data"]
        raise requests.RequestException("rate limited")
    try:
        game = None
        for abbr in ("trackmania", "tm2020", "tm", "tm20"):          # the 2020 game's page on speedrun.com
            try:
                g = get(f"/games/{abbr}")
            except requests.RequestException:
                continue
            if str(g.get("released", "")).startswith("2020"):
                game = g; break
        if not game:
            games = get("/games", name="Trackmania", max=200)
            print("  speedrun.com games:", [(g["abbreviation"], g["names"]["international"], g.get("released")) for g in games][:20], flush=True)
            game = next((g for g in games if str(g.get("released", "")).startswith("2020")
                         and g["names"]["international"].strip().lower().startswith("trackmania")), None)
        if not game:
            raise KeyError("Trackmania (2020) not found")
        cats = [c for c in get(f"/games/{game['id']}/categories", embed="variables") if c["type"] == "per-game"]
        # the leaderboards: a category with one subcategory per campaign (seasonal, Discovery), or one of its own
        # (Training); a subcategory that isn't the campaign's (e.g. Yes / No) stays at its default
        boards = {}
        for c in cats:
            subs = [v for v in c["variables"]["data"] if v.get("is-subcategory")]
            print(f"  speedrun.com category: {c['name']}", [(v["name"], [x["label"] for x in v["values"]["values"].values()][:12], v["values"].get("default")) for v in subs], flush=True)
            default = {v["id"]: v["values"].get("default") for v in subs if v["values"].get("default")}
            whole = speedrun_target(c["name"], "")
            if whole:
                boards.setdefault(whole, (c["id"], default))
                continue
            for v in subs:
                for vid, val in v["values"]["values"].items():
                    name = speedrun_target(c["name"], val["label"])
                    if name:
                        boards.setdefault(name, (c["id"], {**default, v["id"]: vid}))
        if not any(re.search(r"\d{4}$", n) for n in boards):
            raise KeyError("no seasonal campaigns")
        recs = {}
        for name, (cid, chosen) in boards.items():
            lb = get(f"/leaderboards/{game['id']}/category/{cid}", top=SPEEDRUN_TOP, embed="players", **{f"var-{k}": v for k, v in chosen.items()})
            users = {p["id"]: p for p in lb.get("players", {}).get("data", []) if p.get("rel") == "user"}
            top = []
            for run in [x["run"] for x in lb.get("runs", [])][:SPEEDRUN_TOP]:
                who = [users.get(p["id"], {}).get("names", {}).get("international") or "?" if p.get("rel") == "user" else p.get("name") or "?" for p in run["players"]]
                land = ((users.get(run["players"][0].get("id"), {}).get("location") or {}).get("country") or {}).get("code") or ""
                top.append([round(run["times"]["primary_t"] * 1000), ", ".join(who), land.split("/")[0], run.get("date"), run.get("weblink")])
            if top:
                recs[name] = {"t": top[0][0], "p": top[0][1], "u": lb.get("weblink"), "top": top}
        data = {"v": SPEEDRUN_V, "fetched": int(time.time()), "records": {**data["records"], **recs}}
        print(f"Speedrun records: {len(recs)} campaigns ({', '.join(n for n in recs if not n[-1].isdigit())}).", flush=True)
    except (requests.RequestException, KeyError, ValueError, TypeError, IndexError) as e:
        print(f"Speedrun records: skipped ({type(e).__name__}: {e})", flush=True)
        data["retry"] = int(time.time()) + 3600     # try again in an hour
    save_json(path, data)
    return data["records"]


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
        print(f"YouTube: skipped ({type(e).__name__})", flush=True)
    save_json(path, data)
    return data["videos"]


def fmt_ms(ms):
    """26207 -> "26.207", 67980 -> "1:07.980" (how the times appear in video titles)."""
    m, rest = divmod(ms, 60000)
    sec = f"{rest / 1000:06.3f}" if m else f"{rest / 1000:.3f}"
    return f"{m}:{sec}" if m else sec


# videos added by hand: {map uid: {"video": id, "time": WR time in ms, "map": name}}; used only while that time is the WR
MANUAL_VIDEOS = {k: v for k, v in load_json(ROOT / "videos-manual.json", {}).items() if not k.startswith("_")}
# maps marked by hand as having a cut, a trick or an undone cut: {map uid: {"map": name, "kind": the owner's mark, "gone": why it's no longer possible}}
MAP_TAGS = load_json(ROOT / "map-tags.json", {}).get("cut", {})
# maps broken by a physics update: {map uid: {"map": name, "since": when the update came, "maybe": a top 1000 time may be possible}}
BROKEN_MAPS = load_json(ROOT / "broken-maps.json", {}).get("maps", {})
# maps whose WR was driven on physics that has changed since (see the file's _note)
_PHYSICS = load_json(ROOT / "physics.json", {})
PHYSICS_MAPS = _PHYSICS.get("maps", {})
PHYSICS_UPDATES = {k: {x: datetime.fromisoformat(v).timestamp() for x, v in u.items()} for k, u in _PHYSICS.get("updates", {}).items()}


def current_physics(update, ts):
    """Was a time driven on the physics the game has now: since the update, or outside the days when it was different?"""
    u = PHYSICS_UPDATES[update]
    return ts >= u["since"] if "since" in u else not u["from"] <= ts < u["to"]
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
    mm = re.match(r"^(\d\d) - (.+)$", name)          # Learn's "01 - The Basics" is "Learn - 01 The Basics" in the video titles
    if mm:
        names.add(f"learn - {mm.group(1)} {mm.group(2)}")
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


DATE_REQUESTS = int(os.getenv("DATE_REQUESTS", "40"))   # requests per run for the dates of ranks 101-1000
# TMX tags of the surfaces whose physics Nadeo has changed (Ice, Water, Bobsleigh, Wood, Underwater): their dates are fetched first
CHANGED_TAGS = {14, 38, 44, 51, 52}


def update_far_dates(api, campaigns, map_states, account_ids, mapinfo, tmx):
    """When each time of ranks 101-1000 was driven: state/recdates2.json.gz = {mapUid: {account index: [time ms, unix time]}}
    (unix time 0 = asked, but no date for exactly that time). 150 players a request, at most DATE_REQUESTS a run: the first
    fill (~4,600 requests) is spread over many runs, after that only new and changed times are asked. Order: the running
    campaign, the surfaces with changed physics, then the rest evenly over the campaigns (every 01, every 02 ...)."""
    if DATE_REQUESTS <= 0:
        return
    path = STATE / "recdates2.json.gz"
    rec = load_json(path, {})
    seasonal = [c for c in campaigns if c.get("season")]
    current = max(seasonal or campaigns, key=lambda c: c["start"] or 0)
    tags = lambda m: set((tmx or {}).get("maps", {}).get(m["uid"], {}).get("tags", []))
    maps = [(c, m, n) for c in campaigns for n, m in enumerate(c["maps"])]
    maps.sort(key=lambda x: (0, 0) if x[0] is current else (1, 0) if CHANGED_TAGS & tags(x[1]) else (2, x[2]))
    asked = left = 0
    for _, m, _ in maps:
        uid, map_id = m["uid"], mapinfo.get(m["uid"], {}).get("id")
        st = map_states.get(uid, {})
        if not map_id or not st.get("B", {}).get("e"):
            continue
        top = {e[0] for e in st.get("A", {}).get("e", []) if e[1] <= 100}
        far = {str(e[0]): e[2] for e in st["B"]["e"] + st.get("A", {}).get("e", []) if e[0] not in top and e[1] <= SCORE_DEPTH}
        have = rec.setdefault(uid, {})
        for k in [k for k in have if k not in far]:
            del have[k]
        need = [k for k, t in far.items() if have.get(k, [None])[0] != t]
        for n in range(0, len(need), 150):
            if asked >= DATE_REQUESTS or api.requests >= MAX_REQUESTS - 20:
                left += len(need) - n
                break
            part = need[n:n + 150]
            rt = record_times(api, map_id, [account_ids[int(k)] for k in part])
            asked += 1
            if rt is None:
                print("  record timestamps refused for this account; skipping the dates of ranks 101-1000", flush=True)
                save_json(path, rec, compress=True)
                return
            for k in part:
                r = rt.get(account_ids[int(k)])
                have[k] = [far[k], r[1] if r and r[0] == far[k] else 0]
            if asked % 200 == 0:
                print(f"  dates of ranks 101-1000: {asked} requests", flush=True)
                save_json(path, rec, compress=True)
    save_json(path, rec, compress=True)
    print(f"Dates of ranks 101-1000: {asked} requests, {left} times still to ask.", flush=True)


def wr_only():
    """ONLY_WR=1: date the current WRs / update the WR history only (one request per map the first time)."""
    campaigns = load_json(STATE / "campaigns.json", None)
    acc = load_json(STATE / "accounts.json.gz", None)
    if not campaigns or not acc:
        raise SystemExit("No saved state: run a normal update first.")
    api, now = Nadeo(), time.time()
    extra = load_json(STATE / "extra_sets.json", {})
    every = campaigns + [c for cs in extra.values() for c in cs]
    generated = load_json(OUT / "meta.json", {}).get("generated", "")
    mapinfo = map_info(api, [m["uid"] for c in every for m in c["maps"]])
    map_states = {m["uid"]: load_json(MAPS_DIR / f"{m['uid']}.json.gz", {}) for c in every for m in c["maps"]}
    update_wr_history(api, every, map_states, acc["ids"], mapinfo)
    update_record_dates(api, every, map_states, acc["ids"], mapinfo)
    update_far_dates(api, every, map_states, acc["ids"], mapinfo, load_json(STATE / "tmx.json", {}))
    youtube_videos()
    comparison_videos()
    speedrun_records(os.getenv("SPEEDRUN_FORCE") == "1")
    names = load_json(STATE / "names.json.gz", {})
    countries, tmx = zone_countries(None), load_json(STATE / "tmx.json", {})
    _, wanted = build_all(campaigns, extra, map_states, acc, countries, names, generated, now, mapinfo, tmx)
    names = display_names(wanted)          # names for WR holders that aren't on the site yet
    build_all(campaigns, extra, map_states, acc, countries, names, generated, now, mapinfo, tmx,
              ech=load_json(STATE / "echelons.json.gz", {}))
    meta = load_json(OUT / "meta.json", {})
    print(f"WR videos matched: {sum(1 for m in meta.get('maps', []) if m.get('yt'))}/{len(meta.get('maps', []))} maps.", flush=True)
    print(f"Done ({api.requests} Nadeo requests).", flush=True)


def write_status(campaigns, extra_maps, map_states, now, t_start, run):
    """data/status.json for the site's Status page: how up to date each part of the fetch is, and the latest runs
    (kept in state/runlog.json, newest first, the last 60)."""
    run = {"t": datetime.fromtimestamp(t_start, timezone.utc).isoformat(timespec="seconds"),
           "sec": round(time.time() - t_start), **run}
    log = [run] + load_json(STATE / "runlog.json", [])[:59]
    save_json(STATE / "runlog.json", log)
    current = max(campaigns, key=lambda c: c["start"] or 0)
    seasonal = [m for c in campaigns for m in c["maps"]]
    def stats(maps, seg):
        ages = sorted((now - map_states.get(m["uid"], {})[seg]["t"]) / 86400 for m in maps if seg in map_states.get(m["uid"], {}))
        return {"maps": len(maps), "have": len(ages), "oldestDays": round(ages[-1], 2) if ages else None,
                "newestDays": round(ages[0], 2) if ages else None}
    parts = [{"key": "current", "name": f"{current['name']}, ranks 1–100", "every": "Every hour", **stats(current["maps"], "A")}]
    every = seasonal + list(extra_maps)
    parts.append({"key": "A", "name": "All maps, ranks 1–100", "every": "Every night", **stats(every, "A")})
    parts.append({"key": "B", "name": "All maps, ranks 101–1,000", "every": "Every week (Sunday night)", **stats(every, "B")})
    if "C" in SEGMENTS:
        parts.append({"key": "C", "name": f"All maps, ranks 1,001–{DEPTH:,}", "every": f"Each map every {C_DAYS:g} days",
                      "rotationDays": C_DAYS, **stats(every, "C")})
    ended = [m for c in campaigns if c.get("season") and c.get("end") and c["end"] + 86400 <= now for m in c["maps"]]
    if ended:
        have = sum(1 for m in ended if (FROZEN_DIR / f"{m['uid']}.json.gz").exists())
        parts.append({"key": "F", "name": "Season-end leaderboards, ranks 1–10,000",
                      "every": "Fetched once per map" if have == len(ended) else f"Once per map, {F_PER_RUN} maps a night",
                      "maps": len(ended), "have": have, "oldestDays": None, "newestDays": None})
    save_json(OUT / "status.json", {"generated": datetime.now(timezone.utc).isoformat(timespec="minutes"), "parts": parts, "runs": log})


PLAYER = os.getenv("PLAYER", "").strip()          # one player's times, fresh, on PLAYER_MAPS (manual run): "arppa."
PLAYER_MAPS = os.getenv("PLAYER_MAPS", "").strip()  # "<campaign>:<first>-<last>", e.g. "Fall 2026:1-15" (map numbers in the campaign)


def refresh_player(api, accounts, campaigns, now):
    """Updates one player's entry on some maps from their current PB: the time from the records API, the world position
    from the positions-by-time call. Only this player's time changes, and the others in the top 1000 give way to it. The
    entry goes into the segment its position belongs to (A 1-100, B 101-1000, C deeper)."""
    names = load_json(STATE / "names.json.gz", {})
    want = PLAYER.lower()
    aid = next((a for a, n in names.items() if (n or "").lower() == want), None)
    if not aid:      # not shown on the site yet: Trackmania.io's player search (exact display name)
        try:
            r = requests.get("https://trackmania.io/api/players/find", params={"search": PLAYER}, timeout=30,
                             headers={"User-Agent": os.environ.get("NADEO_USER_AGENT", "campaign-leaderboard")})
            aid = next((p["player"]["id"] for p in r.json() if (p.get("player", {}).get("name") or "").lower() == want), None)
        except Exception as e:
            print(f"  player search: {e}", flush=True)
    if not aid:
        print(f"Player {PLAYER!r} not found.", flush=True)
        return
    cname, _, rng = PLAYER_MAPS.rpartition(":")
    camp = next((c for c in campaigns if c["name"].lower() == cname.strip().lower()), None)
    if not camp:
        print(f"Campaign {cname!r} not found.", flush=True)
        return
    lo, _, hi = rng.partition("-")
    maps = camp["maps"][int(lo) - 1:int(hi or lo)]
    info = map_info(api, [m["uid"] for m in maps])
    idx = accounts.idx(aid, None)
    print(f"Refreshing {PLAYER} ({aid}) on {len(maps)} maps of {camp['name']} …", flush=True)
    for m in maps:
        uid, mid = m["uid"], info.get(m["uid"], {}).get("id")
        rec = record_times(api, mid, [aid]) if mid else None
        path = MAPS_DIR / f"{uid}.json.gz"
        st = load_json(path, {})
        for seg in st.values():                     # drop the old entry wherever it was
            seg["e"] = [e for e in seg.get("e", []) if e[0] != idx]
        if not rec or aid not in rec:
            print(f"  {m['name']}: no time", flush=True)
            save_json(path, st, compress=True)
            continue
        t = rec[aid][0]
        data = api.get(f"{LIVE}/api/token/leaderboard/group/map?scores[{uid}]={t}",
                       body={"maps": [{"mapUid": uid, "groupUid": "Personal_Best"}]})
        if m is maps[0]:
            print(f"  positions answer: {str(data)[:400]}", flush=True)
        item = data[0] if isinstance(data, list) and data else data if isinstance(data, dict) else {}
        zones = item.get("zones") or []
        world = next((z for z in zones if (z.get("zoneName") or "").lower() == "world"), zones[0] if zones else None)
        pos = (world or {}).get("ranking", {}).get("position")
        if not pos:      # no answer from the positions call: place the time among the stored entries (others as last fetched)
            others = sorted(e[2] for sg in st.values() for e in sg.get("e", []))
            better = sum(1 for x in others if x < t)
            if better < len(others):
                pos = better + 1
        seg = None if not pos else "A" if pos <= 100 else "B" if pos <= 1000 else "C" if "C" in SEGMENTS and pos <= DEPTH else None
        if seg:
            e = st.setdefault(seg, {"t": now, "e": []})["e"]
            e.append([idx, pos, t])
            e.sort(key=lambda e: (e[1], e[2]))
            if seg == "A":                          # the others below drop by one, the last one out of the top 100
                e[:] = [[i, k, x] for k, (i, _, x) in enumerate(e, 1)]
                e[:], out = e[:SEGMENTS["A"][1]], e[SEGMENTS["A"][1]:]
                settle(st, out)
            elif seg == "B":
                settle(st)
        save_json(path, st, compress=True)
        print(f"  {m['name']}: {t / 1000:.3f}  #{pos}", flush=True)
    accounts.save()


def main():
    if os.getenv("ONLY_WR") == "1":
        return wr_only()
    MAPS_DIR.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    api = Nadeo()
    accounts = Accounts()
    now = time.time()
    t_start = time.time()

    print("Fetching campaigns …", flush=True)
    campaigns = get_campaigns(api)
    extra = get_extra_sets(api)
    extra_maps = [m for cs in extra.values() for c in cs for m in c["maps"]]
    print(f"  {len(campaigns)} campaigns, {sum(len(c['maps']) for c in campaigns)} maps"
          f" + {len(extra_maps)} maps in {', '.join(extra)}", flush=True)
    every = campaigns + [c for cs in extra.values() for c in cs]

    if PLAYER and PLAYER_MAPS:                      # manual: one player's fresh times, then the usual build (no other fetching)
        refresh_player(api, accounts, campaigns, now)
        jobs = []
    else:
        jobs = plan(campaigns, now, extra_maps, [m for k in HOT_SETS for c in extra.get(k, []) for m in c["maps"]])
    cost = {s: math.ceil((b - a) / 100) for s, (a, b) in SEGMENTS.items()}
    print(f"{len(jobs)} segments due, request budget {MAX_REQUESTS}", flush=True)
    done, failed, in_row = 0, [], 0
    try:
        for m, seg in jobs:
            if api.requests + cost[seg] > MAX_REQUESTS:
                print("Request budget reached, the rest continues next run.", flush=True)
                break
            path = MAPS_DIR / f"{m['uid']}.json.gz"
            st = load_json(path, {})
            done += 1
            try:
                entries = fetch_segment(api, accounts, m["uid"], seg)
            except requests.RequestException as e:                 # this map keeps its saved times and is due again next run
                failed.append((m, seg))
                in_row += 1
                print(f"  {m['name']} {seg}: {e}", flush=True)
                if in_row == 3:                                       # not one map's trouble: the service is down
                    raise
                continue
            in_row = 0
            if not entries and st.get(seg, {}).get("e"):             # an empty answer for a map that had times
                failed.append((m, seg))
                print(f"  {m['name']} {seg}: empty answer, the saved times stay", flush=True)
                continue
            old_top = st.get("A", {}).get("e", [])
            st[seg] = {"t": now, "e": entries}
            if seg == "A":
                settle(st, old_top)
            save_json(path, st, compress=True)
            if done % 25 == 0:
                print(f"  {done}/{len(jobs)} segments, {api.requests} requests", flush=True)
                accounts.save()
    finally:
        accounts.save()
    print(f"Fetched {done} segments with {api.requests} requests.", flush=True)
    got = {}
    for job in jobs[:done]:
        if job not in failed:
            got[job[1]] = got.get(job[1], 0) + 1
    budget_hit = done < len(jobs)

    # nightly run (or FROZEN=1 by hand): the season-end leaderboards still missing, F_PER_RUN maps at a time
    if (RANKS == "top100" and not PLAYER) or os.getenv("FROZEN") == "1":      # not with one player's refresh
        fjobs = frozen_jobs(campaigns, now)
        FROZEN_DIR.mkdir(parents=True, exist_ok=True)
        fdone = 0
        try:
            for m, group in fjobs[:F_PER_RUN]:
                if api.requests + FROZEN_DEPTH // 100 > MAX_REQUESTS:
                    break
                entries = fetch_frozen(api, accounts, m["uid"], group)
                if not entries:            # a season-end leaderboard is never empty: ask again another night
                    print(f"  {m['name']}: empty season-end leaderboard, not saved", flush=True)
                    continue
                save_json(FROZEN_DIR / f"{m['uid']}.json.gz", {"t": now, "group": group, "e": entries}, compress=True)
                fdone += 1
                if fdone % 10 == 0:
                    print(f"  {fdone} season-end leaderboards, {api.requests} requests", flush=True)
                    accounts.save()
        except requests.RequestException as e:                       # the rest another night
            print(f"  season-end leaderboards stopped: {e}", flush=True)
        finally:
            accounts.save()
        if fdone:
            got["F"] = fdone
        print(f"Season-end leaderboards: {fdone} fetched, {len(fjobs) - fdone} still to fetch.", flush=True)

    countries = zone_countries(api)
    mapinfo = map_info(api, [m["uid"] for c in every for m in c["maps"]])
    tmx = tmx_info([m["uid"] for c in every for m in c["maps"]])
    map_states = {m["uid"]: load_json(MAPS_DIR / f"{m['uid']}.json.gz", {}) for c in every for m in c["maps"]}

    for step in (lambda: update_wr_history(api, every, map_states, accounts.ids, mapinfo),
                 lambda: update_record_dates(api, every, map_states, accounts.ids, mapinfo),
                 lambda: update_far_dates(api, every, map_states, accounts.ids, mapinfo, tmx),
                 youtube_videos, comparison_videos, lambda: speedrun_records(os.getenv("SPEEDRUN_FORCE") == "1")):
        try:                                       # these only add to the leaderboards: a failure waits for the next run
            step()
        except requests.RequestException as e:
            print(f"  step failed ({type(e).__name__}), continuing", flush=True)
    names = load_json(STATE / "names.json.gz", {})
    acc = {"ids": accounts.ids, "zones": accounts.zones}
    _, wanted = build_all(campaigns, extra, map_states, acc, countries, names, "", now, mapinfo, tmx)
    names = display_names(wanted)
    if RANKS in ("top100", "all"):         # then the players below the top 1000s, best first (NAME_REQUESTS requests a night)
        names = display_names([acc["ids"][i] for i in deep_players(campaigns, map_states)])
    ech = update_echelons(api, wanted, now)
    generated = datetime.now(timezone.utc).isoformat(timespec="minutes")
    meta, _ = build_all(campaigns, extra, map_states, acc, countries, names, generated, now, mapinfo, tmx, ech=ech)
    print(f"Done: {meta['players']} players with points, {len(meta['countries'])} countries.", flush=True)
    write_status(campaigns, extra_maps, map_states, now, t_start, {
        "mode": RANKS or "default", "segments": got, "due": len(jobs), "requests": api.requests, "budgetHit": budget_hit})


if __name__ == "__main__":
    main()

"""Writes runs.json for the owner's own view of the runs (a Claude artifact, see CLAUDE.md): the latest GitHub Actions
runs of the site, how long they take, how many requests to Nadeo each day had and how far the season-end leaderboards
are. Reads only public addresses, nothing from Nadeo. The days already in the file are kept: the site's log has only 60 runs.

    python3 tools/runs_json.py /home/claude/runs-view/runs.json
"""
import json
import statistics
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = "https://api.github.com/repos/arttumts/campaign-leaderboard/actions/runs?per_page=100&page="
STATUS = "https://tmpoints.com/data/status.json"
KIND = {"current": "hour", "top100": "night", "all": "week"}
KEEP_DAYS = 3
LOAD_DAYS = 30
HOME = ZoneInfo("Europe/Helsinki")


def get(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def planned(kind, start):
    """The minutes from the scheduled time (00:17 UTC at night, 22:17 UTC on Sunday) to the start."""
    h = {"night": 0, "week": 22}[kind]
    return (start - start.replace(hour=h, minute=17, second=0)).total_seconds() / 60


def load(log, old):
    """{day in Finnish time: {"hour" | "night" | "frozen" | "week": requests to Nadeo}}; frozen = the season-end leaderboards' share of the
    nights, 100 requests a map. The day the log begins on isn't whole, so it's taken only if nothing better is saved."""
    days, first = {}, min(t for t, _ in log).astimezone(HOME).date().isoformat()
    for t, x in log:
        day = days.setdefault(t.astimezone(HOME).date().isoformat(), {})
        frozen = 100 * x["segments"].get("F", 0)
        for k, n in ((KIND.get(x["mode"], "hour"), x["requests"] - frozen), ("frozen", frozen)):
            if n:
                day[k] = day.get(k, 0) + n
    days.pop(first)
    return dict(sorted({**old, **days}.items())[-LOAD_DAYS:])


def main(out):
    status = get(STATUS)
    log = [(when(x["t"]), x) for x in status["runs"]]
    now, rows = datetime.now(timezone.utc), []
    for page in (1, 2, 3):
        for r in get(REPO + str(page))["workflow_runs"]:
            a, b, done = when(r["run_started_at"]), when(r["updated_at"]), r["status"] == "completed"
            # (the clock's runs are started like the ones by hand; until 31.12.2026 GitHub's own schedule started them)
            name, hand = r["path"].split("/")[-1], r["event"] == "workflow_dispatch" and not ("Update points: " in r["display_title"] and "by hand" not in r["display_title"])
            if name == "backup-timer.yml":
                continue
            mine = next((x for t, x in log if name == "update.yml" and a <= t <= b), None)
            minutes = (b - a).total_seconds() / 60
            if name == "deploy.yml":
                kind = "deploy"
            elif name != "update.yml":
                kind = "probe"
            elif mine:
                kind = KIND.get(mine["mode"], "hand")
            else:                       # older than the site's own log (60 runs), or not ready yet
                h = a.hour + a.minute / 60
                long = minutes > 150 or r["status"] == "in_progress"
                kind = "week" if long and h >= 22.2 and a.weekday() == 6 else "night" if long and .28 <= h < 5 else "hour"
            start = when(mine["t"]) if mine else a          # without the time spent in the queue
            rows.append({"k": kind, "hand": hand, "clock": "Update points: " in r["display_title"] and not hand, "s": int(start.timestamp()), "e": int(b.timestamp()) if done else None,
                         "ok": r["conclusion"] if done else r["status"], "req": mine and mine["requests"],
                         "t": r["display_title"] if kind == "deploy" else None, "id": r["id"]})
    usual = {}
    for kind in ("night", "week"):
        # our own clock (worker/) starts them at their minute; what GitHub's schedule did before it doesn't tell anything any more
        late = [planned(kind, datetime.fromtimestamp(x["s"], timezone.utc)) for x in rows if x["k"] == kind and x["clock"] and x["ok"] == "success"] or [2]
        mins = [(x["e"] - x["s"]) / 60 for x in rows if x["k"] == kind and x["ok"] == "success"]
        usual[kind] = {"late": round(statistics.median(late)), "min": round(statistics.median(mins))} if mins else None
    pace = [x["sec"] / x["requests"] for _, x in log if x["mode"] == "top100" and x["requests"] > 1000]
    saved = Path(out)
    days = load(log, json.loads(saved.read_text(encoding="utf-8")).get("days", {}) if saved.exists() else {})
    data = {"at": int(now.timestamp()), "usual": usual, "secPerRequest": round(statistics.median(pace), 3) if pace else 1.7,
            "parts": status["parts"], "days": days,
            "runs": [x for x in rows if x["s"] > (now - timedelta(days=KEEP_DAYS)).timestamp()]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(data['runs'])} runs, usual {usual}, {data['secPerRequest']} s a request, {days}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "runs.json")

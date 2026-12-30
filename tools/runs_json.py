"""Writes runs.json for the owner's own view of the runs (a Claude artifact, see CLAUDE.md): the latest GitHub Actions
runs of the site, how long they take and how far the season-end leaderboards are. Reads only public addresses,
nothing from Nadeo.

    python3 tools/runs_json.py /home/claude/runs-view/runs.json
"""
import json
import statistics
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

REPO = "https://api.github.com/repos/arttumts/campaign-leaderboard/actions/runs?per_page=100&page="
STATUS = "https://arttumts.github.io/campaign-leaderboard/data/status.json"
KIND = {"current": "hour", "top100": "night", "all": "week"}
KEEP_DAYS = 3


def get(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def planned(kind, start):
    """The minutes from the scheduled time (00:17 UTC at night, 22:17 UTC on Sunday) to the start."""
    h = {"night": 0, "week": 22}[kind]
    return (start - start.replace(hour=h, minute=17, second=0)).total_seconds() / 60


def main(out):
    status = get(STATUS)
    log = [(when(x["t"]), x) for x in status["runs"]]
    now, rows = datetime.now(timezone.utc), []
    for page in (1, 2, 3):
        for r in get(REPO + str(page))["workflow_runs"]:
            a, b, done = when(r["run_started_at"]), when(r["updated_at"]), r["status"] == "completed"
            name, hand = r["name"], r["event"] == "workflow_dispatch"
            mine = next((x for t, x in log if name == "Update points" and a <= t <= b), None)
            minutes = (b - a).total_seconds() / 60
            if name == "Deploy site":
                kind = "deploy"
            elif name != "Update points":
                kind = "probe"
            elif mine:
                kind = KIND.get(mine["mode"], "hand")
            else:                       # older than the site's own log (60 runs), or not ready yet
                h = a.hour + a.minute / 60
                long = minutes > 150 or r["status"] == "in_progress"
                kind = "week" if long and h >= 22.2 and a.weekday() == 6 else "night" if long and .28 <= h < 5 else "hour"
            start = when(mine["t"]) if mine else a          # without the time spent in the queue
            rows.append({"k": kind, "hand": hand, "s": int(start.timestamp()), "e": int(b.timestamp()) if done else None,
                         "ok": r["conclusion"] if done else r["status"], "req": mine and mine["requests"],
                         "t": r["display_title"] if kind == "deploy" else None, "id": r["id"]})
    usual = {}
    for kind in ("night", "week"):
        late = [planned(kind, datetime.fromtimestamp(x["s"], timezone.utc)) for x in rows if x["k"] == kind and not x["hand"] and x["ok"] == "success"]
        mins = [(x["e"] - x["s"]) / 60 for x in rows if x["k"] == kind and x["ok"] == "success"]
        usual[kind] = {"late": round(statistics.median(late)), "min": round(statistics.median(mins))} if late else None
    pace = [x["sec"] / x["requests"] for _, x in log if x["mode"] == "top100" and x["requests"] > 1000]
    data = {"at": int(now.timestamp()), "usual": usual, "secPerRequest": round(statistics.median(pace), 3) if pace else 1.7,
            "parts": status["parts"],
            "runs": [x for x in rows if x["s"] > (now - timedelta(days=KEEP_DAYS)).timestamp()]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(data['runs'])} runs, usual {usual}, {data['secPerRequest']} s a request")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "runs.json")

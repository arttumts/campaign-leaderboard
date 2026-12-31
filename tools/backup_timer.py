"""Starts a run of "Update points" that the clock (worker/, startRun) should have started but hasn't: python tools/backup_timer.py [--dry]
Used by .github/workflows/backup-timer.yml. A missed night is made up for until 12 hours later; the hourly run once none has come for 100 minutes."""
import json, os, sys, urllib.request
from datetime import datetime, timedelta, timezone

API = "https://api.github.com/repos/arttumts/campaign-leaderboard/actions/workflows/update.yml/"
LATE, LOST, HOURLY = timedelta(minutes=40), timedelta(hours=12), timedelta(minutes=100)


def ask(path, body=None):
    q = urllib.request.Request(API + path, data=body and json.dumps(body).encode(), headers={
        "Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json", "User-Agent": "tmpoints backup timer"})
    with urllib.request.urlopen(q, timeout=30) as r:
        return json.loads(r.read() or "{}")


def missing(now, runs):
    """What to start now, or None. runs = [(created, status, title)], newest first."""
    if any(status != "completed" for _, status, _ in runs):
        return None
    night = now.replace(hour=0, minute=17, second=0, microsecond=0)
    week = (now - timedelta(days=(now.weekday() + 1) % 7)).replace(hour=22, minute=17, second=0, microsecond=0)
    if week > now:
        week -= timedelta(days=7)
    for mode, at in (("weekly", week), ("daily", night)):
        if mode == "daily" and now.weekday() == 0:          # Monday's night is the weekly run's
            continue
        if LATE <= now - at <= LOST and not any(t >= at - timedelta(minutes=10) and mode in title for t, _, title in runs):
            return mode
    return None if any(now - t < HOURLY for t, _, _ in runs) else "hourly"


def main():
    runs = [(datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")), r["status"], r["display_title"]) for r in ask("runs?per_page=60")["workflow_runs"]]
    mode = missing(datetime.now(timezone.utc), runs)
    print("the newest:", *(f"{t:%d.%m. %H:%M} {title} {status}" for t, status, title in runs[:3]), sep="\n  ")
    print("missing:", mode or "nothing")
    if mode and "--dry" not in sys.argv:
        ask("dispatches", {"ref": "main", "inputs": {"mode": mode, "timer": "true"}})
        print("started")


if __name__ == "__main__":
    main()

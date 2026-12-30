# CLAUDE.md

@AGENTS.md

## Claude-only notes
- **Local clone in the Claude workspace:** `/home/claude/campaign-leaderboard-src` (also linked as `/home/claude/campaign-leaderboard`).
  Pull before working: the owner may also work on this repo with Codex.
- **Push** with `git -c push.negotiate=true push -q origin main`, then `git branch -f new-look main`.
  Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Preview artifact:** every change also updates it, with the data files the change needs, unless the owner says
  "eka vain clauden sisällä" / asks for images first.
  - Link: https://claude.ai/artifact/GVy84Ccsu1KsrHuTDVuvtZ (slug `7d847ddc-c5b9-4d38-bcfe-3a2394034c02`); local copy `/home/claude/preview`.
  - Update it with `publish_files` (needs `base_version`). Tell the owner you "updated the artifact", never "published".
  - Data: `python3 tools/pull_live.py /tmp/live`, then `python3 tools/sync_preview.py /tmp/live /home/claude/preview`,
    then publish the changed files in batches under ~40 MB per call.
  - `data/dn/`, `data/dp/` (players below the top 1000s) and `data/rw/` are left out: too many files; the page works without them.
  - Capped at 512 files (a bigger manifest gave HTTP 422), which is why small data files are bundled. Map pictures stay out.
- **The owner's memo list** (27.12.2026, so they needn't ask what is still to be done): a Claude doc in Finnish, "TMPOINTS: muistilista",
  https://claude.ai/artifact/FZQV53twWoZA9A6JAedzbf. Read it before changing it: the owner may tick items or add their own. Whenever something in AGENTS.md's
  "Unfinished / open" is added, done or dropped, change the doc too (done or dropped: take the line out), and the other way round.
- **The owner's view of the runs** (30.12.2026, his wish; in Finnish): "TMPOINTS-ajot", https://claude.ai/artifact/CSMkxMaEpfBmiMY2UxiwzD (slug `5c9ee977-8249-47e7-b31e-bd9a2edde306`;
  local copy `/home/claude/runs-view`). A page in Claude can't fetch from GitHub: the schedule and what is coming go by the clock, but the runs done and the progress come from its `runs.json`. Refresh that when the
  owner asks about the runs or the preview is updated: `python3 tools/runs_json.py /home/claude/runs-view/runs.json`, then `publish_files` with that file alone. Keep the old file (read it back with `read_file` if the workspace is
  new): its requests per day reach further back than the site's own log. The calculator (Paljonko voisi ajaa) counts what other intervals would cost a day. The schedule, what each run fetches and the
  one-off dates (Tulossa) are written in its `index.html`: change them when `update.yml` or the plans change.
- **Never push** from `/home/claude/OLD-campaign-leaderboard-do-not-push`.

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
- **Never push** from `/home/claude/OLD-campaign-leaderboard-do-not-push`.

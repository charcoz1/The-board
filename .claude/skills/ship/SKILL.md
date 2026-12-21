---
name: ship
description: Release routine for The-board. Runs all tests, bumps the cache-buster, screenshots the dashboard at both required sizes, commits, pushes to main and confirms the live site updated. Use when the owner says ship, deploy, push it, or release.
disable-model-invocation: true
---

Ship the current changes. Optional commit summary: $ARGUMENTS

Run from the repo root. Stop and report at the first failure; never push with failing tests.

1. **Tests**: `.claude/skills/ship/scripts/check.sh`. Every line must say passed.
2. **Cache-buster**: if anything under `dashboard/static/` changed (`git status --short dashboard/static`),
   run `.claude/skills/ship/scripts/bump_cache.sh`. It prints the new number N. Re-run step 1
   (some tests pin the number).
3. **Screens** (only when the UI changed): make sure the local demo is running
   (`.venv/bin/python main.py --demo`, wait about 25 seconds), then
   `NODE_PATH=~/code/shots/node_modules node .claude/skills/ship/scripts/shots.js http://127.0.0.1:8000/ <scratch dir>`.
   It must report no page errors and no overflow. Read the PNGs it wrote and look at them:
   clipped text, overlaps and empty panels are failures.
4. **Commit** with a plain-language message that says what changed for the owner:
   `git -c user.name="charcoz1" -c user.email="noreply@users.noreply.github.com" commit -m "..."`
5. **Push**: `git push origin HEAD:claude/day-trading-desk-upgrade && git push origin HEAD:main`.
   Pushing to main deploys. If the owner has not asked for a deploy in this conversation, ask first.
6. **Confirm live**: `.claude/skills/ship/scripts/wait_live.sh N` (N from step 2, or the current
   number). Then `python3 .claude/skills/morning-check/scripts/brief.py` and check health is ok,
   mode is PAPER and the kill switch is off.
7. **Report** in plain words: what changed, test count, what was and was not checked on the live site.
   Mention that the history study re-runs for about 5 minutes after a deploy.

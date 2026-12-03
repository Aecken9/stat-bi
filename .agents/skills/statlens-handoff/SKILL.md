---
name: statlens-handoff
description: Finish the current StatLens lane: verify, rebase, push, open the PR, and write the Handoff Log entry. Use when a lane's work is done or the user says "wrap up", "hand off", or "open the PR".
---
Follow docs/workflow/playbooks/lane-handoff.md exactly for the lane on the current branch.
Before pushing, list `git diff --name-only origin/master...HEAD` and confirm that every path is owned by this lane in docs/workflow/BOARD.md.

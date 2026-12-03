---
name: lane-handoff
description: Finish a StatLens lane: verify, rebase, push, open the PR, and write the Handoff Log entry. Use when a lane's work is complete or the user says "wrap up", "hand off", or "open the PR".
---
1. Run the `cross-reviewer` subagent on the branch; fix any BLOCKERs first.
2. Follow docs/workflow/playbooks/lane-handoff.md exactly (verify → rebase → push → PR via `gh pr create --fill` with the template → Handoff Log entry → status `review`).
3. End by printing the PR URL and the handoff block.

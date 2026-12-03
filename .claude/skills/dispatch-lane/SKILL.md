---
name: dispatch-lane
description: Orchestrator procedure to start the next ready lanes of the StatLens build. Use when asked to "dispatch", "start the wave", "kick off lanes", or "what's next on the board".
---
1. Read docs/workflow/BOARD.md and docs/workflow/roles/orchestrator.md.
2. List the lanes whose dependencies are all `done` and whose status is `todo`/`ready`. If a lane has no brief yet, write it from docs/workflow/briefs/_TEMPLATE.md (self-contained; the child sees none of this conversation).
3. For each lane, follow docs/workflow/playbooks/dispatch-lane.md. Use T3 delegation with worktree isolation on the provider/model in its BOARD row if available; otherwise print the exact message for the human to paste into a new T3 thread.
4. Update the BOARD statuses and commit on master: `orchestrator: dispatch <ids>`.
5. Reply with a short table: lane | provider/model | branch | what done looks like.

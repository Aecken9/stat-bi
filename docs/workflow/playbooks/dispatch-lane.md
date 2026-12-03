# Playbook: dispatch a lane (orchestrator)

1. **Pre-flight.** `git status` is clean on master; `git pull`; the lane row is `ready`; its brief exists and names
   owned paths, inputs, the definition of done, and verification commands.
2. **Create the isolated workspace.**
   - In T3 Code: start a child thread with **worktree isolation** on the lane's provider/model.
     If you are an agent with T3's delegation tool, call it with `isolation: "worktree"`, the provider/model from
     BOARD.md, and the brief text as the task. Otherwise the human starts a new thread → *New worktree* from master.
   - Plain git equivalent: `git worktree add ../statlens-<lane> -b lane/<LANE-ID>-<slug> master`
3. **Task message** (paste as the child's first message):
   > You are the `<role>` for lane `<LANE-ID>`. Read `AGENTS.md`, then `docs/workflow/briefs/<brief>.md`,
   > then your role card. Work only in your owned paths. Finish with the lane-handoff playbook.
4. Flip the BOARD row to `doing` and commit (`orchestrator: dispatch <LANE-ID>`).
5. Don't watch the child. Come back when it reports `review`, or when a CCR appears.

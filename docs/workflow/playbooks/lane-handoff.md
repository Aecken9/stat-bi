# Playbook: finish a lane (every implementer)

1. Run the brief's verification commands; all green. Paste the summary lines into the handoff.
2. `git fetch origin && git rebase origin/master`; re-run the tests.
3. Push `lane/<LANE-ID>-<slug>` and open a PR to `master` using the PR template. Title `<LANE-ID>: <summary>`.
4. Append to the **Handoff Log** in `docs/workflow/BOARD.md` (only that section, plus your Status → `review`):
   ```
   ### <LANE-ID> — <date> — <provider/model>
   - Delivered: <bullets, with file paths>
   - Verified: <commands + result lines, e.g. "pytest: 23 passed">
   - Measured: <key numbers, e.g. "T4 mean AOV +18.3%, median −4.1%">
   - Deviations from brief / new deps: <or "none">
   - Open questions / follow-ups: <or "none">
   ```
5. Stop. Do not start another lane in this thread (fresh threads keep context and quota small).

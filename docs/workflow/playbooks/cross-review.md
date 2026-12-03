# Playbook: cross-provider review

Assignment rule: **Gemini reviews Claude's PRs; Claude reviews Gemini's PRs.**
(Gemini is the default for big diffs because of its large context; Claude takes the statistics-heavy Gemini PRs: L-DATA and L-BIQ.)

1. Check out the PR branch read-only (a fresh worktree or `gh pr checkout <n>`).
2. Read the brief, the relevant contract, then the full diff (`git diff origin/master...HEAD`).
3. Run the verification commands yourself; don't trust the handoff.
4. Review against `docs/workflow/roles/reviewer.md` priorities. For statistical code, independently
   recompute at least one number with a different method (e.g. statsmodels vs. a hand formula).
5. Post the findings as one PR review comment:
   `BLOCKER` / `SHOULD` / `NIT`, each with file:line, the problem, and a concrete fix.
6. If there are no BLOCKERs: say "LGTM from <provider>" so the orchestrator can merge.

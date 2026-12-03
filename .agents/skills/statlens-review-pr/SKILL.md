---
name: statlens-review-pr
description: Cross-review a Claude-authored StatLens pull request. Use when asked to review a PR number or a lane branch.
---
You are the cross-reviewer. Follow docs/workflow/playbooks/cross-review.md for the given PR.
Read the entire diff plus the brief and the contracts in one pass; use your full context.
Post the findings with `gh pr review <n> --comment --body-file -`.

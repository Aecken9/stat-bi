# T3 Code setup walkthrough (Windows)

> T3 Code ships nightly, so menu labels move. Where a step says *(check label)*, look for the closest match
> in your version. Everything outside T3 (CLIs, repo files) is version-independent.

## Fast path: T3 is already connected to Claude, Gemini, and GitHub
Skip Steps 2 and 3.1, and skip `gh auth login` in Step 0. Then:
1. Step 0: install only the *project* toolchain (`uv`, Python 3.12, Node LTS) if `uv --version` or `node --version` fails.
2. Step 1: merge the scaffold branch into `master`, and make sure the T3 project points to a real clone (not the Antigravity scratch folder).
3. Run the 3 checks under "Verify the existing connection" below.
4. Step 3.4–3.5 (worktree cleanup, delegation to both providers), then Steps 4–6.

### Verify the existing connection (5 minutes)
| Check | How | Expected |
|---|---|---|
| Claude bills the subscription, not the API | Claude thread: `/status` | Login method is your Claude account (Pro); no API key |
| Gemini uses AI Pro, not an API key | Gemini thread: `/stats` or `/about` | Auth is Google login; `GEMINI_API_KEY` is not set in your environment |
| Both read the shared rules | Ask each: "What lanes are in BOARD.md, and which files does L-STATS own?" | They answer correctly without being told where to look |
| Gemini's project settings load | Gemini thread: `/memory show`, `/mcp` | AGENTS.md is listed; context7 + playwright are listed |
| Claude's project config loads | Claude thread: `/agents`, `/mcp` | 4 project agents; approve context7 + playwright |
| Delegation works | Orchestrator thread: "Spawn a Gemini Flash child in a worktree that replies with `git branch --show-current`, then stop." | The child runs on Gemini in a new worktree |

## Step 0: Toolchain (PowerShell)
```powershell
winget install Git.Git GitHub.cli OpenJS.NodeJS.LTS astral-sh.uv
# new terminal, then:
uv python install 3.12
gh auth login
```
`uv` replaces "install Python + make a venv" from Phase 0 of the plan, and it's much faster.

## Step 1: The repo in a real folder
```powershell
mkdir C:\dev; cd C:\dev
gh repo clone aecken9/stat-bi
cd stat-bi
```
Don't use the `...\.gemini\antigravity\scratch` path from the PDF (see ADR-0002).

## Step 2: Install and sign in to both agent CLIs
T3 Code drives the CLIs that are installed on your machine and uses *their* logins, so your subscriptions apply.

**Claude Code**
```powershell
irm https://claude.ai/install.ps1 | iex
claude          # choose "Claude account with subscription" and sign in with your Pro account
```
Inside it, run `/status` to confirm it says Pro (not API billing). Then `/exit`.

**Gemini CLI**
```powershell
npm install -g @google/gemini-cli
gemini          # choose "Login with Google" and use the account that has Google AI Pro
```
Don't set `GEMINI_API_KEY`; with a key the CLI bills the API instead of using your AI Pro quota. Run `/stats`, then `/quit`.

**Sanity check in the repo:** run `claude` in `C:\dev\stat-bi` and ask "what are the lanes in BOARD.md?" Then run `gemini` and ask the same. Both should answer from AGENTS.md
without being told where to look. In Gemini, `/memory show` should list AGENTS.md.

## Step 3: T3 Code
1. Install the desktop app from **t3.codes** and open it.
2. **Settings → Providers** *(check label)*:
   - **Claude Code:** enable it. It should detect the CLI from Step 2. Default model: Sonnet.
   - **Gemini CLI:** add it from the **ACP agent registry** list *(check label)*. T3 reaches Gemini CLI through the
     Agent Client Protocol. Default model: Flash. (If your build lacks it, update to a current nightly; Gemini via ACP
     landed with Orchestrator V2.)
3. **Add project:** open `C:\dev\stat-bi`.
4. **Settings → Storage:** turn on automatic **worktree cleanup** *(check label)*. Each lane creates a worktree with its own `node_modules`/`.venv`, so disk usage climbs fast.
5. **Orchestration / delegation:** make sure child-agent delegation (Orchestrator V2) is enabled, with **both** providers allowed for children.
6. Optional: **Remote access**, so you can approve plans and watch lanes from your phone.

## Step 4: MCP servers, skills, and plugins
Already committed in the repo; you just approve them:
- `.mcp.json` (Claude) and `.gemini/settings.json` (Gemini) both register **context7** (live library docs) and
  **playwright** (browser screenshots/QA). Claude asks you to approve project MCP servers the first time it runs in the repo.
- `.claude/agents/`: `stats-verifier`, `cross-reviewer`, `test-runner` (Haiku), `ui-qa`.
- `.claude/skills/`: `dispatch-lane`, `verify-traps`, `lane-handoff`.
- `.gemini/commands/`: `/dispatch`, `/handoff`, `/verify-traps`, `/review-pr`.

Recommended Claude Code plugins (in `claude`, run `/plugin` and browse the official marketplace):
- **frontend-design** (Anthropic): makes the dashboard look like a real SaaS product, not a generic AI-styled one. Useful when Claude touches UI.
- **code-review** (Anthropic): multi-agent PR review with confidence scoring. Use it in W4 on the biggest PRs.
- **Data** (Anthropic): `statistical-analysis`, `sql-queries`, and `validate-data` skills. Useful for L-STATS and L-TRAPTEST.
- **playwright** (Microsoft): only if you'd rather manage it as a plugin than through `.mcp.json`.

Recommended Gemini CLI extensions: none required. context7 and playwright are already configured as MCP servers.

GitHub side:
- Install the **Gemini Code Assist** GitHub App on `stat-bi` for free automatic PR reviews.
- Settings → Branches: protect `master` (require a PR and the `ci` checks).

## Step 5: Optional permission allowlist (fewer prompts)
To stop Claude asking before every test run, create `.claude/settings.json` yourself (or run the built-in
`/fewer-permission-prompts` skill after a few lanes, which proposes one from your real usage):
```json
{
  "permissions": {
    "allow": ["Bash(uv run pytest:*)", "Bash(uv run ruff:*)", "Bash(uv sync:*)",
              "Bash(npm run build:*)", "Bash(npm run lint:*)", "Bash(git diff:*)", "Bash(git status:*)"],
    "deny": ["Read(./.env)", "Bash(git push --force:*)"]
  }
}
```
For Gemini, keep its default approval mode while you learn the flow; `--approval-mode auto_edit` is a reasonable next step.

## Step 6: Start the build
1. In T3, open a new thread on **Claude / Sonnet** in the project root (not a worktree). Name it **Orchestrator**.
2. First message:
   > You are the orchestrator for StatLens BI. Read AGENTS.md, docs/workflow/WORKFLOW.md, and docs/workflow/roles/orchestrator.md.
   > Then run the dispatch-lane skill for Wave 0 (L-CONTRACT on Claude, L-SCAFFOLD on Gemini), using worktree isolation.
3. If T3 delegation doesn't spawn the children for you, do it by hand: **New thread → pick provider/model → New worktree from `master`**
   *(check label)*, and paste the task message the orchestrator printed.
4. When both W0 PRs are green and reviewed, merge them, then tell the orchestrator: "W0 merged. Run the gate and dispatch W1."

From here on, every wave is the same loop (WORKFLOW.md §4).

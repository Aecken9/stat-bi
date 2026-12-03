# ADR-0003: Reach Gemini through Antigravity, not Gemini CLI

**Status:** accepted · **Date:** 2026-12-03

## Context
Since 2026-06-18, Gemini CLI no longer serves Google AI Pro/Ultra or individual Code Assist accounts. Signing in returns
"This client is no longer supported for Gemini Code Assist for individuals ... migrate to the Antigravity suite".
Gemini CLI still works with paid API keys or Vertex AI, but that bills per token instead of using the subscription.

## Decision
The Google-side agent is **Antigravity**, driven by T3 Code through the `antigravity-acp` agent from the ACP registry.
Gemini CLI config (`.gemini/settings.json`, `.gemini/commands/*.toml`) was removed. Its commands became Antigravity
workspace skills in `.agents/skills/`. `GEMINI.md` and `AGENTS.md` stay as the rules files.

## Consequences
+ Uses the AI Pro subscription quota, through Google's supported path.
+ Antigravity on AI Pro can also offer some non-Google models, a possible overflow when Claude Pro is rate-limited.
− MCP servers for Antigravity live in a global `mcp_config.json`, not in the repo.

# ADR-0002: Workspace is this git repo, not the Antigravity scratch folder

**Status:** accepted · **Date:** 2026-12-03

The original plan put the project in `C:\Users\aidan\.gemini\antigravity\scratch\statlens-bi`. Scratch folders
are tool-owned and not version-controlled, and worktrees need a real git repo. The project lives in this repo
(`stat-bi`), cloned to a short path such as `C:\dev\stat-bi` (short paths avoid Windows path-length issues with `node_modules`).
The product name stays **StatLens BI**.

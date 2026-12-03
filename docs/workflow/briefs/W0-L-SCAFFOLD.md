# Brief: L-SCAFFOLD — frontend skeleton & design system
**Wave:** W0 · **Provider/model:** Gemini 4 Hydrogen (Antigravity) · **Role card:** `roles/frontend-engineer.md` · **Branch:** `lane/L-SCAFFOLD-frontend`

## Goal
A production-grade empty shell that every frontend lane builds on: tooling, design tokens, the API client with a mock switch, and a layout.

## You own
`frontend/**` except `frontend/src/mocks/**` and `frontend/src/api/types.ts`; plus `docs/img/w0-shell.png`

## Inputs
`docs/contracts/API.md` (endpoints and mock fixture file names), `docs/DESIGN.md`, `.github/workflows/ci.yml` (read only).
- L-CONTRACT runs in parallel. `src/api/types.ts` does **not** exist yet (the orchestrator generates it at the
  W0 gate), so `client.ts` must use generic types (`get<T>`, `post<T>`) and build without it.
- Use **npm** and commit `package-lock.json`: CI runs `npm ci` on Node 22.
- CI is broken on master and L-CONTRACT is fixing it. Don't edit `.github/**`. If L-CONTRACT has merged by
  your handoff, rebase, switch from `mocks-tmp/` to `mocks/`, and delete `mocks-tmp/`; otherwise note it as a follow-up.
- The open PR #2 (`feat/m0-foundations`) is an earlier scaffold of a different design. Don't build on it or merge it.

## Deliverables
1. Vite + React 18 + TypeScript (strict) + Tailwind + ESLint. Add `react-plotly.js` + `plotly.js-dist-min`.
2. `package.json` scripts: `dev`, `build`, `lint`, `preview`, `gen:types` (`openapi-typescript http://localhost:8000/openapi.json -o src/api/types.ts`).
3. `src/theme.ts`: color tokens (neutral slate surfaces, one indigo accent, semantic `signal`/`noise`/`warning`), type scale, spacing. Light theme first; dark later.
4. `src/api/client.ts`: typed `get`/`post`; when `import.meta.env.VITE_USE_MOCKS === "1"`, it resolves from `src/mocks/<name>.json`, named as in API.md "Mock fixture file names" (L-CONTRACT creates these; until they merge, use a temporary `src/mocks-tmp/` with the same names).
5. `src/charts/layout.ts`: the shared Plotly layout/config helper.
6. App frame: a left rail for navigation (Dashboard, Stat Lab, Data), the top header slot, and the main grid slot, with placeholder cards.

## Definition of done
- [ ] `npm run build` and `npm run lint` green
- [ ] `npm run dev` shows the frame with 4 placeholder chart cards and 5 KPI placeholders
- [ ] Handoff written, with a screenshot path (capture `docs/img/w0-shell.png` with the Playwright MCP; if you don't have it, use `npx -y playwright screenshot`, and if that fails too, say so in the handoff)

## Verification commands
```bash
cd frontend && npm ci && npm run lint && npm run build
cd frontend && npm run dev   # then open http://localhost:5173
```

## Out of scope
Real components (HeaderBar, KpiStrip, ...): that's L-FE-SHELL.

# Brief: L-SCAFFOLD — frontend skeleton & design system
**Wave:** W0 · **Provider/model:** Gemini / Flash · **Role card:** `roles/frontend-engineer.md` · **Branch:** `lane/L-SCAFFOLD-frontend`

## Goal
A production-grade empty shell that every frontend lane builds on: tooling, design tokens, the API client with a mock switch, and a layout.

## You own
`frontend/**` except `frontend/src/mocks/**` and `frontend/src/api/types.ts`

## Deliverables
1. Vite + React 18 + TypeScript (strict) + Tailwind + ESLint. Add `react-plotly.js` + `plotly.js-dist-min`.
2. `package.json` scripts: `dev`, `build`, `lint`, `preview`, `gen:types` (`openapi-typescript http://localhost:8000/openapi.json -o src/api/types.ts`).
3. `src/theme.ts`: color tokens (neutral slate surfaces, one indigo accent, semantic `signal`/`noise`/`warning`), type scale, spacing. Light theme first; dark later.
4. `src/api/client.ts`: typed `get`/`post`; when `import.meta.env.VITE_USE_MOCKS === "1"`, it resolves from `src/mocks/<endpoint>.json` (L-CONTRACT creates these; until they merge, use a temporary `src/mocks-tmp/`).
5. `src/charts/layout.ts`: the shared Plotly layout/config helper.
6. App frame: a left rail for navigation (Dashboard, Stat Lab, Data), the top header slot, and the main grid slot, with placeholder cards.

## Definition of done
- [ ] `npm run build` and `npm run lint` green
- [ ] `npm run dev` shows the frame with 4 placeholder chart cards and 5 KPI placeholders
- [ ] Handoff written, with a screenshot path (use the Playwright MCP to capture `docs/img/w0-shell.png`)

## Out of scope
Real components (HeaderBar, KpiStrip, ...): that's L-FE-SHELL.

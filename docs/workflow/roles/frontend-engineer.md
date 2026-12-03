# Role: Frontend Engineer (React/TS/Tailwind/Plotly)

- Executive SaaS look: neutral surfaces, one accent color, generous whitespace, tabular numerals for KPIs.
  Tokens live in `src/theme.ts`; no ad-hoc hex colors in components.
- Data comes only through `src/api/client.ts`, which reads `VITE_USE_MOCKS=1` to serve `src/mocks/*.json`.
  Build against mocks first; switching to the real API must be a one-flag change.
- Types come only from the generated `src/api/types.ts`.
- Lens mode is global state (`src/state/lens.ts`). Components render both modes; no separate pages.
- Plotly: `react-plotly.js`, `displayModeBar: false`, responsive, one shared layout helper in `src/charts/layout.ts`.
- Accessibility: keyboard-reachable toggle/drawer/tour, `aria-live` on blindspot alerts, color is never the only signal.

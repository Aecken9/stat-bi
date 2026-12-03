# ADR-003: Vega-Lite for all charts

- **Status:** Accepted (supersedes Plotly.js from the v1 plan)
- **Date:** 2026-12-03

## Context
The Workbench is a grammar-of-graphics tool: users drop fields on shelves (x, y, color, size, …). Statistical overlays (CIs, control limits, changepoints) must layer onto any chart. Workbooks must serialize to JSON.

## Decision
Render every chart with **Vega-Lite** (via `react-vega`). The frontend translates the backend's viz spec plus result data into a Vega-Lite spec.

## Alternatives considered
- **Plotly.js:** rich statistical charts, but imperative per-trace construction does not map cleanly onto shelves, and the bundle is large.
- **ECharts:** fast and flexible, but its option objects are less declarative for layered composition.

## Consequences
- Shelves map 1:1 to Vega-Lite encoding channels. Stats overlays are additional layers (`errorbar`, `errorband`, `rule`).
- Chart specs are plain JSON, so they are easy to save, diff, and test.
- Specialty plots (Q-Q, funnel, forest, STL panels) are built from server-computed data plus layered marks. If one proves impractical, Plotly may be used for that single view.

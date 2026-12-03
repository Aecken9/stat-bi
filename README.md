<img src="assets/icon.svg" width="64" height="64" alt="">

# StatLens BI

**Self-service BI that tells you whether the pattern is real.** Build the views you'd build in Tableau, then check their uncertainty, flag statistical traps, and prove findings with your own custom tests and models, all without exporting a CSV.

> 🚧 **Status:** early build (milestone M0, foundations). See the [roadmap](docs/DESIGN.md#12-roadmap-and-milestones).

## The four pillars

| | |
|---|---|
| **Workbench** | Drag-and-drop visual analysis over a governed semantic layer. Every view compiles to SQL you can inspect. |
| **Statistical Lens** | One toggle adds confidence intervals, control limits, and shrinkage to any view. A Blindspot Auditor flags noise, Simpson's paradox, small-sample mirages, skew, and confounding. |
| **Stat Lab** | Jump from any chart into hypothesis tests, distributions, time series, and modeling on the exact filtered cohort. |
| **Build your own** | Custom tests for any statistic (permutation/bootstrap compiled to SQL) and formula-based models whose predictions become chart fields. |

## Architecture at a glance

React + TypeScript + Vega-Lite → FastAPI → DuckDB (analytics) and SQLite (app metadata), shipped as one Docker image.
Full design: [`docs/DESIGN.md`](docs/DESIGN.md) · Decisions: [`docs/adr/`](docs/adr/README.md)

## Local development

Prerequisites: [uv](https://docs.astral.sh/uv/), Python 3.12, Node.js LTS, and [pnpm](https://pnpm.io/).

```bash
# API on http://127.0.0.1:8000
cd backend
uv sync
uv run python -m uvicorn app.main:app --reload

# Web app on http://localhost:5173 (proxies /api and /healthz to the API)
cd frontend
pnpm install
pnpm dev
```

> **Windows with Smart App Control:** it blocks unsigned binaries, including the Python builds uv downloads and the `.exe` launchers pip puts in a venv. Use a signed python.org Python 3.12 (set `UV_PYTHON_PREFERENCE=only-system`), and start tools with `python -m <tool>` as shown above.

### Checks

```bash
cd backend  && uv run ruff check . && uv run mypy app && uv run pytest
cd frontend && pnpm lint && pnpm typecheck && pnpm test
```

### Container

```bash
docker build -t statlens-bi --build-arg BUILD_SHA=$(git rev-parse HEAD) .
docker run -p 8080:8080 statlens-bi   # http://localhost:8080
```

## Repository layout

```text
backend/    FastAPI app, statistical engine, tests
frontend/   React + Vite single-page app
docs/       Design, ADRs, methodology
```

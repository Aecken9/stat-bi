# Brief: L-DEPLOY: public demo on Hugging Face Spaces
**Wave:** W7b · **Provider/model:** Claude Sonnet 5.5 · **Branch:** `lane/L-DEPLOY-hf-space` · **Ports:** API 8030, Vite 5197 ·
Read `briefs/W7-COMMON.md` first (its hard rules and DoD apply).

## Goal (user decision 2026-12-10)
A shareable, **fully live** StatLens BI on NovaCart sample data: one Docker image where FastAPI serves the built React
UI on a single origin, deployed to a free Hugging Face **Docker Space** (2 vCPU / 16 GB, port 7860, runs as uid 1000).
Tonight, if possible. There is no Docker on the dev machine, so CI is the place the image is built and smoke-tested.

## You own
- new: `Dockerfile`, `.dockerignore`, `deploy/**` (Space README template with HF YAML front matter: `sdk: docker`,
  `app_port: 7860`, title, emoji, short description), `docs/deploy.md`, `.github/workflows/deploy-hf.yml`
- `.github/workflows/ci.yml`: add one `docker` job only (build the image, run it, curl `/api/health` and one dashboard
  endpoint, and one `/` request returning the SPA)
- `backend/app/main.py`: additive only. Serve `frontend/dist` with SPA fallback when `STATIC_DIR` is set, and
  `/api/*` keeps priority. Plus a small settings read for the demo env vars below
- upload and SQL limits wiring: `backend/app/routers/datasets*.py`, `backend/app/services/{sql_worker,sql_workbench}.py`
  (env-configurable limits only; no behaviour change when the env vars are unset), and the matching tests
- pre-authorized contract change, only if you truly need it: one additive `ErrorCode` `"demo_limit"` in `schemas.py` + API.md error
  table + regenerated `types.ts` + a friendly UI message where the error is shown
- frontend: only if the API base URL needs a same-origin default (check `frontend/src/api/client.ts`; keep the dev proxy working)

## Deliverables
1. **Image.** Multi-stage build:
   - a node stage builds the UI (`npm ci && npm run build`, real API, same origin);
   - a python 3.12 stage with `uv sync --frozen --no-dev`;
   - **seed `novacart.duckdb` at build time** (`python -m app.db.seed_novacart`, deterministic);
   - non-root uid 1000, `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}`.

   Keep the image lean: no `Design Plan.pdf`, `Statistical Audit*`, docs images or e2e in the context.
2. **Public demo mode** (`STATLENS_DEMO=1`, set in the Space):
   - CSV upload stays live but is capped (e.g. 5 MB, ≤ 20 uploaded datasets in memory, oldest evicted, nothing written outside a temp dir);
   - the SQL worker pool shrinks to 2 with a ~1 GB memory cap and a 10 s timeout;
   - errors are friendly;
   - the NovaCart DB opens read-only.

   The SQL sandbox (Linux RLIMIT path) must work inside the container. Check that `python -I` workers start as uid 1000.
3. **Deploy workflow** `deploy-hf.yml`, triggered by `workflow_dispatch` and on push of tags `v*`:
   - assemble a clean Space tree (only what the image needs, plus the Space README from `deploy/`);
   - push it with `HF_TOKEN` (repo secret) to the Space named by repo variable `HF_SPACE` (e.g. `user/statlens-bi`).

   No secrets in the repo. Check HF's file-size and binary rules: the seeded DB is built in the image, not committed to the Space.
4. **`docs/deploy.md`:** a one-command local run (`docker build` / `docker run -p 7860:7860`), the HF setup steps
   (create Space with Docker SDK, add `HF_TOKEN` secret + `HF_SPACE` variable, run the workflow), and demo-mode limits.

## Definition of done
- [ ] W7-COMMON DoD (backend + frontend checks, e2e green on your ports; behaviour unchanged when demo env vars are unset)
- [ ] CI `docker` job green: image builds, container answers `/api/health`, a dashboard endpoint and `/`
- [ ] Tests for demo-mode caps (upload size and eviction, SQL pool config) and for static serving with SPA fallback
- [ ] `cross-reviewer`; handoff states the image size and the cold-start time measured in CI

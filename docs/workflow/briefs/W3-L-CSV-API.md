# Brief: L-CSV-API — bring-your-own CSV: upload, profile, overview, Stat Lab on uploads
**Wave:** W3 · **Provider/model:** Claude Sonnet · **Role card:** `roles/backend-engineer.md` · **Branch:** `lane/L-CSV-API-upload`

## Goal
A visitor drops any CSV and gets a profiled overview with Statistical Lens checks, and all four Stat Lab modules
work on their own data (DESIGN.md §4 Workflow C). L-CSV-UI builds the frontend in parallel against the fixtures.

## You own (edit only these)
- `backend/app/services/profiler.py`, `backend/app/services/upload_queries.py` (new)
- `backend/app/routers/**`, `backend/app/main.py`
- `backend/tests/test_csv_*.py`; additions to `backend/tests/conftest.py`

## Inputs (read, don't edit)
`AGENTS.md` · `docs/contracts/API.md` (**"Wave 3 pins"**, plus Wave 2 pins) · `backend/app/schemas.py` (the Wave 3 models
already exist) · `frontend/src/mocks/{datasets-upload,datasets,datasets-upload_7f3a9c-overview,statlab-options-*}.json` ·
`backend/app/db/database.py` (`load_csv`, `get_conn`, `list_datasets`, `InvalidUploadError`, `DatasetExistsError`) ·
`backend/app/services/{hypothesis,modeling,timeseries,distributions,interpret,bi_queries}.py`.

## Deliverables
1. `POST /api/datasets/upload`: stream to a temp file with the 50 MB cap, `load_csv` into a new dataset id, profile it
   (`profiler.py`, pure: DataFrame in, columns with roles out), return `DatasetUploadResponse`. Errors per pin 1.
2. `GET /api/datasets`: NovaCart plus uploads (`source: "upload"`, `name` = original file name; persist it next to the DB).
3. `POST /api/datasets/{id}/overview` (pin 2), real, for uploads; NovaCart ⇒ `bad_filter` ("use the dashboard").
4. `GET /api/statlab/options/{dataset}` (pin 3), real, for NovaCart and uploads.
5. The four Stat Lab endpoints work for uploads using the options vocabulary. SQL for uploads lives in
   `upload_queries.py`: parameterized values, identifiers only from the profiled column list (quote them), never from
   raw input. Every response still carries `sql`.
6. Dashboard endpoints (`kpis`, `chart`, `blindspots`, `filter-options`) for an upload ⇒ `bad_filter` with a clear message.
7. Tests (`test_csv_*.py`) using CSVs written to `tmp_path` and `STATLENS_DATA_DIR` pointing at a temp dir: roles
   detection, upload errors (empty, binary, >50 MB via a small patched limit, no header), overview cards and each check
   kind firing on a crafted CSV (assert the numbers), options for an upload with and without a date column, each Stat
   Lab module on an upload, SQL injection attempts in column names (e.g. a header `a"; DROP TABLE x; --`), and the
   key-by-key shape of the overview and options responses against the fixtures.

## Definition of done
- [ ] `cd backend && uv run pytest -q` green, none skipped; `ruff check` and `ruff format --check` clean
- [ ] Live check: upload a real CSV through the API, then overview and each Stat Lab module answer (state what you ran)
- [ ] `/openapi.json` unchanged (the models exist); if you truly need a schema change, add a CCR row in BOARD.md and stop
- [ ] Handoff per `playbooks/lane-handoff.md`, including the measured numbers from your crafted CSV

## Out of scope
- Frontend (L-CSV-UI). The NovaCart dashboard behaviour. Changepoint refinement (L-STATS-CP owns `timeseries.py` and `blindspots.py`).

## Hints
- `load_csv` already rejects empty, binary and invalid UTF-8 files and never leaves a dataset behind.
- Uploads are read-only after load: use `get_conn(dataset, read_only=True)`.
- Windows blocks `uvicorn.exe` here; start with `uv run python -m uvicorn app.main:app`.

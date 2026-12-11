# Deploying StatLens BI

One Docker image holds the whole product: FastAPI serves the API and the built React UI on one
origin, and the NovaCart database is generated while the image is built. There is nothing else to
run and no state to keep.

## Run it locally

```bash
docker build -t statlens-bi . && docker run --rm -p 7860:7860 statlens-bi
```

Then open <http://localhost:7860>. This runs with the normal limits. To try the public demo on
Render, add `-e STATLENS_DEMO=1 -e STATLENS_PROFILE=small` to `docker run`; demo mode alone gives
the Hugging Face limits (below).

## Render (free plan): the public demo

[`render.yaml`](../render.yaml) describes one free Docker web service: 512 MB of RAM, about
0.1 CPU, health check `/api/health`, and a new deploy for each push to `master` once its GitHub
checks pass. No token or secret goes into the repository.

Setup, once, in the [Render dashboard](https://dashboard.render.com):

1. Sign in (signing in with GitHub is the shortest way).
2. **New → Blueprint**.
3. Connect GitHub if asked, give Render access to this repository and select it.
4. Enter a Blueprint name and click **Deploy Blueprint**.
5. Open the `statlens-bi` service. When the first build finishes, the demo is at the
   `https://….onrender.com` address shown at the top of the page.

What to expect from the free plan
([Render's description](https://render.com/docs/free), checked 2026-12-10):

- The service **spins down after 15 minutes without traffic**. The next visit starts it again, which
  takes about a minute; Render shows a loading page meanwhile. Open the link shortly before you
  show it to someone.
- Its filesystem is cleared on every spin-down and deploy, so uploads disappear.
- 750 instance hours a month per workspace.
- It is slow: about 0.1 CPU. At that limit in CI the dashboard takes about 15 s to fill on a fresh
  instance; Render itself has not been measured.

## Hugging Face Space (paid alternative)

> **A Docker Space needs a paid plan to create.** Hugging Face's
> [Spaces documentation](https://huggingface.co/docs/hub/spaces-overview) (checked 2026-12-10):
> "Gradio and Docker Spaces run on compute and require a paid plan to create: PRO for personal
> accounts, Team or Enterprise for organizations." The hardware used here (CPU Basic: 2 vCPU,
> 16 GB) has no hourly cost. Check the current terms before you subscribe.

Setup, once:

1. **Create the Space** at <https://huggingface.co/new-space>: choose the **Docker** SDK (blank
   template), CPU Basic hardware and **Public** visibility.
2. **Create a token** at <https://huggingface.co/settings/tokens>: a fine-grained token with
   *write* access to that one Space is enough.
3. In the GitHub repository, under *Settings → Secrets and variables → Actions*:
   - add the **secret** `HF_TOKEN` with that token;
   - add the **variable** `HF_SPACE` with the Space's id, `owner/space-name`.

   With the GitHub CLI, `gh secret set HF_TOKEN` (it prompts for the value) and
   `gh variable set HF_SPACE --body "owner/space-name"`.

Deploy:

- run the **deploy-hf** workflow (*Actions → deploy-hf → Run workflow*, or
  `gh workflow run deploy-hf.yml --ref master`), or push a tag that starts with `v`.

The workflow assembles a clean tree with [`deploy/assemble_space.sh`](../deploy/assemble_space.sh)
(only what the image needs, plus [`deploy/space-README.md`](../deploy/space-README.md)) and
force-pushes it to the Space, which then builds the image itself. Anything edited directly in the
Space is overwritten. The demo is at `https://<owner>-<space-name>.hf.space`.

Free hardware goes to sleep after a period without visitors; the next visit starts it again.

## Demo mode and the small profile

`STATLENS_DEMO=1` marks a shared public demo. `STATLENS_PROFILE=small` fits the app into 512 MB.
`render.yaml` sets both; the assembled Space tree sets only demo mode. A variable of one of the
other names, set on the host, overrides the value.

| Variable | Small (Render) | Demo (HF) | Normal | Meaning |
|---|---|---|---|---|
| `STATLENS_MAX_UPLOAD_MB` | 2 | 5 | 50 | largest CSV upload |
| `STATLENS_MAX_UPLOADS` | 5 | 20 | no limit | uploaded datasets kept; the oldest is removed first |
| `STATLENS_SQL_WORKERS` | 1 | 2 | 4 | SQL Workbench queries at once |
| `STATLENS_SQL_WORKERS_WARM` | 0 | 1 | 1 | workers started ahead of the first query |
| `STATLENS_SQL_WORKER_MEMORY_MB` | 200 | 1024 | 1536 | memory cap per query |
| `STATLENS_SQL_TIMEOUT_S` | 10 | 10 | 10 | time limit per query |

The small profile also gives every DuckDB database 256 MB and one thread (128 MB inside a SQL
worker), and allows a worker 45 s to start. The server runs one uvicorn process everywhere.

- NovaCart is opened read-only. The server uses a copy of the database made at startup; the
  original in the image is not writable.
- Uploads and DuckDB's spill files live under `/tmp/statlens`. They are gone once the container is
  replaced, which includes every Space restart.
- Uploads are **shared by every visitor**: anyone can see and query them. Do not upload private
  data to a public demo.
- There is no authentication and no rate limit.
- The UI learns about the demo from two headers on `/api/health` (`X-StatLens-Demo` and
  `X-StatLens-Max-Upload-Bytes`): the upload screens then state the real cap and warn that uploads
  are shared and temporary.

## Other settings

| Variable | Default in the image | Meaning |
|---|---|---|
| `PORT` | 7860 | port the server listens on |
| `STATIC_DIR` | `/srv/statlens/static` | built UI to serve; unset (development) serves none |
| `STATLENS_DATA_DIR` | `/tmp/statlens` | NovaCart copy and uploads |

## What CI checks

The `docker` job in [`ci.yml`](../.github/workflows/ci.yml) builds the image from the repository
and from the assembled Space tree, then runs [`deploy/smoke_test.py`](../deploy/smoke_test.py)
against the latter with 2 CPUs: health, dashboard, UI and SPA fallback, uid 1000, SQL workers under
their memory cap, upload limits. Its summary reports the image size and the cold-start time.

It then runs [`deploy/small_host_test.py`](../deploy/small_host_test.py): the image with 512 MB, no
swap, 0.25 CPU and the variables from `render.yaml`, using every main endpoint, including a heavy
SQL query while the dashboard loads; the dashboard load is then repeated at 0.1 CPU. It fails on a
wrong status, any out-of-memory kill or a health check over 5 s, and reports peak memory and the
slowest request.

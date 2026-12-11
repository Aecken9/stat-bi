# Deploying StatLens BI

One Docker image holds the whole product: FastAPI serves the API and the built React UI on one
origin, and the NovaCart database is generated while the image is built. There is nothing else to
run and no state to keep.

## Run it locally

```bash
docker build -t statlens-bi . && docker run --rm -p 7860:7860 statlens-bi
```

Then open <http://localhost:7860>. This runs with the normal limits. Add `-e STATLENS_DEMO=1` to
`docker run` to try the public demo's limits.

## Hugging Face Space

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

## Demo mode

The assembled Space tree sets `STATLENS_DEMO=1`. A Space variable with one of these names
(*Space → Settings → Variables and secrets*) overrides the value.

| Variable | Demo | Normal | Meaning |
|---|---|---|---|
| `STATLENS_DEMO` | `1` | unset | turns on the demo column |
| `STATLENS_MAX_UPLOAD_MB` | 5 | 50 | largest CSV upload |
| `STATLENS_MAX_UPLOADS` | 20 | no limit | uploaded datasets kept; the oldest is removed first |
| `STATLENS_SQL_WORKERS` | 2 | 4 | SQL Workbench queries at once |
| `STATLENS_SQL_WORKER_MEMORY_MB` | 1024 | 1536 | memory cap per query |
| `STATLENS_SQL_TIMEOUT_S` | 10 | 10 | time limit per query |

- NovaCart is opened read-only. The server uses a copy of the database made at startup; the
  original in the image is not writable.
- Uploads and DuckDB's spill files live under `/tmp/statlens`. They are gone once the container is
  replaced, which includes every Space restart.
- Uploads are **shared by every visitor**: anyone can see and query them. Do not upload private
  data to a public demo.
- The upload dialog still says 50 MB; in demo mode the server refuses a larger file than 5 MB with
  a message that names the limit.
- There is no authentication and no rate limit.
- The app itself does not warn visitors that uploads are shared; only the Space README does.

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

---
title: StatLens BI
emoji: 🔎
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
short_description: BI dashboards that expose statistical traps
---

# StatLens BI: live demo

A statistical BI platform (DuckDB, FastAPI, React and Plotly) whose dashboards expose the
statistical traps that traditional BI misses. The data is NovaCart, a synthetic e-commerce
company generated from a fixed seed.

Switch the dashboard from the traditional view to the statistical lens, open the Stat Lab, or
query the data in the SQL Workbench.

## Limits of this public demo

- CSV uploads up to 5 MB. Only the 20 most recent uploads are kept, and all of them are lost when
  the Space restarts. **Everyone using the demo shares them, so do not upload private data.**
- SQL Workbench: read-only, 2 queries at a time, about 1 GB of memory and 10 seconds per query.

This Space is generated from the project's repository; do not edit it here, because the next
deployment overwrites it.

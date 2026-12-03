import { useEffect, useState } from "react";
import { fetchHealth, type Health } from "./api/health";

const PILLARS = [
  {
    title: "Workbench",
    body: "Drag-and-drop visual analysis over a governed semantic layer, with the exact SQL one click away.",
  },
  {
    title: "Statistical Lens",
    body: "Flip any view to show confidence intervals, control limits, and shrinkage, and flag statistical traps before anyone acts on noise.",
  },
  {
    title: "Stat Lab",
    body: "Jump from any chart into hypothesis tests, distributions, time series, and modeling, using the exact filtered cohort.",
  },
  {
    title: "Build your own",
    body: "Define custom tests for any statistic and formula-based models, then use model predictions as chart fields.",
  },
] as const;

type HealthState =
  | { kind: "loading" }
  | { kind: "ok"; health: Health }
  | { kind: "error"; message: string };

export default function App() {
  const [state, setState] = useState<HealthState>({ kind: "loading" });

  useEffect(() => {
    const ctrl = new AbortController();
    fetchHealth(ctrl.signal)
      .then((health) => setState({ kind: "ok", health }))
      .catch((err: unknown) => {
        if (!ctrl.signal.aborted) {
          setState({ kind: "error", message: err instanceof Error ? err.message : String(err) });
        }
      });
    return () => ctrl.abort();
  }, []);

  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-5xl items-center gap-3 px-4 py-3">
          <img src="/favicon.svg" alt="" className="h-7 w-7" />
          <span className="text-lg font-semibold tracking-tight">StatLens BI</span>
          <span className="ml-auto rounded-full bg-accent-soft px-2.5 py-0.5 text-xs font-medium text-accent">
            Preview build
          </span>
        </div>
      </header>

      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-12">
        <h1 className="max-w-3xl text-3xl font-semibold tracking-tight sm:text-4xl">
          Business intelligence that tells you whether the pattern is real.
        </h1>
        <p className="mt-4 max-w-2xl text-base text-muted">
          Build the views you would build in Tableau, then check their uncertainty, test them, and
          model them with your own statistical tests, all without exporting a CSV.
        </p>

        <section aria-label="Product pillars" className="mt-10 grid gap-4 sm:grid-cols-2">
          {PILLARS.map((p) => (
            <article key={p.title} className="rounded-lg border border-border bg-surface p-5">
              <h2 className="font-medium">{p.title}</h2>
              <p className="mt-1.5 text-sm text-muted">{p.body}</p>
            </article>
          ))}
        </section>

        <section aria-label="System status" className="mt-10 rounded-lg border border-border bg-surface p-5">
          <h2 className="text-sm font-medium text-muted">System status</h2>
          <div className="mt-2 text-sm" role="status">
            {state.kind === "loading" && <span className="text-muted">Checking API…</span>}
            {state.kind === "ok" && (
              <span>
                <span className="font-medium text-signal">API online</span>
                <span className="text-muted">
                  {" "}· DuckDB {state.health.duckdb_version} · v{state.health.version}
                </span>
              </span>
            )}
            {state.kind === "error" && (
              <span className="text-danger">API unreachable: {state.message}</span>
            )}
          </div>
        </section>
      </main>

      <footer className="border-t border-border py-4 text-center text-xs text-muted">
        StatLens BI · build {state.kind === "ok" ? state.health.build_sha.slice(0, 7) : "…"}
      </footer>
    </div>
  );
}

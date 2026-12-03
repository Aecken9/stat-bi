import { render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import App from "./App";

afterEach(() => vi.restoreAllMocks());

test("shows API status from /healthz", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(
      JSON.stringify({ status: "ok", version: "0.1.0", build_sha: "abc1234def", duckdb_version: "v1.0.0" }),
      { status: 200 },
    ),
  );
  render(<App />);
  expect(await screen.findByText("API online")).toBeInTheDocument();
  expect(screen.getByText(/build abc1234/)).toBeInTheDocument();
});

test("reports an unreachable API", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("", { status: 503 }));
  render(<App />);
  expect(await screen.findByText(/API unreachable/)).toBeInTheDocument();
});

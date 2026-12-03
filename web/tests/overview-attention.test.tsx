import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../src/api/client";
import { App } from "../src/App";
import { mockApi, page, visit } from "./helpers";

const model = (server: string, state: string, gpus: number[], extra: Record<string, unknown> = {}) => ({
  server, state, gpus, priority: 0, inflight: 0, waiting: 0, idle_s: 0, sleeps_after_s: 600, sleeps_in_s: null,
  requests: 0, errors: 0, rejected: 0, wakes: 0, sleeps: 0, last_wake_s: null, avg_wake_s: null,
  waits: 0, avg_wait_s: null, max_wait_s: null, ...extra,
});

const status = {
  uptime_s: 100,
  models: {
    alpha: model("box-1", "down", [0], { detail: "The container stopped (exit code 1).", auto_restarts: 2 }),
    beta: model("box-1", "awake", [1], { held: 3, resumed: 4 }),
  },
  gpus: {},
  servers: [{ name: "box-1", gpus: [{ gpu: 0, model: "alpha", state: "down" }, { gpu: 1, model: "beta", state: "awake" }] }],
  events: [],
};

const server = (name: string, connected: boolean) => ({
  name, gpu_count: 2, gpu_type: null, agent_url: null, has_agent: false, tunnel: true,
  tunnel_connected: connected, tunnel_last_seen: null, tunnel_agent_version: "1", verified_at: null, models: [], created_at: "2026-11-01T00:00:00Z",
});

describe("Overview: needs attention and getting started", () => {
  beforeEach(() => {
    visit("/overview");
    vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  });
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setCsrfToken(""); });

  it("lists what needs a person, and the first steps for an admin", async () => {
    mockApi({
      "GET /api/auth/me": () => ({ body: { username: "root", role: "admin", csrf_token: "c" } }),
      "GET /api/status": () => ({ body: status }),
      "GET /api/servers": () => ({ body: [server("box-1", false)] }),
      "GET /api/keys": (_, q) => ({ body: page([], q) }),
    });
    render(<App />);
    const attention = await screen.findByRole("region", { name: "Needs attention" });
    expect(await within(attention).findByText("The agent on box-1 is not connected")).toBeInTheDocument();
    expect(within(attention).getByText("alpha is down")).toBeInTheDocument();
    expect(within(attention).getByText(/Restarted automatically 2 times/)).toBeInTheDocument();
    expect(within(attention).getByText("3 requests are waiting for beta")).toBeInTheDocument();

    const steps = await screen.findByRole("region", { name: "Get started" });
    expect(within(steps).getByText("4 steps left")).toBeInTheDocument(); // a server and a model exist; the rest is open
    expect(within(steps).getByRole("link", { name: "Create a key" })).toHaveAttribute("href", "/api-keys");
    expect(screen.getByRole("region", { name: "Right now" })).toHaveTextContent("3waiting"); // the held ones
  });

  it("shows a viewer what is wrong with the models, but no setup steps and no server calls", async () => {
    const calls = mockApi({
      "GET /api/auth/me": () => ({ body: { username: "eve", role: "viewer", csrf_token: "c" } }),
      "GET /api/status": () => ({ body: status }),
    });
    render(<App />);
    const attention = await screen.findByRole("region", { name: "Needs attention" });
    expect(within(attention).getByText("alpha is down")).toBeInTheDocument();
    expect(within(attention).queryByText(/agent on/)).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Get started" })).not.toBeInTheDocument();
    expect(calls.some((c) => c.key === "GET /api/servers")).toBe(false);
    expect(calls.some((c) => c.key === "GET /api/keys")).toBe(false);
  });

  it("shows on the live status what was held and run again", async () => {
    visit("/live");
    mockApi({
      "GET /api/auth/me": () => ({ body: { username: "eve", role: "viewer", csrf_token: "c" } }),
      "GET /api/status": () => ({ body: status }),
    });
    render(<App />);
    expect(await screen.findByText("Requests held")).toBeInTheDocument();
    expect(screen.getByText("Resumed")).toBeInTheDocument();
  });

  it("hides the steps once everything is set up", async () => {
    const busy = { ...status, models: { beta: model("box-1", "awake", [1], { requests: 5 }) } };
    mockApi({
      "GET /api/auth/me": () => ({ body: { username: "root", role: "admin", csrf_token: "c" } }),
      "GET /api/status": () => ({ body: busy }),
      "GET /api/servers": () => ({ body: [{ ...server("box-1", true), verified_at: "2026-11-02T00:00:00Z" }] }),
      "GET /api/keys": (_, q) => ({ body: page([{ id: "k" }], q) }),
    });
    render(<App />);
    await screen.findByRole("region", { name: "Right now" });
    await waitFor(() => { expect(screen.queryByRole("region", { name: "Get started" })).not.toBeInTheDocument(); });
    expect(screen.queryByRole("region", { name: "Needs attention" })).not.toBeInTheDocument();
  });
});

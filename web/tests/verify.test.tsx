import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../src/api/client";
import { App } from "../src/App";
import { mockApi, status, visit } from "./helpers";

const admin = { username: "root", role: "admin", csrf_token: "csrf-1" };
const server = (extra: Record<string, unknown> = {}) => ({
  name: "edge", gpu_count: 2, gpu_type: null, agent_url: null, has_agent: true, tunnel: true, tunnel_connected: true,
  tunnel_last_seen: null, tunnel_agent_version: "1", verified_at: null, models: [], created_at: "2026-01-01T00:00:00Z", ...extra,
});
const check = (id: string, level: string, title: string, detail: string, fix: string | null = null) => ({ id, level, title, detail, fix });
const result = (checks: unknown[], failures: number, warnings: number) => ({
  server: "edge", checked_at: new Date().toISOString(), ok: failures === 0, failures, warnings, checks,
});

describe("Verify this server", () => {
  beforeEach(() => {
    visit("/servers");
    vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  });
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setCsrfToken(""); });

  const api = (verify: () => unknown, servers: () => unknown[] = () => [server()]) =>
    mockApi({
      "GET /api/auth/me": () => ({ body: admin }),
      "GET /api/status": () => ({ body: status }),
      "GET /api/servers": () => ({ body: servers() }),
      "GET /api/requirements": () => ({ body: [{ id: "gpu", title: "NVIDIA GPUs that nvidia-smi can read", text: "Tested on Ada and Blackwell." }] }),
      "GET /api/servers/edge/host": () => ({ status: 500, body: { detail: "n/a" } }),
      "POST /api/servers/edge/verify": () => ({ body: verify() }),
    });

  it("says what is wrong and how to fix it", async () => {
    const calls = api(() => result([
      check("gpu", "pass", "NVIDIA GPUs that nvidia-smi can read", "2 GPU(s): RTX 4090."),
      check("nvidia_runtime", "fail", "Docker has the NVIDIA runtime", "Docker has no nvidia runtime.", "Run nvidia-ctk runtime configure."),
      check("hub", "warn", "A way out to Hugging Face", "huggingface.co does not answer.", "Allow outbound HTTPS."),
    ], 1, 1));
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Verify" }));
    const dialog = await screen.findByRole("dialog", { name: "Verify server" });
    expect(await within(dialog).findByText(/Not ready/)).toBeInTheDocument();
    expect(within(dialog).getByText("Run nvidia-ctk runtime configure.")).toBeInTheDocument();
    expect(within(dialog).getByText("Allow outbound HTTPS.")).toBeInTheDocument();
    expect(within(dialog).getByText("2 GPU(s): RTX 4090.")).toBeInTheDocument();
    const problems = within(within(dialog).getByRole("list", { name: "Needs your attention" })).getAllByRole("listitem");
    expect(problems.map((p) => p.className)).toEqual(["fail", "warn"]); // what blocks comes first
    expect(within(within(dialog).getByRole("list", { name: "Passed" })).getAllByRole("listitem")).toHaveLength(1);
    expect(calls.filter((c) => c.key === "POST /api/servers/edge/verify")).toHaveLength(1);
  });

  it("says when the server is ready, and can run again", async () => {
    const calls = api(() => result([check("gpu", "pass", "NVIDIA GPUs that nvidia-smi can read", "2 GPU(s).")], 0, 0));
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Verify" }));
    const dialog = await screen.findByRole("dialog", { name: "Verify server" });
    expect(await within(dialog).findByText(/Ready for models/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Run again" }));
    await waitFor(() => { expect(calls.filter((c) => c.key === "POST /api/servers/edge/verify")).toHaveLength(2); });
  });

  it("marks a verified server and lists what a server needs", async () => {
    api(() => result([], 0, 0), () => [server({ verified_at: new Date().toISOString() })]);
    render(<App />);
    const card = await screen.findByRole("article", { name: "Server edge" });
    expect(within(card).getByText("verified")).toBeInTheDocument();
    expect(await screen.findByText("What a server needs")).toBeInTheDocument();
    expect(screen.getByText("NVIDIA GPUs that nvidia-smi can read")).toBeInTheDocument();
  });

  it("cannot verify a server whose agent is not connected", async () => {
    api(() => result([], 0, 0), () => [server({ tunnel_connected: false })]);
    render(<App />);
    expect(await screen.findByRole("button", { name: "Verify" })).toBeDisabled();
  });
});

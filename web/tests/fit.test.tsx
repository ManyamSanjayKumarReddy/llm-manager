import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../src/api/client";
import { App } from "../src/App";
import { mockApi, status, visit } from "./helpers";

const server = {
  name: "box", gpu_count: 1, gpu_type: null, agent_url: null, has_agent: true, tunnel: true,
  tunnel_connected: true, tunnel_last_seen: null, tunnel_agent_version: "1", verified_at: null, models: [], created_at: "2026-11-01T00:00:00Z",
};
const GIB = 2 ** 30;
const answer = (verdict: string, suggestion: unknown) => ({
  verdict, server: "box", gpu_name: "NVIDIA L4", gpu_total: 22.49 * GIB, sharing: ["other"], weight_files: 9.3 * GIB,
  gpu: { verdict, label: "measured", weights: 9.4 * GIB, runtime: 1.9 * GIB, kv_room: 7.8 * GIB, bytes_per_token: 196608, kv_tokens: 42816, safe_kv_tokens: 41712, all_requests_fit: true, full_length_requests: 2, longest_context: 32768 },
  ram: { verdict: "fits", label: "calibrated", expected: 18.5 * GIB, high: 19.1 * GIB, available: 40 * GIB, left: 21.5 * GIB },
  notes: ["Long requests will take turns."], suggestion,
});

function open(routes: Parameters<typeof mockApi>[0], servers: unknown[] = [server]) {
  const calls = mockApi({
    "GET /api/auth/me": () => ({ body: { username: "root", role: "admin", csrf_token: "c" } }),
    "GET /api/status": () => ({ body: status }),
    "GET /api/servers": () => ({ body: servers }),
    ...routes,
  });
  const user = userEvent.setup();
  render(<App />);
  const sent = () => calls.filter((c) => c.key === "POST /api/servers/box/fit").map((c) => JSON.parse(c.init.body as string) as Record<string, unknown>);
  return { user, sent };
}

describe("the Will it fit? page", () => {
  beforeEach(() => {
    visit("/fit");
    vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  });
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setCsrfToken(""); });

  it("shows the answer with its working and applies the suggested settings", async () => {
    const { user, sent } = open({ "POST /api/servers/box/fit": () => ({ body: answer("does_not_fit", { max_model_len: 24576, memory_share: 0.88 }) }) });
    const button = await screen.findByRole("button", { name: "Check the fit" });
    expect(button).toBeDisabled(); // no model yet
    await user.type(screen.getByLabelText("Hugging Face model"), "org/new-one");
    expect(sent()).toHaveLength(0); // only when asked
    await user.click(button);

    const result = await screen.findByLabelText("Fit result");
    expect(within(result).getByText(/about 42,816 tokens \(41,712 with the safety margin\)/)).toBeInTheDocument();
    expect(within(result).getByText(/Needs about 18.5 GB, at most 19.1 GB. Free now: 40.0 GB, so 21.5 GB would be left./)).toBeInTheDocument();
    expect(within(result).getByText("Shares the GPU with other.")).toBeInTheDocument();
    expect(within(result).getByText(/Calibrated:/)).toBeInTheDocument();
    expect(within(result).getByText("Long requests will take turns.")).toBeInTheDocument();
    expect(sent()[0]).toMatchObject({ model: "org/new-one", gpus: [0], max_model_len: 32768, max_num_seqs: 4, memory_share: 0.9 });
    expect(sent()[0]).not.toHaveProperty("hf_token");

    await user.click(within(result).getByRole("button", { name: "Use these settings" }));
    expect(screen.getByLabelText("Context length (tokens) number")).toHaveValue(24576);
    expect(screen.queryByLabelText("Fit result")).not.toBeInTheDocument(); // the old answer is gone
  });

  it("shows why a check failed, and sends the token that was typed for it", async () => {
    const { user, sent } = open({
      "POST /api/servers/box/fit": (init) => ((init.body as string).includes("hf_mine")
        ? { body: answer("fits", null) }
        : { status: 422, body: { detail: "this model is gated; give a Hugging Face token that may read it" } }),
    });
    await user.type(await screen.findByLabelText("Hugging Face model"), "org/gated");
    await user.click(screen.getByRole("button", { name: "Check the fit" }));
    expect(await screen.findByText(/this model is gated/)).toBeInTheDocument();

    await user.type(screen.getByLabelText("Hugging Face token (gated models only)"), "hf_mine");
    await user.click(screen.getByRole("button", { name: "Check the fit" }));
    expect(await screen.findByLabelText("Fit result")).toBeInTheDocument();
    expect(sent()[1]).toMatchObject({ hf_token: "hf_mine" });
  });

  it("cannot check a server without an agent, and says so", async () => {
    const { user } = open({}, [{ ...server, has_agent: false, tunnel: false, tunnel_connected: false }]);
    await user.type(await screen.findByLabelText("Hugging Face model"), "org/new-one");
    expect(screen.getByText(/box has no connected agent/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check the fit" })).toBeDisabled();
  });

  it("asks for a server first when there is none", async () => {
    open({}, []);
    expect(await screen.findByText("No servers yet")).toBeInTheDocument();
  });
});

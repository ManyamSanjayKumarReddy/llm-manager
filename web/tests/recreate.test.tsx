import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../src/api/client";
import type { ContainerSettings } from "../src/api/types";
import { App } from "../src/App";
import { changesFor, fromSettings } from "../src/features/servers/recreate";
import { mockApi, page, status, visit } from "./helpers";

const admin = { username: "root", role: "admin", csrf_token: "csrf-1" };
const box = { name: "box", gpu_count: 2, gpu_type: null, agent_url: "https://a", has_agent: true, models: [], created_at: "2026-01-01T00:00:00Z" };
const container = {
  name: "vllm-a", state: "running", running: true, status: "Up 3 hours", image: "vllm/vllm-openai:v0.10.2", port: 8026, gpus: [0],
  model: "org/model", restart_policy: "unless-stopped", exit_code: null, oom_killed: false, created_at: "2026-01-01T00:00:00Z",
  started_at: "2026-01-01T00:00:01Z", registered_as: "alpha", model_state: "asleep",
};
const settings: ContainerSettings = {
  name: "vllm-a", model: "org/model", image: "vllm/vllm-openai:v0.10.2", port: 8026, gpus: [0], cache_dir: "/root/.cache/huggingface",
  has_api_key: true, has_hf_token: false, max_model_len: 8192, max_num_seqs: 16, memory_share: 0.9, allow_long_context: false,
  tool_calling: false, tool_parser: "openai", auto_restart: true, extra_args: "--dtype auto", memory_gb: 32, cpus: null,
};
const host = {
  gpus: [], gpu_error: null, ram_total_mb: 64000, ram_available_mb: 20480, swap_total_mb: 0, swap_used_mb: 0,
  disk_total_gb: 900, disk_free_gb: 400, disk_path: "/root/.cache", cpu_count: 16, load_1m: 0.5,
};

describe("changesFor", () => {
  it("is empty when nothing was touched, so no key or token is ever resent", () => {
    expect(changesFor(settings, fromSettings(settings))).toEqual({});
  });
  it("sends only what differs, null for a cleared limit, and keys only when typed or removed", () => {
    const form = { ...fromSettings(settings), maxModelLen: "4096", memoryGb: "", extraArgs: " --dtype bfloat16 ", apiKey: "new-key", removeHfToken: true };
    // (no token is set, so "remove the token" asks for nothing)
    expect(changesFor(settings, form)).toEqual({ max_model_len: 4096, memory_gb: null, extra_args: "--dtype bfloat16", api_key: "new-key" });
    expect(changesFor({ ...settings, has_hf_token: true }, { ...fromSettings(settings), removeHfToken: true })).toEqual({ hf_token: null });
    expect(changesFor(settings, { ...fromSettings(settings), removeApiKey: true })).toEqual({ api_key: null });
  });
  it("ignores half-typed numbers instead of sending nonsense", () => {
    expect(changesFor(settings, { ...fromSettings(settings), maxModelLen: "", maxNumSeqs: "" })).toEqual({});
  });
});

describe("editing and recreating a container", () => {
  beforeEach(() => {
    visit("/servers");
    vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  });
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setCsrfToken(""); });

  const base = (more: Record<string, (init: RequestInit, q: URLSearchParams) => { status?: number; body?: unknown }> = {}) =>
    mockApi({
      "GET /api/auth/me": () => ({ body: admin }),
      "GET /api/status": () => ({ body: status }),
      "GET /api/servers": () => ({ body: [box] }),
      "GET /api/servers/box/host": () => ({ body: host }),
      "GET /api/servers/box/containers": (_, q) => ({ body: page([container], q) }),
      "GET /api/servers/box/containers/vllm-a/settings": () => ({ body: settings }),
      "POST /api/servers/box/containers/vllm-a/recreate/preview": () => ({ body: { command: "docker run -d \\\n  --name vllm-a" } }),
      ...more,
    });

  async function openEditor(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("button", { name: "Containers" }));
    await user.click(await screen.findByRole("button", { name: "Edit vllm-a" }));
    return within(await screen.findByRole("dialog", { name: "Edit container" }));
  }

  it("shows what the container has now, what is fixed, and the command, and waits for a change", async () => {
    base();
    const user = userEvent.setup();
    render(<App />);
    const dialog = await openEditor(user);
    expect(await dialog.findByLabelText("Longest context (tokens)")).toHaveValue(8192);
    expect(dialog.getByLabelText("Extra arguments")).toHaveValue("--dtype auto");
    expect(dialog.getByLabelText("Memory limit (GB)")).toHaveValue(32);
    expect(dialog.getByText(/The name, model, port and GPUs stay as they are/)).toBeInTheDocument();
    expect(dialog.getByPlaceholderText("Leave empty to keep the current key")).toBeInTheDocument();
    expect(dialog.queryByDisplayValue(/sk-/)).not.toBeInTheDocument(); // the key itself is never here
    await waitFor(() => { expect(dialog.getByLabelText("New container command")).toHaveTextContent("--name vllm-a"); });
    expect(dialog.getByRole("button", { name: "Recreate container" })).toBeDisabled();
  });

  it("sends only the changed fields, never the key that was left alone", async () => {
    const calls = base({ "POST /api/servers/box/containers/vllm-a/recreate": () => ({ body: container }) });
    const user = userEvent.setup();
    render(<App />);
    const dialog = await openEditor(user);
    const length = await dialog.findByLabelText("Longest context (tokens)");
    await user.clear(length);
    await user.type(length, "4096");
    await user.clear(dialog.getByLabelText("Memory limit (GB)"));
    await user.click(dialog.getByRole("button", { name: "Recreate container" }));

    await waitFor(() => { expect(calls.some((c) => c.key === "POST /api/servers/box/containers/vllm-a/recreate")).toBe(true); });
    const sent = calls.find((c) => c.key === "POST /api/servers/box/containers/vllm-a/recreate");
    expect(JSON.parse(sent?.init.body as string)).toEqual({ max_model_len: 4096, memory_gb: null });
    expect(await screen.findByText(/vllm-a was recreated; “alpha” is loading again/)).toBeInTheDocument();
    await waitFor(() => { expect(screen.queryByRole("dialog", { name: "Edit container" })).not.toBeInTheDocument(); });
  });

  it("replaces or removes the key, and the two choices exclude each other", async () => {
    const calls = base({ "POST /api/servers/box/containers/vllm-a/recreate": () => ({ body: container }) });
    const user = userEvent.setup();
    render(<App />);
    const dialog = await openEditor(user);
    const key = await dialog.findByLabelText("API key");
    await user.type(key, "brand-new-key");
    expect(dialog.getByLabelText("Remove the API key")).toBeDisabled();
    await user.click(dialog.getByRole("button", { name: "Recreate container" }));
    await waitFor(() => { expect(calls.some((c) => c.key.endsWith("/recreate"))).toBe(true); });
    expect(JSON.parse(calls.find((c) => c.key.endsWith("/recreate"))?.init.body as string)).toEqual({ api_key: "brand-new-key" });
  });

  it("explains a refused setting right away and does not allow recreating", async () => {
    base({ "POST /api/servers/box/containers/vllm-a/recreate/preview": (init) => (
      (JSON.parse(init.body as string) as { extra_args?: string }).extra_args === "--port 9"
        ? { status: 422, body: { detail: "extra arguments: --port is set by Wakeful and cannot be repeated" } }
        : { body: { command: "docker run -d" } }
    ) });
    const user = userEvent.setup();
    render(<App />);
    const dialog = await openEditor(user);
    const extra = await dialog.findByLabelText("Extra arguments");
    await user.clear(extra);
    await user.type(extra, "--port 9");
    expect(await dialog.findByText(/--port is set by Wakeful/)).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Recreate container" })).toBeDisabled();
  });

  it("keeps the dialog open and says why when the server refuses", async () => {
    base({ "POST /api/servers/box/containers/vllm-a/recreate": () => ({ status: 422, body: { detail: "alpha is awake with 2 running and 0 waiting request(s): wait until it is idle to recreate its container" } }) });
    const user = userEvent.setup();
    render(<App />);
    const dialog = await openEditor(user);
    await user.click(await dialog.findByLabelText("Tool calling"));
    await user.click(dialog.getByRole("button", { name: "Recreate container" }));
    expect(await screen.findByText(/wait until it is idle to recreate/)).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Edit container" })).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Recreate container" })).toBeEnabled(); // can be tried again
  });

  it("says so when the settings cannot be read back", async () => {
    base({ "GET /api/servers/box/containers/vllm-a/settings": () => ({ status: 422, body: { detail: "this container was not made with settings Wakeful can read back" } }) });
    const user = userEvent.setup();
    render(<App />);
    const dialog = await openEditor(user);
    expect(await dialog.findByText(/not made with settings Wakeful can read back/)).toBeInTheDocument();
    expect(dialog.queryByRole("button", { name: "Recreate container" })).not.toBeInTheDocument();
  });
});

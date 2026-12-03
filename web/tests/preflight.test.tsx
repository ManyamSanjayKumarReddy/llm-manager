import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../src/api/client";
import { App } from "../src/App";
import { mockApi, page, status, visit } from "./helpers";

const server = {
  name: "box", gpu_count: 2, gpu_type: null, agent_url: null, has_agent: false, tunnel: true,
  tunnel_connected: true, tunnel_last_seen: null, tunnel_agent_version: "1", verified_at: null, models: [], created_at: "2026-11-01T00:00:00Z",
};

describe("Add model: the server check", () => {
  beforeEach(() => {
    visit("/models");
    vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  });
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setCsrfToken(""); });

  it("flags a port that is taken, offers a free one, and holds back creating until it is fixed", async () => {
    mockApi({
      "GET /api/auth/me": () => ({ body: { username: "root", role: "admin", csrf_token: "c" } }),
      "GET /api/status": () => ({ body: status }),
      "GET /api/servers": () => ({ body: [server] }),
      "GET /api/models": (_, q) => ({ body: page([], q) }),
      "GET /api/servers/box/preflight": (_, q) => (q.get("port") === "8025"
        ? { body: { checked: true, ok: false, suggested_port: 8026, findings: [{ level: "error", code: "port", message: "Port 8025 is already used by the container other-vllm (not created by Wakeful)." }] } }
        : { body: { checked: true, ok: true, suggested_port: 8027, findings: [] } }),
    });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Add model/ }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Hugging Face model"), "openai/new-one");

    const check = await within(dialog).findByLabelText("Server check");
    expect(within(check).getByText(/other-vllm/)).toBeInTheDocument();
    await user.click(within(check).getByRole("button", { name: "Use port 8026" }));
    expect(within(dialog).getByLabelText("Port on that server")).toHaveValue(8026);
    await waitFor(() => { expect(within(dialog).queryByLabelText("Server check")).not.toBeInTheDocument(); });
  });

  it("says beside the switched-off button why the container cannot be created", async () => {
    let leftover = true;
    mockApi({
      "GET /api/auth/me": () => ({ body: { username: "root", role: "admin", csrf_token: "c" } }),
      "GET /api/status": () => ({ body: status }),
      "GET /api/servers": () => ({ body: [{ ...server, has_agent: true }] }),
      "GET /api/models": (_, q) => ({ body: page([], q) }),
      "GET /api/servers/box/preflight": () => ({
        body: leftover
          ? { checked: true, ok: false, suggested_port: 8026, findings: [{ level: "error", code: "name", message: "A container called new-one already exists on this server." }] }
          : { checked: true, ok: true, suggested_port: 8025, findings: [] },
      }),
    });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Add model/ }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Hugging Face model"), "openai/new-one");
    await within(dialog).findByLabelText("Server check");
    for (let i = 0; i < 5; i++) await user.click(within(dialog).getByRole("button", { name: /^Next/ }));

    expect(await within(dialog).findByText(/cannot create the container yet. A container called new-one already exists/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Create and register" })).toBeDisabled();

    leftover = false; // removed on the server; going back and forth asks again
    await user.click(within(dialog).getByRole("button", { name: "Back" }));
    await user.click(within(dialog).getByRole("button", { name: /^Next/ }));
    await waitFor(() => { expect(within(dialog).getByRole("button", { name: "Create and register" })).toBeEnabled(); });
    expect(within(dialog).queryByText(/cannot create the container yet/)).not.toBeInTheDocument();
  });

  it("does not ask when the server has no connected agent", async () => {
    const calls = mockApi({
      "GET /api/auth/me": () => ({ body: { username: "root", role: "admin", csrf_token: "c" } }),
      "GET /api/status": () => ({ body: status }),
      "GET /api/servers": () => ({ body: [{ ...server, tunnel_connected: false, tunnel: false }] }),
      "GET /api/models": (_, q) => ({ body: page([], q) }),
    });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Add model/ }));
    await screen.findByRole("dialog");
    expect(calls.some((c) => c.key.includes("preflight"))).toBe(false);
  });
});

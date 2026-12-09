import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../src/api/client";
import { App } from "../src/App";
import { mockApi, page, status, visit } from "./helpers";

const admin = { username: "root", role: "admin", csrf_token: "c" };
const key = (extra: Record<string, unknown> = {}) => ({
  id: "k1", label: "ci", prefix: "lm_abcdefg", created_at: "2026-01-01T00:00:00Z", last_used_at: null,
  revoked_at: null, allowed_models: ["gpt-oss-20b"], rpm_limit: 10, created_by: "root", can_reveal: true, ...extra,
});

describe("editing and showing API keys", () => {
  beforeEach(() => {
    visit("/api-keys");
    vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  });
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setCsrfToken(""); });

  const base = (keys: unknown[], more: Record<string, (init: RequestInit) => { status?: number; body?: unknown }> = {}) =>
    mockApi({
      "GET /api/auth/me": () => ({ body: admin }),
      "GET /api/status": () => ({ body: status }),
      "GET /api/keys": (_, q) => ({ body: page(keys, q) }),
      ...more,
    });

  async function openEdit(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    return within(await screen.findByRole("dialog", { name: "Edit key" }));
  }

  it("sends only what changed, and lifts the model restriction when none is ticked", async () => {
    const calls = base([key()], { "PATCH /api/keys/k1": () => ({ body: key() }) });
    const user = userEvent.setup();
    render(<App />);
    const dialog = await openEdit(user);
    expect(dialog.getByLabelText("Label")).toHaveValue("ci");
    expect(dialog.getByLabelText("gpt-oss-20b")).toBeChecked();

    await user.click(dialog.getByLabelText("gpt-oss-20b")); // none ticked: all models
    await user.clear(dialog.getByLabelText("Requests per minute"));
    await user.type(dialog.getByLabelText("Requests per minute"), "25");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));

    await waitFor(() => { expect(calls.some((c) => c.key === "PATCH /api/keys/k1")).toBe(true); });
    const patch = calls.find((c) => c.key === "PATCH /api/keys/k1");
    expect(JSON.parse(patch?.init.body as string)).toEqual({ allowed_models: null, rpm_limit: 25 });
    expect(await screen.findByText(/updated. It applies from the next request/)).toBeInTheDocument();
  });

  it("sends nothing when nothing changed", async () => {
    const calls = base([key()]);
    const user = userEvent.setup();
    render(<App />);
    const dialog = await openEdit(user);
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await waitFor(() => { expect(screen.queryByRole("dialog", { name: "Edit key" })).not.toBeInTheDocument(); });
    expect(calls.some((c) => c.key.startsWith("PATCH"))).toBe(false);
  });

  it("shows the server's reason when a change is refused", async () => {
    base([key()], { "PATCH /api/keys/k1": () => ({ status: 422, body: { detail: "unknown model(s): nope" } }) });
    const user = userEvent.setup();
    render(<App />);
    const dialog = await openEdit(user);
    await user.type(dialog.getByLabelText("Label"), "x");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/unknown model/)).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Edit key" })).toBeInTheDocument(); // still open
  });

  it("offers Show key only for keys that are kept, and shows the whole key", async () => {
    const calls = base([key(), key({ id: "k2", label: "old", can_reveal: false }), key({ id: "k3", label: "gone", revoked_at: "2026-02-01T00:00:00Z", can_reveal: false })], {
      "POST /api/keys/k1/reveal": () => ({ body: { token: "lm_the-whole-key" } }),
    });
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("old");
    expect(screen.getAllByRole("button", { name: "Show key" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Edit" })).toHaveLength(2); // not for the revoked one
    expect(calls.some((c) => c.key.endsWith("/reveal"))).toBe(false); // nothing is fetched until asked

    await user.click(screen.getByRole("button", { name: "Show key" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Key" }));
    expect(dialog.getByText("lm_the-whole-key")).toBeInTheDocument();
    expect(dialog.getByText(/audit log/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Close" }));
    await waitFor(() => { expect(screen.queryByText("lm_the-whole-key")).not.toBeInTheDocument(); });
  });

  it("says why a key cannot be shown", async () => {
    base([key()], { "POST /api/keys/k1/reveal": () => ({ status: 422, body: { detail: "keys are not being kept: set KEY_ENCRYPTION_SECRET" } }) });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Show key" }));
    expect(await screen.findByText(/KEY_ENCRYPTION_SECRET/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Key" })).not.toBeInTheDocument();
  });
});

import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../src/api/client";
import { App } from "../src/App";
import { mockApi, page, status, visit } from "./helpers";

const admin = { username: "root", role: "admin", csrf_token: "c" };
const token = (extra: Record<string, unknown> = {}) => ({
  id: "t1", label: "assistant", prefix: "wka_abcdef", created_at: "2026-12-01T00:00:00Z", last_used_at: null,
  revoked_at: null, created_by: "root", ...extra,
});

describe("access tokens", () => {
  beforeEach(() => {
    visit("/mcp");
    vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  });
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setCsrfToken(""); });

  const base = (list: () => unknown[], more: Record<string, (init: RequestInit) => { status?: number; body?: unknown }> = {}) =>
    mockApi({
      "GET /api/auth/me": () => ({ body: admin }),
      "GET /api/status": () => ({ body: status }),
      "GET /api/keys": (_, q) => ({ body: page([], q) }),
      "GET /api/access-tokens": () => ({ body: list() }),
      ...more,
    });

  it("creates a read-only token and shows it once", async () => {
    let list: unknown[] = [];
    const calls = base(() => list, {
      "POST /api/access-tokens": () => {
        list = [token()];
        return { status: 201, body: { ...token(), token: "wka_the-secret-value" } };
      },
    });
    const user = userEvent.setup();
    render(<App />);
    const section = await screen.findByRole("region", { name: "Access tokens" });
    await user.type(within(section).getByLabelText("Token name"), "assistant");
    await user.click(within(section).getByRole("button", { name: "Create token" }));
    expect(await within(section).findByText("wka_the-secret-value")).toBeInTheDocument();
    expect(JSON.parse(calls.find((c) => c.key === "POST /api/access-tokens")?.init.body as string)).toEqual({ label: "assistant" });
    await user.click(within(section).getByRole("button", { name: "Done" }));
    expect(within(section).queryByText("wka_the-secret-value")).not.toBeInTheDocument();
    expect(within(section).getByText("wka_abcdef…")).toBeInTheDocument();
  });

  it("revokes a token only after a confirmation", async () => {
    let list: unknown[] = [token()];
    const calls = base(() => list, {
      "DELETE /api/access-tokens/t1": () => {
        list = [token({ revoked_at: "2026-12-02T00:00:00Z" })];
        return { status: 204 };
      },
    });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Revoke token" }));
    expect(calls.some((c) => c.key === "DELETE /api/access-tokens/t1")).toBe(false);
    await user.click(screen.getByRole("button", { name: "Yes, revoke" }));
    await waitFor(() => { expect(screen.getByText("revoked")).toBeInTheDocument(); });
  });

  it("fills the new token into the setup text for either kind of assistant", async () => {
    base(() => [], { "POST /api/access-tokens": () => ({ status: 201, body: { ...token(), token: "wka_the-secret-value" } }) });
    const user = userEvent.setup();
    render(<App />);
    const setup = await screen.findByLabelText("Setup");
    expect(setup).toHaveTextContent(`claude mcp add --transport http wakeful ${window.location.origin}/api/mcp`);
    expect(setup).toHaveTextContent("Authorization: Bearer wka_YOUR_TOKEN");
    expect(setup).not.toHaveTextContent("uv run"); // nothing to install
    await user.type(screen.getByLabelText("Token name"), "assistant");
    await user.click(screen.getByRole("button", { name: "Create token" }));
    await waitFor(() => { expect(screen.getByLabelText("Setup")).toHaveTextContent("Authorization: Bearer wka_the-secret-value"); });
    expect(screen.getByLabelText("Token to check")).toHaveValue("wka_the-secret-value");
    await user.click(screen.getByRole("button", { name: "JSON config" }));
    expect(screen.getByLabelText("Setup")).toHaveTextContent('"Authorization": "Bearer wka_the-secret-value"');
  });

  it("checks a token with only the token, and says what it can read", async () => {
    let good = true;
    const calls = base(() => [token()], {
      "GET /api/read/status": () => (good ? { body: status } : { status: 401, body: { detail: "invalid access token" } }),
      "GET /api/read/servers": () => ({ body: [{ name: "edge" }, { name: "spare" }] }),
    });
    const user = userEvent.setup();
    render(<App />);
    await user.type(await screen.findByLabelText("Token to check"), "wka_abc");
    await user.click(screen.getByRole("button", { name: "Check connection" }));
    expect(await screen.findByText(/Working\./)).toBeInTheDocument();
    expect(screen.getByText(/Working\./).parentElement).toHaveTextContent("2 servers");
    const sent = calls.find((c) => c.key === "GET /api/read/status")?.init;
    expect(new Headers(sent?.headers).get("authorization")).toBe("Bearer wka_abc");
    expect(sent?.credentials).toBe("omit"); // the session is not what is being tested
    await waitFor(() => { expect(calls.filter((c) => c.key === "GET /api/access-tokens").length).toBeGreaterThan(1); }); // "last used" is read again

    good = false;
    await user.click(screen.getByRole("button", { name: "Check connection" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("refused this token");
    expect(screen.getByRole("navigation", { name: "Sections" })).toBeInTheDocument(); // a bad token does not sign you out
  });
});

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
    visit("/api-keys");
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
});

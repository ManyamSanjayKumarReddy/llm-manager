import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../src/api/client";
import { App } from "../src/App";
import { emptyOverview, mockApi, openPage, overview, page, status, visit } from "./helpers";

const admin = { username: "root", role: "admin", csrf_token: "csrf-1" };
const viewer = { ...admin, role: "viewer" };
const notLoggedIn = () => ({ status: 401, body: { detail: "not logged in" } });
const base = {
  "GET /api/auth/me": () => ({ body: admin }),
  "GET /api/status": () => ({ body: status }),
  "GET /api/overview": (_: RequestInit, q: URLSearchParams) => ({ body: overview(Number(q.get("hours"))) }),
  "GET /api/events": (_: RequestInit, q: URLSearchParams) => ({ body: page([], q) }),
};

beforeEach(() => {
  visit("/overview");
  vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setCsrfToken("");
});

describe("sign-in", () => {
  beforeEach(() => {
    visit("/signin"); // "Sign in" on the landing page leads here
  });

  it("shows the login page when there is no session", async () => {
    mockApi({ "GET /api/auth/me": notLoggedIn });
    render(<App />);
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("shows the server's message for a wrong password and clears the field", async () => {
    mockApi({
      "GET /api/auth/me": notLoggedIn,
      "POST /api/auth/login": () => ({ status: 401, body: { detail: "Invalid credentials, or too many attempts." } }),
    });
    const user = userEvent.setup();
    render(<App />);
    await user.type(await screen.findByLabelText("Username"), "root");
    await user.type(screen.getByLabelText("Password"), "wrong-password-1");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid credentials");
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });

  it("opens the overview after signing in and signs out with the CSRF token", async () => {
    const calls = mockApi({
      ...base,
      "GET /api/auth/me": notLoggedIn,
      "POST /api/auth/login": () => ({ body: admin }),
      "POST /api/auth/logout": () => ({ status: 204 }),
    });
    const user = userEvent.setup();
    render(<App />);
    await user.type(await screen.findByLabelText("Username"), "root");
    await user.type(screen.getByLabelText("Password"), "a-long-passphrase");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("region", { name: "Right now" })).toHaveTextContent("1 of 2models awake");
    expect(screen.getByText("root")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    const logout = calls.find((c) => c.key === "POST /api/auth/logout");
    expect((logout?.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("csrf-1");
  });

  it("returns to the sign-in page when the session ends", async () => {
    visit("/overview");
    mockApi({ ...base, "GET /api/status": notLoggedIn });
    render(<App />);
    expect(await screen.findByLabelText("Password")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/signin");
  });
});

describe("live status", () => {
  beforeEach(() => { visit("/live"); });

  it("lists the configured models with their state and GPUs", async () => {
    mockApi(base);
    render(<App />);
    const awake = (await screen.findByRole("heading", { name: "gpt-oss-20b" })).closest("article");
    expect(awake).not.toBeNull();
    expect(within(awake as HTMLElement).getByText("awake")).toBeInTheDocument();
    expect(within(awake as HTMLElement).getByText("GPU 1")).toBeInTheDocument();
    const asleep = screen.getByRole("heading", { name: "qwen3-vl-8b" }).closest("article");
    expect(within(asleep as HTMLElement).getByText("asleep")).toBeInTheDocument();
    // vLLM's prefix cache since the container started; a model that does not report it shows nothing
    expect(within(awake as HTMLElement).getByText("Cache hits").closest("div")).toHaveTextContent("25%");
    expect(within(asleep as HTMLElement).queryByText("Cache hits")).toBeNull();
  });

  it("says so when no models are configured", async () => {
    mockApi({ ...base, "GET /api/status": () => ({ body: { ...status, models: {}, gpus: {} } }) });
    render(<App />);
    expect(await screen.findByText("No models yet")).toBeInTheDocument();
  });

  it("shows server text as text, never as markup", async () => {
    const hostile = { ...status, models: { "<img src=x onerror=alert(1)>": status.models["gpt-oss-20b"] }, gpus: {}, events: [] };
    mockApi({ ...base, "GET /api/status": () => ({ body: hostile }) });
    const { container } = render(<App />);
    expect(await screen.findByRole("heading", { name: "<img src=x onerror=alert(1)>" })).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });
});

describe("roles", () => {
  it("hides admin pages from viewers", async () => {
    mockApi({ ...base, "GET /api/auth/me": () => ({ body: viewer }) });
    render(<App />);
    const nav = await screen.findByRole("navigation", { name: "Sections" });
    for (const shown of ["Overview", "Live status", "History", "Connect", "Account"]) expect(within(nav).getByRole("link", { name: shown })).toBeInTheDocument();
    for (const hidden of ["Servers", "Models", "Will it fit?", "Usage", "API keys", "MCP", "Users", "Audit"]) expect(within(nav).queryByRole("link", { name: hidden })).not.toBeInTheDocument();
  });

  it("sends a viewer who opens an admin address to the overview", async () => {
    visit("/users");
    mockApi({ ...base, "GET /api/auth/me": () => ({ body: viewer }) });
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
  });
});

describe("overview", () => {
  it("sums up traffic, speed and GPU time, then shows them model by model", async () => {
    mockApi(base);
    render(<App />);
    const tile = async (name: string) => await screen.findByRole("group", { name });
    expect(await tile("Requests")).toHaveTextContent("71 failed (14.3%)");
    expect(await tile("Time to first token")).toHaveTextContent("2.1 smodel itself 180 ms · 95% within 2.4 s");
    expect(await tile("Output speed")).toHaveTextContent("63 tokens/s");
    expect(await tile("Answer time")).toHaveTextContent("1.2 swhole answer · 95% within 1.5 s");
    expect(await tile("Tokens")).toHaveTextContent("12K9K in · 3K out");
    expect(await tile("GPU time")).toHaveTextContent("20m 0s25% of it serving requests");

    const [speed, took] = screen.getAllByRole("table").filter((t) => t.classList.contains("cards")) as [HTMLElement, HTMLElement];
    const cells = (table: HTMLElement, row: number) => [...(within(table).getAllByRole("row")[row] as HTMLElement).querySelectorAll("td")].map((c) => c.textContent);
    expect(cells(speed, 1)).toEqual(["gpt-oss-20bawake", "7", "1 · 14.3%", "2.1 smodel 180 ms", "63 t/s", "1.2 s95% 1.5 s", "900 ms", "950 msawake 160 ms"]);
    expect(cells(took, 1)).toEqual(["gpt-oss-20bawake", "20m 0s", "10m 0s", "2m 30s", "25%", "9K", "40%", "3K"]);
    expect(cells(speed, 2).slice(0, 3)).toEqual(["retiredno longer registered", "0", "0"]);
    expect(cells(speed, 2).at(-1)).toBe("–"); // never met asleep in this range
    expect(cells(took, 2)[6]).toBe("–"); // vLLM said nothing about its cache
    // the charts can be read without a mouse
    expect(screen.getAllByRole("button", { name: /: 5 requests, 1 failed$/ })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /: no streamed requests$/ })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /: 20m 0s GPU time, 5m 0s serving requests$/ })).toHaveLength(1);
  });

  it("asks again for everything when another range is chosen", async () => {
    const calls = mockApi(base);
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "7 days" }));
    expect(await screen.findByText("Everything below covers the last 7 days (UTC days).")).toBeInTheDocument();
    await waitFor(() => { expect(calls.some((c) => c.key === "GET /api/overview" && c.query.get("hours") === "168")).toBe(true); });
    expect(await screen.findByRole("group", { name: "Requests" })).toBeInTheDocument();
  });

  it("says so when nothing happened in the range", async () => {
    mockApi({ ...base, "GET /api/overview": () => ({ body: emptyOverview }) });
    render(<App />);
    expect(await screen.findByText("No traffic in this range")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Requests" })).not.toBeInTheDocument();
  });

  it("leads to the live status", async () => {
    mockApi(base);
    const user = userEvent.setup();
    render(<App />);
    await user.click(within(await screen.findByRole("region", { name: "Right now" })).getByRole("link", { name: "Live status" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Live status" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/live");
  });
});

describe("history", () => {
  it("shows the wake and sleep events", async () => {
    mockApi({ ...base, "GET /api/events": (_, q) => ({ body: page([{ t: 1_700_000_000, model: "gpt-oss-20b", kind: "woke", detail: "0.81s" }], q) }) });
    const user = userEvent.setup();
    render(<App />);
    await openPage(user, "History");
    expect(await screen.findByRole("cell", { name: "0.81s" })).toBeInTheDocument();
    expect(screen.queryByText("Per model")).not.toBeInTheDocument();
  });
});

describe("api keys", () => {
  const created = {
    id: "k1", label: "ci", prefix: "lm_abcdefg", created_at: "2026-01-01T00:00:00Z", last_used_at: null,
    revoked_at: null, allowed_models: ["gpt-oss-20b"], rpm_limit: 10, created_by: "root", token: "lm_secret-token-value",
  };

  it("shows a new token once, then only its prefix", async () => {
    let keys: unknown[] = [];
    const calls = mockApi({
      ...base,
      "GET /api/keys": (_, q) => ({ body: page(keys, q) }),
      "POST /api/keys": () => {
        keys = [{ ...created, token: undefined }];
        return { status: 201, body: created };
      },
    });
    const user = userEvent.setup();
    render(<App />);
    await openPage(user, "API keys");
    await user.type(await screen.findByLabelText("Label"), "ci");
    await user.type(screen.getByLabelText("Requests per minute"), "10");
    await user.click(await screen.findByLabelText("gpt-oss-20b"));
    await user.click(screen.getByRole("button", { name: "Create key" }));

    expect(await screen.findByText("lm_secret-token-value")).toBeInTheDocument();
    expect(screen.getByText(/shown only once/)).toBeInTheDocument();
    const post = calls.find((c) => c.key === "POST /api/keys");
    expect(JSON.parse(post?.init.body as string)).toEqual({ label: "ci", allowed_models: ["gpt-oss-20b"], rpm_limit: 10 });

    await user.click(screen.getByRole("button", { name: "I have saved it" }));
    await waitFor(() => { expect(screen.queryByText("lm_secret-token-value")).not.toBeInTheDocument(); });
    expect(screen.getByText("lm_abcdefg…")).toBeInTheDocument();
  });

  it("hides revoked keys on request and remembers the choice", async () => {
    window.localStorage.clear();
    const active = { ...created, id: "k1", label: "live-key", token: undefined };
    const revoked = { ...created, id: "k2", label: "old-key", prefix: "lm_old", revoked_at: "2026-02-01T00:00:00Z", token: undefined };
    const calls = mockApi({
      ...base,
      "GET /api/keys": (_, q) => ({ body: page(q.get("status") === "active" ? [active] : [active, revoked], q) }),
    });
    const user = userEvent.setup();
    const { unmount } = render(<App />);
    await openPage(user, "API keys");
    expect(await screen.findByText("old-key")).toBeInTheDocument();

    await user.click(screen.getByRole("switch", { name: "Hide revoked" }));
    await waitFor(() => { expect(screen.queryByText("old-key")).not.toBeInTheDocument(); });
    expect(screen.getByText("live-key")).toBeInTheDocument();
    expect(calls.some((c) => c.key === "GET /api/keys" && c.query.get("status") === "active")).toBe(true);

    unmount();
    render(<App />);
    await openPage(user, "API keys");
    expect(await screen.findByRole("switch", { name: "Hide revoked" })).toBeChecked();
    window.localStorage.clear();
  });
});

describe("users", () => {
  it("creates an account and cannot disable yourself", async () => {
    const me = { id: "u1", username: "root", role: "admin", is_active: true, created_at: "2026-01-01T00:00:00Z", last_login_at: null, locked: false };
    const alice = { ...me, id: "u2", username: "alice", role: "viewer" };
    let users = [me];
    const calls = mockApi({
      ...base,
      "GET /api/users": (_, q) => ({ body: page(users, q) }),
      "POST /api/users": () => {
        users = [me, alice];
        return { status: 201, body: alice };
      },
    });
    const user = userEvent.setup();
    render(<App />);
    await openPage(user, "Users");
    const rootRow = (await screen.findByRole("cell", { name: /root/ })).closest("tr") as HTMLElement;
    expect(within(rootRow).queryByRole("button", { name: "Disable" })).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Username"), "alice");
    await user.type(screen.getByLabelText("Initial password"), "a-long-passphrase");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("cell", { name: "alice" })).toBeInTheDocument();
    const post = calls.find((c) => c.key === "POST /api/users");
    expect(JSON.parse(post?.init.body as string)).toEqual({ username: "alice", password: "a-long-passphrase", role: "viewer" });
  });
});

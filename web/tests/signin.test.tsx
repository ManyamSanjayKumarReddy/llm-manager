import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../src/api/client";
import { App } from "../src/App";
import { mockApi, visit } from "./helpers";

const refused = (wait: number, detail = "Too many failed sign-in attempts.") => ({ status: 429, body: { detail }, headers: { "Retry-After": String(wait) } });
const base = { "GET /api/auth/me": () => ({ status: 401, body: { detail: "not logged in" } }) };

describe("signing in when it is paused", () => {
  beforeEach(() => {
    visit("/signin");
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
  });
  afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setCsrfToken(""); });

  async function attempt(username = "admin") {
    const user = userEvent.setup();
    render(<App />);
    await user.type(await screen.findByLabelText("Username"), username);
    await user.type(screen.getByLabelText("Password"), "wrong-password-1");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    return user;
  }

  it("says at what time sign-in works again and counts down", async () => {
    mockApi({ ...base, "POST /api/auth/login": () => refused(900) });
    const before = Date.now();
    const user = await attempt();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Too many failed sign-in attempts.");
    const at = new Date(Math.ceil((before + 900_000) / 60_000) * 60_000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    expect(alert.textContent).toMatch(/You can sign in again at .+/);
    expect([at, new Date(Math.ceil((Date.now() + 900_000) / 60_000) * 60_000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })].some((t) => alert.textContent.includes(t))).toBe(true);
    expect(screen.getByText(/Time left: 1[45] min/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeDisabled();

    await user.clear(screen.getByLabelText("Username")); // someone else may still sign in here
    await user.type(screen.getByLabelText("Username"), "bob");
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("allows another try once the time is up", async () => {
    mockApi({ ...base, "POST /api/auth/login": () => refused(3) });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "admin" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong-password-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });

  it("tells a limit on the network apart from a locked name", async () => {
    mockApi({ ...base, "POST /api/auth/login": () => refused(40, "Too many requests.") });
    await attempt();
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many attempts from your network.");
    expect(screen.queryByText(/end the wait sooner/)).not.toBeInTheDocument();
  });

  it("keeps the plain message for a wrong password", async () => {
    mockApi({ ...base, "POST /api/auth/login": () => ({ status: 401, body: { detail: "Invalid credentials, or too many attempts. Try again later." } }) });
    await attempt();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid credentials");
    expect(screen.queryByText(/Time left/)).not.toBeInTheDocument();
  });

  it("is listed by no search engine, unlike the front page", async () => {
    mockApi(base);
    vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
    const user = userEvent.setup();
    render(<App />);
    await screen.findByLabelText("Password");
    const robots = () => document.querySelector('meta[name="robots"]')?.getAttribute("content");
    expect(robots()).toBe("noindex, nofollow");
    await user.click(screen.getByRole("link", { name: "Back to home" }));
    await screen.findByRole("heading", { level: 1, name: /Run more models/ });
    expect(robots()).toBe("index, follow");
  });
});

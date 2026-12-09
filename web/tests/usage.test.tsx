import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../src/api/client";
import { App } from "../src/App";
import { compact, dayLabel } from "../src/lib/format";
import { mockApi, status, visit } from "./helpers";

const totals = (requests: number, prompt: number, completion: number, errors = 0) => ({
  requests, errors, prompt_tokens: prompt, completion_tokens: completion, total_tokens: prompt + completion,
  cached_tokens: 0, cache_checked_tokens: 0,
});
const day = (d: string, t: ReturnType<typeof totals>) => ({ day: d, ...t });
const hour = (h: string, t: ReturnType<typeof totals>) => ({ hour: h, ...t });
const key = (id: string, label: string, t: ReturnType<typeof totals>, extra: Record<string, unknown> = {}) => ({
  id, label, prefix: `lm_${label.slice(0, 4)}`, revoked: false, last_used_at: "2026-11-13T09:00:00Z", ...t, ...extra,
});

describe("number formats", () => {
  it("shortens big numbers and keeps small ones whole", () => {
    expect([0, 999, 1000, 1234, 15_200, 999_999, 3_400_000, 2_500_000_000].map(compact))
      .toEqual(["0", "999", "1K", "1.2K", "15.2K", "1000K", "3.4M", "2.5B"]);
    expect(dayLabel("2026-11-13")).toBe("Nov 13");
  });
});

describe("Usage screen", () => {
  const admin = { username: "root", role: "admin", csrf_token: "csrf-1" };
  const usage = {
    days: 30,
    totals: totals(14, 9000, 3000, 1),
    daily: [day("2026-11-12", totals(4, 1000, 500)), day("2026-11-13", totals(10, 8000, 2500, 1))],
    keys: [
      key("k1", "alpha", totals(10, 8000, 2500, 1)),
      key("k2", "beta", totals(4, 1000, 500), { revoked: true }),
      key("k3", "quiet", totals(0, 0, 0), { last_used_at: null }),
    ],
    models: [
      { model: "gpt-oss-20b", ...totals(12, 8500, 2800, 1) },
      { model: "qwen3-vl-8b", ...totals(2, 500, 200) },
    ],
  };

  beforeEach(() => {
    window.localStorage.clear();
    visit("/usage");
    vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
    HTMLDialogElement.prototype.showModal = function showModal() { this.setAttribute("open", ""); };
    HTMLDialogElement.prototype.close = function close() { this.removeAttribute("open"); };
  });
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setCsrfToken(""); });

  const api = (extra: Record<string, unknown> = {}) => ({
    "GET /api/auth/me": () => ({ body: admin }),
    "GET /api/status": () => ({ body: status }),
    "GET /api/usage": () => ({ body: usage }),
    ...extra,
  });

  it("opens on the past 24 hours with the big total, the totals, the types and the models", async () => {
    const calls = mockApi(api());
    render(<App />);
    await screen.findByText("Tokens by type");
    const query = calls.find((c) => c.key === "GET /api/usage")?.query;
    expect(query?.get("days")).toBe("1");
    expect(query?.get("hours")).toBe("24");
    expect(document.querySelector(".usage-hero .big")).toHaveTextContent("12K");
    expect(screen.getByText(/2 requests? · 2 keys used · 7.1% failed|14 requests · 2 keys used · 7.1% failed/)).toBeInTheDocument();
    const top = document.querySelector(".top-models") as HTMLElement;
    expect(within(top).getByText("gpt-oss-20b").closest("li")).toHaveTextContent("11.3K");
    expect(screen.getByText("Processed tokens").closest(".stat")).toHaveTextContent("12K");
    expect(screen.getByText("Uncached input").closest(".stat")).toHaveTextContent("9K");
    expect(screen.getByText("Output", { selector: ".label" }).closest(".stat")).toHaveTextContent("3K");
    expect(screen.getByRole("img", { name: "Input 9,000, Cache read 0, Output 3,000" })).toBeInTheDocument();
    // the chart is readable without a mouse
    expect(screen.getByRole("button", { name: "Nov 13: 10,500 tokens, 10 requests" })).toBeInTheDocument();
    expect(screen.getByText("Show as a table")).toBeInTheDocument();
  });

  it("draws the past 24 hours hour by hour", async () => {
    mockApi(api({
      "GET /api/usage": () => ({
        body: {
          ...usage,
          days: 1,
          hours: 24,
          daily: [],
          hourly: [hour("2026-11-13T08:00:00Z", totals(1, 100, 20)), hour("2026-11-13T09:00:00Z", totals(3, 1500, 480))],
        },
      }),
    }));
    render(<App />);
    expect(await screen.findByText("Hourly processed tokens")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /: 1,980 tokens, 3 requests$/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Hour" })).toBeInTheDocument();
  });

  it("lists each model, and the biggest key first", async () => {
    mockApi(api());
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Tokens by type");
    const models = screen.getByText("Breakdown").closest("section") as HTMLElement;
    expect(within(models).getByText("qwen3-vl-8b")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "API key" }));
    const rows = within(models).getAllByRole("row").slice(1);
    expect(rows.map((r) => within(r).getByRole("button").textContent)).toEqual(["alphalm_alph…", "betalm_beta… · revoked", "quietlm_quie…"]);
    expect(within(rows[2] as HTMLElement).getByText("never")).toBeInTheDocument();
  });

  it("shows how much of the prompts vLLM read from its cache, and says when it did not report", async () => {
    const cached = { cached_tokens: 3400, cache_checked_tokens: 8500 };
    mockApi(api({
      "GET /api/usage": () => ({
        body: {
          ...usage,
          totals: { ...usage.totals, ...cached },
          keys: usage.keys.map((k, i) => (i === 0 ? { ...k, ...cached } : k)),
          models: usage.models.map((m, i) => (i === 0 ? { ...m, ...cached } : m)),
        },
      }),
    }));
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Tokens by type");
    const stat = screen.getByText("Prompt cache hits").closest(".stat") as HTMLElement;
    expect(stat).toHaveTextContent("40%");
    expect(stat).toHaveTextContent("3.4K read · 5.1K written");
    expect(stat).toHaveAttribute("title", "3,400 prompt tokens read from the cache, 5,100 computed and written to it");
    expect(screen.getByText("Cached input").closest(".stat")).toHaveTextContent("3.4K");
    expect(screen.getByText("Uncached input").closest(".stat")).toHaveTextContent("5.6K");
    expect(screen.getByRole("img", { name: "Input 5,600, Cache read 3,400, Output 3,000" })).toBeInTheDocument();
    const models = screen.getByText("Breakdown").closest("section") as HTMLElement;
    const qwen = within(models).getByText("qwen3-vl-8b").closest("tr") as HTMLElement;
    expect(within(qwen).getAllByRole("cell").at(-1)).toHaveTextContent("–");
    await user.click(screen.getByRole("button", { name: "API key" }));
    const [alpha, beta] = within(models).getAllByRole("row").slice(1) as [HTMLElement, HTMLElement];
    expect(within(alpha).getAllByRole("cell").find((c) => c.dataset.label === "Cache hits")).toHaveTextContent("40%");
    const unknown = within(beta).getAllByRole("cell").find((c) => c.dataset.label === "Cache hits") as HTMLElement;
    expect(unknown).toHaveTextContent("–");
    expect(unknown.title).toMatch(/--enable-prompt-tokens-details/);
  });

  it("hides revoked keys from the key table on request", async () => {
    mockApi(api());
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Tokens by type");
    await user.click(screen.getByRole("button", { name: "API key" }));
    const section = screen.getByText("Breakdown").closest("section") as HTMLElement;
    expect(within(section).getByText("beta")).toBeInTheDocument();

    await user.click(within(section).getByRole("switch", { name: "Hide revoked" }));
    expect(within(section).queryByText("beta")).not.toBeInTheDocument();
    expect(within(section).getByText("alpha")).toBeInTheDocument();
    expect(within(section).getByText("2 keys · 1 revoked hidden")).toBeInTheDocument();
    // totals are unchanged: the revoked key's tokens still happened
    expect(screen.getByText("Processed tokens").closest(".stat")).toHaveTextContent("12K");
    expect(window.localStorage.getItem("wakeful.keys.hideRevoked")).toBe("1");
  });

  it("changes the range and opens one key's usage", async () => {
    const calls = mockApi(api({
      "GET /api/usage/keys/k1": () => ({ body: { key: usage.keys[0], days: 30, daily: usage.daily, models: [usage.models[0]] } }),
    }));
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Tokens by type");
    await user.click(screen.getByRole("button", { name: "7 days" }));
    await waitFor(() => { expect(calls.some((c) => c.key === "GET /api/usage" && c.query.get("days") === "7" && c.query.get("hours") === null)).toBe(true); });
    await user.click(screen.getByRole("button", { name: "API key" }));
    await user.click(await screen.findByRole("button", { name: "Usage of alpha" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("By model")).toBeInTheDocument();
    expect(within(dialog).getByText("10,500", { selector: "b" })).toBeInTheDocument(); // exact total tokens of the key
    expect(calls.some((c) => c.key === "GET /api/usage/keys/k1" && c.query.get("days") === "7")).toBe(true);
  });

  it("asks one key's usage for the same hours as the page", async () => {
    const calls = mockApi(api({
      "GET /api/usage/keys/k1": () => ({ body: { key: usage.keys[0], days: 1, hours: 24, daily: [], hourly: [hour("2026-11-13T09:00:00Z", totals(1, 100, 20))], models: [usage.models[0]] } }),
    }));
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Tokens by type");
    await user.click(screen.getByRole("button", { name: "API key" }));
    await user.click(await screen.findByRole("button", { name: "Usage of alpha" }));
    await screen.findByRole("dialog");
    await waitFor(() => { expect(calls.some((c) => c.key === "GET /api/usage/keys/k1" && c.query.get("hours") === "24")).toBe(true); });
  });

  it("says so when nothing was called yet", async () => {
    mockApi(api({
      "GET /api/usage": () => ({ body: { days: 30, totals: totals(0, 0, 0), daily: [day("2026-11-13", totals(0, 0, 0))], keys: [], models: [] } }),
    }));
    const user = userEvent.setup();
    render(<App />);
    expect(await screen.findByText("No requests in this period")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "API key" }));
    expect(screen.getByText(/No API keys yet/)).toBeInTheDocument();
  });
});

import { screen, within } from "@testing-library/react";
import { vi } from "vitest";

/** Put the address bar at ``path`` (before rendering), without reloading. */
export function visit(path: string): void {
  window.history.replaceState(null, "", path);
}


type Handler = (init: RequestInit, query: URLSearchParams) => { status?: number; body?: unknown; headers?: Record<string, string> };

/** Replace ``fetch`` with a router keyed by "METHOD /path"; records every call. */
export function mockApi(routes: Record<string, Handler>) {
  const calls: { key: string; init: RequestInit; query: URLSearchParams }[] = [];
  const fetchMock = vi.fn((input: RequestInfo | URL, init: RequestInit = {}) => {
    const path = typeof input === "string" ? input : input instanceof URL ? input.pathname : input.url;
    const [pathname = path, search = ""] = path.split("?");
    const key = `${init.method ?? "GET"} ${pathname}`;
    calls.push({ key, init, query: new URLSearchParams(search) });
    const handler = routes[key];
    if (!handler) return Promise.resolve(new Response(JSON.stringify({ detail: `unmocked ${key}` }), { status: 500 }));
    const { status = 200, body, headers } = handler(init, new URLSearchParams(search));
    return Promise.resolve(
      status === 204 ? new Response(null, { status }) : new Response(JSON.stringify(body ?? {}), { status, ...(headers ? { headers } : {}) }),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

const model = (state: string, gpus: number[], extra: Record<string, unknown> = {}) => ({
  state, gpus, inflight: 0, waiting: 0, idle_s: 0, sleeps_after_s: 600, sleeps_in_s: null,
  requests: 0, errors: 0, rejected: 0, wakes: 0, sleeps: 0, last_wake_s: null, avg_wake_s: null,
  waits: 0, avg_wait_s: null, max_wait_s: null, ...extra,
});

export const status = {
  uptime_s: 125,
  models: {
    "gpt-oss-20b": model("awake", [0, 1], { requests: 7, avg_wake_s: 0.8, sleeps_in_s: 540, prefix_cache_queried_tokens: 1000, prefix_cache_hit_tokens: 250 }),
    "qwen3-vl-8b": model("asleep", [0]),
  },
  gpus: { "0": { model: "gpt-oss-20b", state: "awake" }, "1": { model: "gpt-oss-20b", state: "awake" } },
  events: [{ t: 1_700_000_000, model: "gpt-oss-20b", kind: "woke", detail: "0.81s" }],
};

export function page<T>(items: T[], query: URLSearchParams, total = items.length) {
  const page_size = Number(query.get("page_size") ?? 25);
  const current = Number(query.get("page") ?? 1);
  return { items, total, page: current, page_size, pages: Math.max(1, Math.ceil(total / page_size)) };
}

const none = { requests: 0, errors: 0, prompt_tokens: 0, completion_tokens: 0, timed_requests: 0, p50_ms: null, p95_ms: null, avg_queue_wait_ms: null, p50_ttft_ms: null, p95_ttft_ms: null, p50_model_ttft_ms: null, tokens_per_s: null, timed_after_wake: 0, p50_model_ttft_after_wake_ms: null, p50_model_ttft_warm_ms: null, p50_prompt_after_wake: null, p50_prompt_warm: null, cached_tokens: 0, cache_checked_tokens: 0, awake_s: 0, busy_s: 0, gpu_s: 0, busy_gpu_s: 0 };
const busy = { requests: 7, errors: 1, prompt_tokens: 9000, completion_tokens: 3000, timed_requests: 5, p50_ms: 1200, p95_ms: 1500, avg_queue_wait_ms: 900, p50_ttft_ms: 2100, p95_ttft_ms: 2400, p50_model_ttft_ms: 180, tokens_per_s: 63.4, timed_after_wake: 2, p50_model_ttft_after_wake_ms: 950, p50_model_ttft_warm_ms: 160, p50_prompt_after_wake: 1200, p50_prompt_warm: 1300, cached_tokens: 3600, cache_checked_tokens: 9000, awake_s: 600, busy_s: 150, gpu_s: 1200, busy_gpu_s: 300 };
const point = (t: string, requests: number, errors: number, ttft: number | null, gpu: number, working: number) => ({ t, requests, errors, p50_ttft_ms: ttft, gpu_s: gpu, busy_gpu_s: working });

/** What GET /api/overview answers for a range of ``hours``: one busy model, and one that was not called. */
export const overview = (hours = 24) => ({
  hours,
  bucket: hours > 24 ? "day" : "hour",
  since: "2026-12-02T00:00:00Z",
  totals: busy,
  series: [point("2026-12-02T00:00:00Z", 2, 0, null, 0, 0), point("2026-12-03T00:00:00Z", 5, 1, 2100, 1200, 300)],
  models: [{ model: "gpt-oss-20b", ...busy }, { model: "retired", ...none, awake_s: 30, gpu_s: 30 }],
});

export const emptyOverview = { ...overview(), totals: none, series: [], models: [] };

/** Go to a page from the side navigation. */
export async function openPage(user: { click: (el: Element) => Promise<void> }, name: string): Promise<void> {
  const nav = await screen.findByRole("navigation", { name: "Sections" });
  await user.click(within(nav).getByRole("link", { name }));
}

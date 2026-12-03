import { useState } from "react";

import { api } from "../../api/client";
import type { Figures, OverviewData, StatusData } from "../../api/types";
import { Alert, Empty } from "../../components/ui";
import { useAsync } from "../../hooks/useAsync";
import { compact, exact, millis, seconds } from "../../lib/format";
import { Link } from "../../router/Link";
import { BarChart, type Bar } from "./BarChart";
import { firstTokenTold, gpuTold, percent, pointLabel, requestsTold, speed } from "./figures";
import { ModelTables } from "./ModelTables";

const RANGES: readonly (readonly [number, string, string])[] = [
  [24, "24 hours", "the last 24 hours"],
  [168, "7 days", "the last 7 days"],
  [720, "30 days", "the last 30 days"],
];
const REFRESH_MS = 30_000;

/** Traffic, speed and GPU time over one range, chosen once for everything below it. */
export function Performance({ status }: { status: StatusData }) {
  const [hours, setHours] = useState(24);
  const past = useAsync(() => api.overview(hours), REFRESH_MS, hours);
  const data = past.data?.hours === hours ? past.data : undefined; // never old figures under a new range
  const range = RANGES.find(([value]) => value === hours)?.[2] ?? "";

  return (
    <>
      <div className="range-row">
        <div>
          <h2 className="part-title">Performance and GPU time</h2>
          <p className="hint dim">Everything below covers {range}{hours > 24 ? " (UTC days)" : ""}.</p>
        </div>
        <div className="segmented" role="group" aria-label="Time range">
          {RANGES.map(([value, label]) => (
            <button key={value} type="button" aria-pressed={value === hours} onClick={() => { setHours(value); }}>{label}</button>
          ))}
        </div>
      </div>
      <Alert notice={past.error ? { kind: "error", text: past.error } : undefined} />
      {data === undefined ? (
        past.error ? null : <div className="skeleton" aria-hidden="true" />
      ) : data.totals.requests === 0 && data.totals.gpu_s === 0 ? (
        <section className="surface">
          <Empty icon="chart" title="No traffic in this range" action={<Link className="btn" to="/connect">How to connect</Link>}>
            Figures appear here as soon as a program calls one of your models.
          </Empty>
        </section>
      ) : (
        <>
          <Tiles totals={data.totals} />
          <Charts data={data} />
          <ModelTables models={data.models} status={status} />
          <Definitions />
        </>
      )}
    </>
  );
}

function Tiles({ totals: t }: { totals: Figures }) {
  const tokens = t.prompt_tokens + t.completion_tokens;
  return (
    <div className="kpis">
      <Tile label="Requests" value={compact(t.requests)} exact={exact(t.requests)} note={t.errors > 0 ? `${exact(t.errors)} failed (${((t.errors / t.requests) * 100).toFixed(1)}%)` : "none failed"} warn={t.errors > 0} />
      <Tile label="Time to first token" value={millis(t.p50_ttft_ms)} note={t.timed_requests > 0 ? `model itself ${millis(t.p50_model_ttft_ms)} · 95% within ${millis(t.p95_ttft_ms)}` : "no streamed requests to measure"} />
      <Tile label="Output speed" value={speed(t.tokens_per_s)} note={t.tokens_per_s == null ? "no streamed requests to measure" : "typical single request"} />
      <Tile label="Answer time" value={millis(t.p50_ms)} note={t.p95_ms == null ? "no requests" : `whole answer · 95% within ${millis(t.p95_ms)}`} />
      <Tile label="Tokens" value={compact(tokens)} exact={exact(tokens)} note={`${compact(t.prompt_tokens)} in · ${compact(t.completion_tokens)} out`} />
      <Tile label="GPU time" value={seconds(t.gpu_s)} note={t.gpu_s > 0 ? `${percent(t.busy_gpu_s, t.gpu_s)} of it serving requests` : "no model held a GPU"} />
    </div>
  );
}

function Tile({ label, value, note, exact: whole, warn }: { label: string; value: string; note: string; exact?: string; warn?: boolean }) {
  return (
    <div className="surface stat" role="group" aria-label={label} title={whole}>
      <span className="label">{label}</span>
      <span className="value">{value}</span>
      <span className={`note ${warn ? "warn" : ""}`}>{note}</span>
    </div>
  );
}

function Charts({ data }: { data: OverviewData }) {
  const bars = (parts: (p: OverviewData["series"][number]) => number[], told: typeof requestsTold): Bar[] =>
    data.series.map((p) => {
      const label = pointLabel(p, data.bucket);
      return { key: p.t, label, told: told(p, label), parts: parts(p) };
    });
  const per = data.bucket === "hour" ? "per hour" : "per day";
  return (
    <>
      <div className="charts">
        <BarChart title="Requests" note={`How many, ${per}`} format={(v) => compact(Math.round(v))}
          series={[{ name: "Succeeded", tone: "prompt" }, { name: "Failed", tone: "failed" }]}
          bars={bars((p) => [p.requests - p.errors, p.errors], requestsTold)} />
        <BarChart title="Time to first token" note={`Median ${per}, waiting included`} format={(v) => millis(v)}
          series={[{ name: "First token", tone: "prompt" }]}
          bars={bars((p) => [p.p50_ttft_ms ?? 0], firstTokenTold)} />
        <BarChart title="GPU time" note={`How long models held GPUs, ${per}`} format={(v) => seconds(v)}
          series={[{ name: "Serving requests", tone: "busy" }, { name: "Awake, nothing to do", tone: "idle" }]}
          bars={bars((p) => [p.busy_gpu_s, p.gpu_s - p.busy_gpu_s], gpuTold)} />
      </div>
      <details className="as-table">
        <summary>Show the charts as a table</summary>
        <div className="table-wrap">
          <table className="usage-table">
            <thead><tr><th>{data.bucket === "hour" ? "Hour" : "Day"}</th><th className="num">Requests</th><th className="num">Failed</th><th className="num">First token</th><th className="num">GPU time</th><th className="num">Serving</th></tr></thead>
            <tbody>
              {[...data.series].reverse().map((p) => (
                <tr key={p.t}>
                  <td>{pointLabel(p, data.bucket)}</td>
                  <td className="num">{exact(p.requests)}</td>
                  <td className="num">{exact(p.errors)}</td>
                  <td className="num">{millis(p.p50_ttft_ms)}</td>
                  <td className="num">{seconds(p.gpu_s)}</td>
                  <td className="num">{seconds(p.busy_gpu_s)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}

const TERMS: readonly (readonly [string, string])[] = [
  ["Time to first token", "From the request reaching Wakeful until the model's first piece of output, including any wait for the model to wake. “Model itself” leaves the waiting out. Streamed requests only."],
  ["Output speed", "Tokens per second of one request after its first token. Not the total of all requests running together. Streamed requests only."],
  ["Answer time", "From the request reaching Wakeful until the whole answer was sent."],
  ["GPU time", "How long a model held its GPUs (awake, waking up or going to sleep), times the number of GPUs, since none of those cards is free for another model: one minute on two GPUs is two GPU minutes. The Awake column below is the same time not multiplied. Sleeping and loading models are not counted."],
  ["Busy share", "The part of the GPU time with at least one request running. The rest is a model staying awake until its idle time runs out."],
  ["Typical and 95%", "Typical figures are medians: half of the requests did better. “95% within” leaves out the slowest 5%."],
];

function Definitions() {
  return (
    <details className="as-table">
      <summary>What these numbers mean</summary>
      <dl className="terms">
        {TERMS.map(([term, meaning]) => <div key={term}><dt>{term}</dt><dd>{meaning}</dd></div>)}
      </dl>
    </details>
  );
}

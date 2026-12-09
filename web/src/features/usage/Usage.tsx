import { useState } from "react";

import { api } from "../../api/client";
import type { Usage as UsageData, UsageKey, UsageModel, UsageTotals } from "../../api/types";
import { Modal, ModalHeader } from "../../components/Modal";
import { Switch } from "../../components/Controls";
import { Alert, Empty, PageHead, Pill } from "../../components/ui";
import { useAsync } from "../../hooks/useAsync";
import { useHideRevoked } from "../../hooks/useHideRevoked";
import { cacheShare, cacheSplit, cacheTitle } from "../../lib/cache";
import { bucketsOf } from "../../lib/buckets";
import { ago, compact, exact } from "../../lib/format";
import { Link } from "../../router/Link";
import { BucketTable, Legend, TokenChart } from "./UsageChart";

interface Range {
  id: string;
  label: string;
  days: number;
  /** Set: the last N hours, hour by hour (otherwise whole UTC days). */
  hours?: number;
}

const RANGES: readonly Range[] = [
  { id: "24h", label: "Past 24h", days: 1, hours: 24 },
  { id: "7d", label: "7 days", days: 7 },
  { id: "30d", label: "30 days", days: 30 },
  { id: "90d", label: "90 days", days: 90 },
];

const TABS = ["model", "key", "time"] as const;
type Tab = (typeof TABS)[number];

export function Usage() {
  const [range, setRange] = useState<Range>(RANGES[0] as Range);
  const usage = useAsync(() => api.usage(range.days, range.hours), 30_000, range.id);
  const [opened, setOpened] = useState<UsageKey>();
  const [tab, setTab] = useState<Tab>("model");
  const [hideRevoked, setHideRevoked] = useHideRevoked();
  const data = usage.data;
  const nothingYet = data !== undefined && data.totals.requests === 0;
  const unit = range.hours ? "hour" : "day";
  const buckets = data ? bucketsOf(data) : [];
  const shownKeys = data?.keys.filter((k) => !(hideRevoked && k.revoked)) ?? [];
  const hiddenCount = (data?.keys.length ?? 0) - shownKeys.length;
  const biggest = Math.max(1, ...shownKeys.map((k) => k.total_tokens));

  return (
    <div className="page">
      <PageHead eyebrow="Tokens" title="Usage">
        Which API key uses how many tokens, on which model. Tokens are the counts vLLM reports for each request. Days are UTC; hours are in your time zone. Speed and GPU time per model are on the <Link to="/overview">Overview</Link>.
      </PageHead>

      <div className="range-row">
        <div className="segmented" role="group" aria-label="Time range">
          {RANGES.map((r) => (
            <button key={r.id} type="button" aria-pressed={r.id === range.id} onClick={() => { setRange(r); }}>{r.label}</button>
          ))}
        </div>
        <Legend />
      </div>

      <Alert notice={usage.error ? { kind: "error", text: usage.error } : undefined} />

      {data === undefined ? (
        usage.error ? null : <div className="skeleton" aria-hidden="true" />
      ) : (
        <>
          <div>
            <section className="surface usage-top">
              <Hero data={data} />
              <div className="stack usage-chart">
                <div className="section-title"><h2>{unit === "hour" ? "Hourly processed tokens" : "Daily processed tokens"}</h2><span className="count">{exact(data.totals.total_tokens)} in {range.hours ? "the past 24 hours" : `${range.days} days`}</span></div>
                {nothingYet ? (
                  <Empty icon="chart" title="No requests in this period">
                    Usage appears here as programs call the API with a key. Tokens are counted from the moment this page was added; earlier requests show without tokens.
                  </Empty>
                ) : (
                  <TokenChart buckets={buckets} label={unit === "hour" ? "Tokens per hour" : "Tokens per day"} unit={unit} />
                )}
              </div>
            </section>
          </div>

          <div>
            <h2 className="usage-heading">Totals</h2>
            <Totals totals={data.totals} />
          </div>

          <div>
            <section className="surface stack">
              <div className="section-title"><h2>Tokens by type</h2></div>
              <TypeBar totals={data.totals} />
            </section>
          </div>

          <div>
            <section className="surface stack">
              <div className="section-title">
                <h2>Breakdown</h2>
                <div className="segmented" role="group" aria-label="Break down by">
                  {TABS.map((t) => (
                    <button key={t} type="button" aria-pressed={t === tab} onClick={() => { setTab(t); }}>{t === "model" ? "Model" : t === "key" ? "API key" : unit === "hour" ? "Hour" : "Day"}</button>
                  ))}
                </div>
              </div>
              {tab === "model" ? (
                data.models.length === 0 ? <p className="no-match">No model was called in this period.</p> : <ModelTable models={data.models} />
              ) : tab === "key" ? (
                <>
                  <div className="toolbar">
                    <Switch checked={hideRevoked} onChange={setHideRevoked} label="Hide revoked" />
                    <span className="count">{shownKeys.length} key{shownKeys.length === 1 ? "" : "s"}{hiddenCount > 0 ? ` · ${hiddenCount} revoked hidden` : ""}</span>
                  </div>
                  {shownKeys.length === 0 ? <p className="no-match">{data.keys.length === 0 ? "No API keys yet. Create one on the API keys page." : "All keys are revoked. Turn off “Hide revoked” to see them."}</p> : <KeyTable keys={shownKeys} biggest={biggest} onOpen={setOpened} />}
                </>
              ) : (
                <BucketTable buckets={buckets} unit={unit} />
              )}
            </section>
          </div>
        </>
      )}

      <Modal open={opened !== undefined} onClose={() => { setOpened(undefined); }} label="API key usage" size="lg">
        {opened ? <KeyDetail summary={opened} range={range} onClose={() => { setOpened(undefined); }} /> : null}
      </Modal>
    </div>
  );
}

/** The big number: all tokens in the period, and which models they went to. */
function Hero({ data }: { data: UsageData }) {
  const used = data.keys.filter((k) => k.requests > 0).length;
  const errorRate = data.totals.requests > 0 ? (data.totals.errors / data.totals.requests) * 100 : 0;
  const whole = Math.max(1, data.totals.total_tokens);
  return (
    <div className="usage-hero">
      <span className="big" title={exact(data.totals.total_tokens)}>{compact(data.totals.total_tokens)}</span>
      <span className="dim">tokens · {exact(data.totals.requests)} request{data.totals.requests === 1 ? "" : "s"} · {used} key{used === 1 ? "" : "s"} used{errorRate > 0 ? ` · ${errorRate.toFixed(1)}% failed` : ""}</span>
      <ul className="top-models">
        {data.models.slice(0, 5).map((m) => (
          <li key={m.model}>
            <span className="name">{m.model}</span>
            <b title={exact(m.total_tokens)}>{compact(m.total_tokens)}</b>
            <span className="dim">{((m.total_tokens / whole) * 100).toFixed(1)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Processed, cached, uncached and output tokens, and how much of the prompts came from the cache. */
function Totals({ totals }: { totals: UsageTotals }) {
  const cached = totals.cached_tokens;
  return (
    <div className="stats">
      <Stat label="Processed tokens" value={compact(totals.total_tokens)} exactValue={totals.total_tokens} />
      <Stat label="Cached input" value={compact(cached)} exactValue={cached} note="read from the prompt cache" />
      <Stat label="Uncached input" value={compact(totals.prompt_tokens - cached)} exactValue={totals.prompt_tokens - cached} note="computed by the model" />
      <Stat label="Output" value={compact(totals.completion_tokens)} exactValue={totals.completion_tokens} />
      <Stat label="Prompt cache hits" value={cacheShare(cached, totals.cache_checked_tokens)} title={cacheTitle(cached, totals.cache_checked_tokens)} note={cacheSplit(cached, totals.cache_checked_tokens) ?? "not reported by vLLM"} />
    </div>
  );
}

/** One bar split into what the model computed, what came from the cache, and what it wrote. */
function TypeBar({ totals }: { totals: UsageTotals }) {
  const parts = [
    { id: "input", label: "Input", value: totals.prompt_tokens - totals.cached_tokens, hint: "prompt tokens the model computed" },
    { id: "cache", label: "Cache read", value: totals.cached_tokens, hint: "prompt tokens found in the prefix cache" },
    { id: "output", label: "Output", value: totals.completion_tokens, hint: "tokens the model wrote" },
  ];
  const whole = Math.max(1, parts.reduce((sum, p) => sum + p.value, 0));
  return (
    <>
      <div className="type-bar" role="img" aria-label={parts.map((p) => `${p.label} ${exact(p.value)}`).join(", ")}>
        {parts.map((p) => <span key={p.id} className={`seg ${p.id}`} style={{ width: `${(p.value / whole) * 100}%` }} title={`${p.label}: ${exact(p.value)} (${p.hint})`} />)}
      </div>
      <div className="legend">
        {parts.map((p) => <span key={p.id} className="key"><span className={`swatch ${p.id}`} /> {p.label} <b>{compact(p.value)}</b></span>)}
      </div>
    </>
  );
}

function KeyTable({ keys, biggest, onOpen }: { keys: UsageKey[]; biggest: number; onOpen: (key: UsageKey) => void }) {
  return (
    <div className="table-wrap">
      <table className="cards usage-table">
        <thead><tr><th>Key</th><th className="num">Requests</th><th className="num">Prompt</th><th className="num">Completion</th><th className="num">Total tokens</th><th className="num">Cache hits</th><th>Share</th><th>Last used</th></tr></thead>
        <tbody>
          {keys.map((k) => (
            <tr key={k.id}>
              <td className="primary">
                <button type="button" className="row-open" onClick={() => { onOpen(k); }} aria-label={`Usage of ${k.label}`}>
                  <strong>{k.label}</strong>
                  <span className="dim mono small-text">{k.prefix}…{k.revoked ? " · revoked" : ""}</span>
                </button>
              </td>
              <td data-label="Requests" className="num">{exact(k.requests)}</td>
              <td data-label="Prompt" className="num" title={exact(k.prompt_tokens)}>{compact(k.prompt_tokens)}</td>
              <td data-label="Completion" className="num" title={exact(k.completion_tokens)}>{compact(k.completion_tokens)}</td>
              <td data-label="Total tokens" className="num" title={exact(k.total_tokens)}><strong>{compact(k.total_tokens)}</strong></td>
              <td data-label="Cache hits" className="num" title={cacheTitle(k.cached_tokens, k.cache_checked_tokens)}>{cacheShare(k.cached_tokens, k.cache_checked_tokens)}</td>
              <td data-label="Share"><Share total={k} of={biggest} /></td>
              <td data-label="Last used" className="dim">{ago(k.last_used_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Stat({ label, value, exactValue, title, note }: { label: string; value: string; exactValue?: number; title?: string; note?: string }) {
  return (
    <div className="surface stat" title={title ?? (exactValue == null ? undefined : exact(exactValue))}>
      <span className="value">{value}</span>
      <span className="label">{label}</span>
      {note ? <span className="dim small-text">{note}</span> : null}
    </div>
  );
}

/** A bar as long as the key's total compared with the biggest key, split into prompt and completion. */
function Share({ total, of }: { total: UsageTotals; of: number }) {
  const whole = (total.total_tokens / of) * 100;
  const prompt = total.total_tokens > 0 ? (total.prompt_tokens / total.total_tokens) * whole : 0;
  return (
    <div className="share" aria-hidden="true">
      <div className="track">
        <span className="seg prompt" style={{ width: `${prompt}%` }} />
        <span className="seg completion" style={{ width: `${whole - prompt}%` }} />
      </div>
    </div>
  );
}

function ModelTable({ models }: { models: UsageModel[] }) {
  return (
    <div className="table-wrap">
      <table className="cards usage-table">
        <thead><tr><th>Model</th><th className="num">Requests</th><th className="num">Failed</th><th className="num">Prompt</th><th className="num">Completion</th><th className="num">Total tokens</th><th className="num">Cache hits</th></tr></thead>
        <tbody>
          {models.map((m) => (
            <tr key={m.model}>
              <td className="primary"><strong>{m.model}</strong></td>
              <td data-label="Requests" className="num">{exact(m.requests)}</td>
              <td data-label="Failed" className="num">{exact(m.errors)}</td>
              <td data-label="Prompt" className="num" title={exact(m.prompt_tokens)}>{compact(m.prompt_tokens)}</td>
              <td data-label="Completion" className="num" title={exact(m.completion_tokens)}>{compact(m.completion_tokens)}</td>
              <td data-label="Total tokens" className="num" title={exact(m.total_tokens)}><strong>{compact(m.total_tokens)}</strong></td>
              <td data-label="Cache hits" className="num" title={cacheTitle(m.cached_tokens, m.cache_checked_tokens)}>{cacheShare(m.cached_tokens, m.cache_checked_tokens)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function KeyDetail({ summary, range, onClose }: { summary: UsageKey; range: Range; onClose: () => void }) {
  const detail = useAsync(() => api.keyUsage(summary.id, range.days, range.hours), undefined, `${summary.id}-${range.id}`);
  const key = detail.data?.key ?? summary;
  const period = range.hours ? "the past 24 hours" : `the last ${range.days} days`;
  return (
    <>
      <ModalHeader title={key.label} subtitle={`${key.prefix}… · ${period}`} onClose={onClose} />
      <div className="modal-body">
        {key.revoked ? <Pill tone="bad">revoked</Pill> : null}
        <div className="mini-stats">
          <div><b>{exact(key.total_tokens)}</b><span>Total tokens</span></div>
          <div><b>{exact(key.prompt_tokens)}</b><span>Prompt</span></div>
          <div><b>{exact(key.completion_tokens)}</b><span>Completion</span></div>
          <div><b>{exact(key.requests)}</b><span>Requests</span></div>
          <div><b>{exact(key.errors)}</b><span>Failed</span></div>
          <div title={cacheTitle(key.cached_tokens, key.cache_checked_tokens)}><b>{cacheShare(key.cached_tokens, key.cache_checked_tokens)}</b><span>Cache hits</span></div>
        </div>
        <Alert notice={detail.error ? { kind: "error", text: detail.error } : undefined} />
        {detail.data ? (
          <>
            <Legend />
            <TokenChart buckets={bucketsOf(detail.data)} label={`Tokens per ${range.hours ? "hour" : "day"} for ${key.label}`} unit={range.hours ? "hour" : "day"} />
            <h3>By model</h3>
            {detail.data.models.length === 0 ? <p className="dim">This key did not call any model in this period.</p> : <ModelTable models={detail.data.models} />}
          </>
        ) : null}
      </div>
    </>
  );
}

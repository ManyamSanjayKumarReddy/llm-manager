import { useState } from "react";

import type { Bucket } from "../../lib/buckets";
import { tickAt } from "../../lib/chart";
import { compact, exact } from "../../lib/format";

export function Legend() {
  return (
    <div className="legend" aria-label="Legend">
      <span className="key"><span className="swatch prompt" /> Prompt tokens (input)</span>
      <span className="key"><span className="swatch completion" /> Completion tokens (output)</span>
    </div>
  );
}

/** Tokens per day or hour, prompt and completion stacked. Hover or Tab over a bar to read its numbers. */
export function TokenChart({ buckets, label, unit }: { buckets: Bucket[]; label: string; unit: "day" | "hour" }) {
  const [active, setActive] = useState<Bucket>();
  const peak = Math.max(1, ...buckets.map((d) => d.total_tokens));
  const shown = active ?? buckets.at(-1);
  const everyNth = Math.max(1, Math.ceil(buckets.length / 6));
  const ticks = buckets.flatMap((d, i) => (i % everyNth === 0 || i === buckets.length - 1 ? [{ d, at: tickAt(i, buckets.length) }] : []));

  return (
    <div className="stack">
      <div className="readout" aria-live="polite">
        {shown ? (
          <>
            <strong>{shown.long}</strong> · {exact(shown.total_tokens)} tokens
            (prompt {exact(shown.prompt_tokens)} · completion {exact(shown.completion_tokens)}) · {exact(shown.requests)} request{shown.requests === 1 ? "" : "s"}
            {shown.errors > 0 ? ` · ${exact(shown.errors)} failed` : ""}
          </>
        ) : null}
      </div>
      <div className="daily" role="group" aria-label={label}>
        <div className="y" aria-hidden="true"><span>{compact(peak)}</span><span>{compact(Math.round(peak / 2))}</span><span>0</span></div>
        <div className="plot" onMouseLeave={() => { setActive(undefined); }}>
          {buckets.map((d) => (
            <button
              key={d.id}
              type="button"
              className="col"
              aria-label={`${d.long}: ${exact(d.total_tokens)} tokens, ${exact(d.requests)} requests`}
              onMouseEnter={() => { setActive(d); }}
              onFocus={() => { setActive(d); }}
              onBlur={() => { setActive(undefined); }}
            >
              <span className="seg prompt" style={{ height: `${(d.prompt_tokens / peak) * 100}%` }} />
              <span className="seg completion" style={{ height: `${(d.completion_tokens / peak) * 100}%` }} />
            </button>
          ))}
        </div>
        <div className="x" aria-hidden="true">{ticks.map(({ d, at }) => <span key={d.id} style={{ left: at }}>{d.short}</span>)}</div>
      </div>
      <details className="as-table">
        <summary>Show as a table</summary>
        <BucketTable buckets={buckets} unit={unit} />
      </details>
    </div>
  );
}

/** Every day or hour as a row, newest first. */
export function BucketTable({ buckets, unit }: { buckets: Bucket[]; unit: "day" | "hour" }) {
  return (
    <div className="table-wrap">
      <table className="usage-table">
        <thead><tr><th>{unit === "day" ? "Day" : "Hour"}</th><th className="num">Requests</th><th className="num">Prompt</th><th className="num">Completion</th><th className="num">Total</th></tr></thead>
        <tbody>
          {[...buckets].reverse().map((d) => (
            <tr key={d.id}>
              <td>{d.long}</td>
              <td className="num">{exact(d.requests)}</td>
              <td className="num">{exact(d.prompt_tokens)}</td>
              <td className="num">{exact(d.completion_tokens)}</td>
              <td className="num">{exact(d.total_tokens)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

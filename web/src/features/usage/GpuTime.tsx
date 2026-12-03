import { useState } from "react";

import type { GpuDay, GpuUsage } from "../../api/types";
import { dayLabel, seconds } from "../../lib/format";

const share = (busy: number, all: number): string => (all > 0 ? `${Math.round((busy / all) * 100)}%` : "–");

/** How long the models held GPUs, and how much of that they were serving requests. */
export function GpuTime({ gpu }: { gpu: GpuUsage }) {
  return (
    <section className="surface stack">
      <div className="section-title"><h2>GPU time</h2><span className="count">{gpu.models.length} model{gpu.models.length === 1 ? "" : "s"} held a GPU</span></div>
      {gpu.models.length === 0 ? <p className="no-match">No GPU time recorded in this period.</p> : (
        <>
          <div className="mini-stats">
            <div><b>{seconds(gpu.gpu_s)}</b><span>GPU time</span></div>
            <div><b>{seconds(gpu.busy_gpu_s)}</b><span>Serving requests</span></div>
            <div><b>{seconds(gpu.gpu_s - gpu.busy_gpu_s)}</b><span>Awake with nothing to do</span></div>
            <div><b>{share(gpu.busy_gpu_s, gpu.gpu_s)}</b><span>Busy share</span></div>
          </div>
          <GpuChart daily={gpu.daily} />
          <div className="table-wrap">
            <table className="cards usage-table">
              <thead><tr><th>Model</th><th className="num">GPU time</th><th className="num">Awake</th><th className="num">Serving requests</th><th className="num">Busy share</th></tr></thead>
              <tbody>
                {gpu.models.map((m) => (
                  <tr key={m.model}>
                    <td className="primary"><strong>{m.model}</strong></td>
                    <td data-label="GPU time" className="num"><strong>{seconds(m.gpu_s)}</strong></td>
                    <td data-label="Awake" className="num">{seconds(m.awake_s)}</td>
                    <td data-label="Serving requests" className="num">{seconds(m.busy_s)}</td>
                    <td data-label="Busy share" className="num">{share(m.busy_s, m.awake_s)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <p className="hint dim">GPU time is how long a model held its GPUs (awake, waking up or going to sleep), times the number of GPUs: a model on two GPUs for a minute used two minutes. Sleeping and loading models are not counted. It is written down every 30 seconds.</p>
    </section>
  );
}

/** GPU time per day: serving requests below, awake with nothing to do above. */
function GpuChart({ daily }: { daily: GpuDay[] }) {
  const [active, setActive] = useState<GpuDay>();
  const peak = Math.max(1, ...daily.map((d) => d.gpu_s));
  const shown = active ?? daily.at(-1);
  const everyNth = Math.max(1, Math.ceil(daily.length / 6));
  const ticks = daily.filter((_, i) => i % everyNth === 0 || i === daily.length - 1);
  const told = (d: GpuDay) => `${dayLabel(d.day)}: ${seconds(d.gpu_s)} GPU time, ${seconds(d.busy_gpu_s)} serving requests`;

  return (
    <div className="stack">
      <div className="legend" aria-label="GPU time legend">
        <span className="key"><span className="swatch busy" /> Serving requests</span>
        <span className="key"><span className="swatch idle" /> Awake with nothing to do</span>
      </div>
      <div className="readout" aria-live="polite">{shown ? told(shown) : null}</div>
      <div className="daily" role="group" aria-label="GPU time per day">
        <div className="y" aria-hidden="true"><span>{seconds(peak)}</span><span>{seconds(peak / 2)}</span><span>0</span></div>
        <div className="plot" onMouseLeave={() => { setActive(undefined); }}>
          {daily.map((d) => (
            <button key={d.day} type="button" className="col" aria-label={told(d)} onMouseEnter={() => { setActive(d); }} onFocus={() => { setActive(d); }} onBlur={() => { setActive(undefined); }}>
              <span className="seg busy" style={{ height: `${(d.busy_gpu_s / peak) * 100}%` }} />
              <span className="seg idle" style={{ height: `${((d.gpu_s - d.busy_gpu_s) / peak) * 100}%` }} />
            </button>
          ))}
        </div>
        <div className="x" aria-hidden="true">{ticks.map((d) => <span key={d.day}>{dayLabel(d.day)}</span>)}</div>
      </div>
    </div>
  );
}

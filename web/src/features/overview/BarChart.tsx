import { useState } from "react";

import { tickAt } from "../../lib/chart";

export interface Bar {
  key: string;
  /** Under the axis. */
  label: string;
  /** The whole bar in words: read out on hover or focus, and by screen readers. */
  told: string;
  /** Stacked from the bottom, in the order of the series. */
  parts: number[];
}

interface Props {
  title: string;
  note: string;
  bars: Bar[];
  series: readonly { name: string; tone: string }[];
  /** For the numbers on the axis. */
  format: (value: number) => string;
}

const total = (bar: Bar): number => bar.parts.reduce((a, b) => a + b, 0);

/** Bars over time. Hover or Tab over one to read its numbers. */
export function BarChart({ title, note, bars, series, format }: Props) {
  const [active, setActive] = useState<string>();
  const peak = Math.max(0, ...bars.map(total));
  const shown = bars.find((b) => b.key === active) ?? [...bars].reverse().find((b) => total(b) > 0);
  const everyNth = Math.max(1, Math.ceil(bars.length / 4));
  const ticks = bars.flatMap((bar, i) => ((bars.length - 1 - i) % everyNth === 0 ? [{ bar, at: tickAt(i, bars.length) }] : []));

  return (
    <section className="surface stack chart-card">
      <div>
        <h2>{title}</h2>
        <p className="hint dim">{note}</p>
      </div>
      {series.length > 1 ? (
        <div className="legend" aria-label={`${title} legend`}>
          {series.map((s) => <span className="key" key={s.name}><span className={`swatch ${s.tone}`} /> {s.name}</span>)}
        </div>
      ) : null}
      {peak <= 0 ? <p className="chart-none">Nothing to show in this range.</p> : (
        <>
          <div className="readout" aria-live="polite">{shown?.told}</div>
          <div className="daily" role="group" aria-label={`Chart: ${title}`}>
            <div className="y" aria-hidden="true"><span>{format(peak)}</span><span>{format(peak / 2)}</span><span>0</span></div>
            <div className="plot" onMouseLeave={() => { setActive(undefined); }}>
              {bars.map((bar) => (
                <button key={bar.key} type="button" className="col" aria-label={bar.told} onMouseEnter={() => { setActive(bar.key); }} onFocus={() => { setActive(bar.key); }} onBlur={() => { setActive(undefined); }}>
                  {bar.parts.map((value, i) => <span key={series[i]?.name} className={`seg ${series[i]?.tone ?? ""}`} style={{ height: `${(value / peak) * 100}%` }} />)}
                </button>
              ))}
            </div>
            <div className="x" aria-hidden="true">{ticks.map(({ bar, at }) => <span key={bar.key} style={{ left: at }}>{bar.label}</span>)}</div>
          </div>
        </>
      )}
    </section>
  );
}

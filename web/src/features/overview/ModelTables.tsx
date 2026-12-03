import type { ModelFigures, StatusData } from "../../api/types";
import { Pill } from "../../components/ui";
import { compact, exact, millis, seconds } from "../../lib/format";
import { percent } from "./figures";

/** The same range model by model: first how well they answered, then what they took. */
export function ModelTables({ models, status }: { models: ModelFigures[]; status: StatusData }) {
  const name = (model: string) => {
    const state = status.models[model]?.state;
    return (
      <td className="primary">
        <span className="model-name"><strong>{model}</strong>{state ? <Pill>{state}</Pill> : <span className="dim small-text">no longer registered</span>}</span>
      </td>
    );
  };
  return (
    <>
      <section className="surface stack">
        <div className="section-title"><h2>Speed and reliability by model</h2><span className="count">{models.length} model{models.length === 1 ? "" : "s"}</span></div>
        <div className="table-wrap">
          <table className="cards usage-table">
            <thead><tr><th>Model</th><th className="num">Requests</th><th className="num">Failed</th><th className="num">First token</th><th className="num">Output speed</th><th className="num">Answer time</th><th className="num">Avg wait</th></tr></thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.model}>
                  {name(m.model)}
                  <td data-label="Requests" className="num">{exact(m.requests)}</td>
                  <td data-label="Failed" className="num">{m.errors > 0 ? <span className="pill bad">{exact(m.errors)} · {((m.errors / m.requests) * 100).toFixed(1)}%</span> : <span className="dim">0</span>}</td>
                  <td data-label="First token" className="num">
                    <div className="two-line">
                      <span>{millis(m.p50_ttft_ms)}</span>
                      {m.timed_requests > 0 ? <small className="dim">model {millis(m.p50_model_ttft_ms)}</small> : null}
                    </div>
                  </td>
                  <td data-label="Output speed" className="num">{speed(m.tokens_per_s)}</td>
                  <td data-label="Answer time" className="num">
                    <div className="two-line">
                      <span>{millis(m.p50_ms)}</span>
                      {m.p95_ms == null ? null : <small className="dim">95% {millis(m.p95_ms)}</small>}
                    </div>
                  </td>
                  <td data-label="Avg wait" className="num">{millis(m.avg_queue_wait_ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="surface stack">
        <div className="section-title"><h2>GPU time and tokens by model</h2><span className="count">what each model took</span></div>
        <div className="table-wrap">
          <table className="cards usage-table">
            <thead><tr><th>Model</th><th className="num">GPU time</th><th className="num">Awake</th><th className="num">Serving</th><th className="num">Busy share</th><th className="num">Tokens in</th><th className="num">Tokens out</th></tr></thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.model}>
                  {name(m.model)}
                  <td data-label="GPU time" className="num"><strong>{seconds(m.gpu_s)}</strong></td>
                  <td data-label="Awake" className="num">{seconds(m.awake_s)}</td>
                  <td data-label="Serving" className="num">{seconds(m.busy_s)}</td>
                  <td data-label="Busy share" className="num">{percent(m.busy_s, m.awake_s)}</td>
                  <td data-label="Tokens in" className="num" title={exact(m.prompt_tokens)}>{compact(m.prompt_tokens)}</td>
                  <td data-label="Tokens out" className="num" title={exact(m.completion_tokens)}>{compact(m.completion_tokens)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

const speed = (value: number | null): string => (value == null ? "–" : `${Math.round(value)} t/s`);

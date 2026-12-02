import { Pill } from "../../components/ui";
import { CONSOLE_MODELS } from "./content";

const SIDE = ["Overview", "Models", "Servers", "API keys", "Usage", "Audit"] as const;
const TILES = [
  { label: "Models", value: "5", sub: "on 2 servers" },
  { label: "Awake now", value: "2", sub: "1 waking" },
  { label: "GPUs", value: "4", sub: "all agents connected" },
  { label: "Requests, 24 h", value: "18.2K", sub: "0.2% errors" },
] as const;

/** A picture of the console with made-up figures, and says so. */
export function ConsolePreview() {
  return (
    <figure className="lp-console" aria-label="Illustration of the Wakeful console">
      <div className="lp-console-bar">
        <span className="lp-dots" aria-hidden="true"><i /><i /><i /></span>
        <span>wakeful / overview</span>
        <figcaption>Illustrative data</figcaption>
      </div>
      <div className="lp-console-body">
        <ul className="lp-side" aria-hidden="true">
          {SIDE.map((item, i) => <li key={item} className={i === 0 ? "on" : undefined}>{item}</li>)}
        </ul>
        <div className="lp-console-main">
          <div className="lp-tiles">
            {TILES.map((t) => (
              <div key={t.label}><span>{t.label}</span><strong>{t.value}</strong><small>{t.sub}</small></div>
            ))}
          </div>
          <div className="lp-table-scroll">
            <table className="lp-table">
              <thead><tr><th>Model</th><th>Server</th><th>GPUs</th><th>State</th><th>GPU memory</th></tr></thead>
              <tbody>
                {CONSOLE_MODELS.map((m) => (
                  <tr key={m.name}>
                    <td><strong>{m.name}</strong></td>
                    <td>{m.server}</td>
                    <td>{m.gpus}</td>
                    <td><Pill>{m.state}</Pill></td>
                    <td><span className="lp-meter" aria-hidden="true"><i style={{ width: `${String(m.load)}%` }} /></span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </figure>
  );
}

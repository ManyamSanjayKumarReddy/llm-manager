import type { StatusData } from "../../api/types";
import { Icon } from "../../components/Icon";
import { Link } from "../../router/Link";
import { GpuStrip } from "../live/GpuStrip";
import { NO_SERVER, gpuCount, groupByServer } from "../live/groups";

/** The live picture in a few lines: who holds the GPUs. The details have their own page. */
export function RightNow({ data }: { data: StatusData }) {
  const models = Object.values(data.models);
  const gpus = gpuCount(data);
  const sum = (of: (m: (typeof models)[number]) => number) => models.reduce((total, m) => total + of(m), 0);
  const facts: readonly (readonly [string, string])[] = [
    [`${models.filter((m) => m.state === "awake").length} of ${models.length}`, "models awake"],
    [`${gpus.used} of ${gpus.total}`, "GPUs in use"],
    [String(sum((m) => m.inflight)), "requests running"],
    [String(sum((m) => m.waiting + (m.held ?? 0))), "waiting"],
  ];
  const servers = groupByServer(data).filter((g) => g.gpus.length > 0);
  return (
    <section className="surface stack right-now" aria-label="Right now">
      <div className="section-title">
        <h2>Right now</h2>
        <Link className="btn small" to="/live">Live status <Icon name="chevron-right" size={14} /></Link>
      </div>
      <div className="mini-stats">
        {facts.map(([value, label]) => <div key={label}><b>{value}</b><span>{label}</span></div>)}
      </div>
      {servers.length > 0 ? (
        <ul className="now-servers">
          {servers.map((group) => (
            <li key={group.name}>
              <span className="now-name">{group.name === NO_SERVER ? "GPUs" : group.name}</span>
              <GpuStrip group={group} />
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

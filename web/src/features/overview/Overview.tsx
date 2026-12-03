import { api } from "../../api/client";
import type { Server, StatusData } from "../../api/types";
import { Icon } from "../../components/Icon";
import { Alert, Empty, PageHead } from "../../components/ui";
import { useAsync } from "../../hooks/useAsync";
import { Link } from "../../router/Link";
import { useUser } from "../auth/context";
import { attentionOf } from "./attention";
import { GetStarted } from "./GetStarted";
import { Performance } from "./Performance";
import { RightNow } from "./RightNow";
import { setupSteps } from "./setup";

const REFRESH_MS = 5000;
const SLOW_MS = 10_000; // what the setup steps look at changes rarely

export function Overview() {
  const status = useAsync(() => api.status(), REFRESH_MS);
  const data = status.data;
  return (
    <div className="page">
      <PageHead eyebrow="Home" title="Overview">
        Is everything working, and how well? What needs you, who holds the GPUs, and your traffic, speed and GPU time.
      </PageHead>
      {status.error ? <Alert notice={{ kind: "error", text: `Live status unavailable: ${status.error}` }} /> : null}
      {data ? <Content data={data} /> : null}
    </div>
  );
}

function Content({ data }: { data: StatusData }) {
  const models = Object.values(data.models);
  const isAdmin = useUser().role === "admin";
  // Servers and keys are for admins; everyone else sees only what the status shows.
  const servers = useAsync(() => (isAdmin ? api.servers() : Promise.resolve<Server[]>([])), SLOW_MS);
  const keys = useAsync(() => (isAdmin ? api.keys({ page: 1, pageSize: 1, status: "active" }) : Promise.resolve(undefined)), SLOW_MS);
  const attention = attentionOf(data, servers.data ?? [], isAdmin);
  const requests = models.reduce((sum, m) => sum + m.requests, 0);

  const setup = isAdmin && servers.data && keys.data ? setupSteps({ servers: servers.data, models: models.length, keys: keys.data.total, requests }) : [];
  const unfinished = setup.some((step) => !step.done);

  return (
    <div className={`overview ${unfinished ? "with-rail" : ""}`}>
      <div className="overview-main">
        {attention.length > 0 ? (
          <section className="surface stack" aria-label="Needs attention">
            <div className="section-title">
              <h2>Needs attention</h2>
              <span className="count">{attention.length}</span>
            </div>
            <div className="attention">
              {attention.map((item) => (
                <div key={item.key} className={`attention-item ${item.tone}`}>
                  <div>
                    <strong>{item.title}</strong>
                    <span className="dim">{item.text}</span>
                  </div>
                  {item.to ? <Link className="btn small" to={item.to}>{item.action}</Link> : null}
                </div>
              ))}
            </div>
          </section>
        ) : null}

        {models.length === 0 ? (
          <Empty
            icon="cube"
            title="No models yet"
            action={isAdmin ? <Link className="btn primary" to="/models"><Icon name="plus" /> Add a model</Link> : undefined}
          >
            Register the vLLM containers you run. Their traffic, speed and GPU time then appear here.
          </Empty>
        ) : (
          <>
            <RightNow data={data} />
            <Performance status={data} />
          </>
        )}
      </div>
      {unfinished ? <aside className="overview-rail"><GetStarted steps={setup} /></aside> : null}
    </div>
  );
}

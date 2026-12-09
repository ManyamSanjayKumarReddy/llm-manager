import { useState } from "react";

import { api } from "../../api/client";
import type { ModelStatus, StatusData } from "../../api/types";
import { CountUp } from "../../components/CountUp";
import { Icon } from "../../components/Icon";
import { Modal } from "../../components/Modal";
import { Alert, Empty, PageHead, Pill } from "../../components/ui";
import { useAsync } from "../../hooks/useAsync";
import { cacheShare } from "../../lib/cache";
import { clock, exact, seconds } from "../../lib/format";
import { Link } from "../../router/Link";
import { useUser } from "../auth/context";
import { LogsDialog } from "../servers/LogsDialog";
import { GpuStrip } from "./GpuStrip";
import { gpuCount, groupByServer, type Group } from "./groups";

const REFRESH_MS = 2000;

export function Live() {
  const status = useAsync(() => api.status(), REFRESH_MS);
  const data = status.data;
  return (
    <div className="page">
      <PageHead eyebrow="Fleet" title="Live status">
        What your GPUs are doing right now: which models are loaded, who holds each GPU, and what woke or slept recently. Updates every couple of seconds.
      </PageHead>
      {status.error ? <Alert notice={{ kind: "error", text: `Live status unavailable: ${status.error}` }} /> : null}
      {data ? <Content data={data} /> : null}
    </div>
  );
}

function Content({ data }: { data: StatusData }) {
  const models = Object.entries(data.models);
  const groups = groupByServer(data);
  const isAdmin = useUser().role === "admin";
  const held = models.reduce((sum, [, m]) => sum + (m.held ?? 0), 0);
  const [logsOf, setLogsOf] = useState<{ server: string; container: string }>();
  const awake = models.filter(([, m]) => m.state === "awake").length;
  const requests = models.reduce((sum, [, m]) => sum + m.requests, 0);
  const gpus = gpuCount(data);
  const wakes = models.filter(([, m]) => m.avg_wake_s != null);
  const avgWake = wakes.length ? wakes.reduce((s, [, m]) => s + (m.avg_wake_s ?? 0), 0) / wakes.length : null;

  return (
    <div className="overview-main">
      <div>
        <div className="stats">
          <Stat label="Models awake" value={<><CountUp value={awake} />/{models.length}</>} />
          <Stat label="GPUs in use" value={<><CountUp value={gpus.used} />/{gpus.total}</>} />
          <Stat label="Requests since start" value={<CountUp value={requests} />} />
          <Stat label="Average wake" value={avgWake == null ? "–" : seconds(avgWake)} />
          {held > 0 ? <Stat label="Requests held" value={<CountUp value={held} />} /> : null}
        </div>
      </div>

      <div className="section-title">
        <h2>Your servers</h2>
        <span className="count">{groups.length} {groups.length === 1 ? "server" : "servers"} · {models.length} models · router up {seconds(data.uptime_s)}</span>
      </div>
      {models.length === 0 ? (
        <Empty
          icon="cube"
          title="No models yet"
          action={isAdmin ? <Link className="btn primary" to="/models"><Icon name="plus" /> Add a model</Link> : undefined}
        >
          Register the vLLM containers you run, and they appear here.
        </Empty>
      ) : (
        groups.map((group) => (
          <div key={group.name}>
            <ServerGroup group={group} onLogs={isAdmin ? setLogsOf : undefined} />
          </div>
        ))
      )}

      <Modal open={logsOf !== undefined} onClose={() => { setLogsOf(undefined); }} label="Container logs" size="lg">
        {logsOf ? <LogsDialog server={logsOf.server} name={logsOf.container} onClose={() => { setLogsOf(undefined); }} /> : null}
      </Modal>

      <div>
        <section className="surface stack">
          <div className="section-title">
            <h2>Recent events</h2>
            <span className="count">wakes, sleeps and failures</span>
          </div>
          {data.events.length === 0 ? (
            <Empty icon="activity" title="Nothing yet">
              Events appear when a model wakes, sleeps or fails.
            </Empty>
          ) : (
            <ul className="timeline">
              {data.events.map((event, i) => (
                <li key={`${event.t}-${i}`}>
                  <span className="t">{clock(event.t)}</span>
                  <span className={`d ${event.kind}`} />
                  <span>
                    <strong>{event.model ?? "router"}</strong> <span className="dim">{event.kind.replaceAll("_", " ")}{event.detail ? ` · ${event.detail}` : ""}</span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

/** One server: its GPUs on top (who holds each), then its models. */
function ServerGroup({ group, onLogs }: { group: Group; onLogs?: (target: { server: string; container: string }) => void }) {
  const used = group.gpus.filter((g) => g.model !== null).length;
  return (
    <section className="surface server-group" aria-label={`Server ${group.name}`}>
      <div className="server-head">
        <div>
          <h2>{group.name}</h2>
          <p className="server-meta">
            {group.models.length} {group.models.length === 1 ? "model" : "models"}
            {group.gpus.length > 0 ? ` · ${used}/${group.gpus.length} GPUs in use` : ""}
          </p>
        </div>
        {group.gpus.length > 0 ? <GpuStrip group={group} /> : null}
      </div>
      <div className="models in-group">
        {group.models.map(([name, model]) => <ModelCard key={name} name={name} model={model} onLogs={onLogs} />)}
      </div>
    </section>
  );
}

function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="surface stat">
      <span className="value">{value}</span>
      <span className="label">{label}</span>
    </div>
  );
}

function ModelCard({ name, model, onLogs }: { name: string; model: ModelStatus; onLogs?: (target: { server: string; container: string }) => void }) {
  const awake = model.state === "awake";
  const idle = awake && model.inflight === 0 ? model.sleeps_in_s : null;
  return (
    <article className={`surface model ${awake ? "is-awake" : ""}`}>
      <div className="model-head">
        <div>
          <h3>{name}</h3>
          <div className="gpu-chips">
            {model.gpus.map((g) => (
              <span key={g} className="gpu-chip">GPU {g}</span>
            ))}
            {model.priority > 0 ? <span className="gpu-chip prio-chip">Priority {model.priority}</span> : null}
          </div>
        </div>
        <Pill>{model.state}</Pill>
      </div>
      {model.detail && (model.state === "down" || model.state === "starting") ? (
        <p className={`model-note ${model.state}`} role="status">{model.detail}</p>
      ) : null}
      {(model.auto_restarts ?? 0) > 0 ? (
        <p className="model-note starting" role="status">Restarted automatically {model.auto_restarts} {model.auto_restarts === 1 ? "time" : "times"}.</p>
      ) : null}
      <dl className="facts">
        <div><dt>In flight</dt><dd>{model.inflight}</dd></div>
        <div><dt>Waiting</dt><dd>{model.waiting}</dd></div>
        {(model.held ?? 0) > 0 ? <div><dt>Held</dt><dd>{model.held}</dd></div> : null}
        {(model.resumed ?? 0) > 0 ? <div><dt>Resumed</dt><dd>{model.resumed}</dd></div> : null}
        <div><dt>Requests</dt><dd>{model.requests}</dd></div>
        <div><dt>Errors</dt><dd>{model.errors}</dd></div>
        <div><dt>Avg wake</dt><dd>{seconds(model.avg_wake_s)}</dd></div>
        <div><dt>Sleeps in</dt><dd>{idle == null ? "–" : seconds(idle)}</dd></div>
        {model.prefix_cache_queried_tokens != null ? (
          <div title={`Prompt tokens vLLM found in its prefix cache since its container started: ${exact(model.prefix_cache_hit_tokens ?? 0)} of ${exact(model.prefix_cache_queried_tokens)}`}>
            <dt>Cache hits</dt><dd>{cacheShare(model.prefix_cache_hit_tokens ?? 0, model.prefix_cache_queried_tokens)}</dd>
          </div>
        ) : null}
      </dl>
      {onLogs && model.server && model.container ? (
        <div className="model-actions">
          <button type="button" className="btn small" aria-label={`Logs of ${name}`} onClick={() => { onLogs({ server: model.server as string, container: model.container as string }); }}>
            <Icon name="terminal" size={14} /> Logs
          </button>
        </div>
      ) : null}
    </article>
  );
}

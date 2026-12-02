import { useState } from "react";

import { api } from "../../api/client";
import type { ModelStatus, Server, StatusData } from "../../api/types";
import { CountUp } from "../../components/CountUp";
import { Reveal } from "../../components/Reveal";
import { Deco } from "../../components/Stickers";
import { Alert, Empty, PageHead, Pill } from "../../components/ui";
import { Modal } from "../../components/Modal";
import { useAsync } from "../../hooks/useAsync";
import { clock, seconds } from "../../lib/format";
import { Icon } from "../../components/Icon";
import { Link } from "../../router/Link";
import { useUser } from "../auth/context";
import { LogsDialog } from "../servers/LogsDialog";

const REFRESH_MS = 2000;
const SLOW_MS = 10_000; // what the setup steps look at changes rarely

export function Overview() {
  const status = useAsync(() => api.status(), REFRESH_MS);
  const data = status.data;
  return (
    <div className="page">
      <PageHead eyebrow="Live" title="Overview">
        What your GPUs are doing right now: which models are loaded, who holds each GPU, and what woke or slept recently. Updates every couple of seconds.
      </PageHead>
      {status.error ? <Alert notice={{ kind: "error", text: `Live status unavailable: ${status.error}` }} /> : null}
      {data ? <Content data={data} /> : null}
    </div>
  );
}

const NO_SERVER = "this-server";

/** The models of one server and the GPUs they may use, in the order the servers were first seen. */
interface Group {
  name: string;
  models: [string, ModelStatus][];
  gpus: { gpu: number; model: string | null; state: string | null }[];
}

function groupByServer(data: StatusData): Group[] {
  const groups = new Map<string, Group>();
  const of = (name: string) => {
    let group = groups.get(name);
    if (!group) {
      group = { name, models: [], gpus: [] };
      groups.set(name, group);
    }
    return group;
  };
  for (const entry of Object.entries(data.models)) of(entry[1].server ?? NO_SERVER).models.push(entry);
  for (const server of data.servers ?? []) of(server.name).gpus = server.gpus;
  return [...groups.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** Something that needs a person: a model that is down, requests waiting, an agent that is away. */
interface Attention {
  key: string;
  tone: "bad" | "warn";
  title: string;
  text: string;
  to?: string;
  action?: string;
}

function attentionOf(data: StatusData, servers: Server[]): Attention[] {
  const items: Attention[] = [];
  for (const server of servers) {
    if (server.tunnel && !server.tunnel_connected) {
      items.push({ key: `agent-${server.name}`, tone: "bad", title: `The agent on ${server.name} is not connected`, text: "Its models cannot be reached until it is back. Check that the agent is running on that server.", to: "/servers", action: "Open servers" });
    }
  }
  for (const [name, model] of Object.entries(data.models)) {
    if (model.state === "down") {
      const tries = model.auto_restarts ?? 0;
      const extra = tries > 0 ? ` Restarted automatically ${tries} ${tries === 1 ? "time" : "times"}.` : "";
      items.push({ key: `down-${name}`, tone: "bad", title: `${name} is down`, text: `${model.detail ?? "It does not answer."}${extra}`, to: "/servers", action: "Open servers" });
    }
    if ((model.held ?? 0) > 0) {
      items.push({ key: `held-${name}`, tone: "warn", title: `${model.held} ${model.held === 1 ? "request is" : "requests are"} waiting for ${name}`, text: "They were stopped for a more important model and run again once it is done." });
    }
  }
  return items;
}

function Content({ data }: { data: StatusData }) {
  const models = Object.entries(data.models);
  const groups = groupByServer(data);
  const isAdmin = useUser().role === "admin";
  // Servers and keys are for admins; everyone else sees only what the status shows.
  const servers = useAsync(() => (isAdmin ? api.servers() : Promise.resolve<Server[]>([])), SLOW_MS);
  const keys = useAsync(() => (isAdmin ? api.keys({ page: 1, pageSize: 1, status: "active" }) : Promise.resolve(undefined)), SLOW_MS);
  const attention = attentionOf(data, servers.data ?? []);
  const held = models.reduce((sum, [, m]) => sum + (m.held ?? 0), 0);
  const [logsOf, setLogsOf] = useState<{ server: string; container: string }>();
  const awake = models.filter(([, m]) => m.state === "awake").length;
  const requests = models.reduce((sum, [, m]) => sum + m.requests, 0);
  // GPUs are counted per server when the router says so, else from the flat list.
  const gpuTotal = data.servers ? groups.reduce((n, g) => n + g.gpus.length, 0) : Object.keys(data.gpus).length;
  const gpusBusy = data.servers ? groups.reduce((n, g) => n + g.gpus.filter((x) => x.model !== null).length, 0) : Object.values(data.gpus).filter(Boolean).length;
  const wakes = models.filter(([, m]) => m.avg_wake_s != null);
  const avgWake = wakes.length ? wakes.reduce((s, [, m]) => s + (m.avg_wake_s ?? 0), 0) / wakes.length : null;

  return (
    <>
      <Reveal>
        <div className="stats">
          <Stat label="Models awake" value={<><CountUp value={awake} />/{models.length}</>} />
          <Stat label="GPUs in use" value={<><CountUp value={gpusBusy} />/{gpuTotal}</>} />
          <Stat label="Requests since start" value={<CountUp value={requests} />} />
          <Stat label="Average wake" value={avgWake == null ? "–" : seconds(avgWake)} />
          {held > 0 ? <Stat label="Requests held" value={<CountUp value={held} />} /> : null}
        </div>
      </Reveal>

      {attention.length > 0 ? (
        <Reveal>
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
        </Reveal>
      ) : null}

      {isAdmin && servers.data && keys.data ? <GetStarted servers={servers.data} models={models.length} keys={keys.data.total} requests={requests} /> : null}

      <div className="section-title">
        <h2>Your servers</h2>
        <span className="count">{groups.length} {groups.length === 1 ? "server" : "servers"} · {models.length} models · router up {seconds(data.uptime_s)}</span>
      </div>
      {models.length === 0 ? (
        <Empty
          sticker={<Deco name="thinking" size={120} />}
          title="No models yet"
          action={<Link className="btn primary" to="/models"><Icon name="plus" /> Add a model</Link>}
        >
          Register the vLLM containers you run, and they appear here.
        </Empty>
      ) : (
        groups.map((group, i) => (
          <Reveal key={group.name} delay={i * 70}>
            <ServerGroup group={group} onLogs={isAdmin ? setLogsOf : undefined} />
          </Reveal>
        ))
      )}

      <Modal open={logsOf !== undefined} onClose={() => { setLogsOf(undefined); }} label="Container logs" size="lg">
        {logsOf ? <LogsDialog server={logsOf.server} name={logsOf.container} onClose={() => { setLogsOf(undefined); }} /> : null}
      </Modal>

      <Reveal>
        <section className="surface stack">
          <div className="section-title">
            <h2>Recent events</h2>
            <span className="count">wakes, sleeps and failures</span>
          </div>
          {data.events.length === 0 ? (
            <Empty sticker={<Deco name="nap" size={100} />} title="Nothing yet">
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
      </Reveal>
    </>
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
        {group.gpus.length > 0 ? (
          <div className="gpu-strip" aria-label={`GPUs on ${group.name}`}>
            {group.gpus.map((g) => (
              <span key={g.gpu} className={`gpu-cell ${g.model ? (g.state === "awake" ? "used" : "warm") : ""}`}>
                <b>GPU {g.gpu}</b>
                {g.model ? <><span>{g.model}</span><Pill>{g.state ?? "awake"}</Pill></> : <span>free</span>}
              </span>
            ))}
          </div>
        ) : null}
      </div>
      <div className="models in-group">
        {group.models.map(([name, model]) => <ModelCard key={name} name={name} model={model} onLogs={onLogs} />)}
      </div>
    </section>
  );
}

/** The first steps for an admin, until each one is done. Gone once everything is set up. */
function GetStarted({ servers, models, keys, requests }: { servers: Server[]; models: number; keys: number; requests: number }) {
  const steps = [
    { title: "Add a server", text: "Register the machine with GPUs that will run your models.", done: servers.length > 0, to: "/servers", action: "Add a server" },
    { title: "Connect its agent", text: "One command on the server lets Wakeful control its containers, with no open port.", done: servers.some((s) => s.tunnel_connected), to: "/servers", action: "Connect agent" },
    { title: "Verify the server", text: "Checks the GPUs, driver and Docker, and says what to fix before models run.", done: servers.some((s) => s.verified_at !== null), to: "/servers", action: "Verify" },
    { title: "Add a model", text: "Create a vLLM container and register it, or register one you already run.", done: models > 0, to: "/models", action: "Add a model" },
    { title: "Create an API key", text: "Programs call your models with a key.", done: keys > 0, to: "/api-keys", action: "Create a key" },
    { title: "Send a first request", text: "Use the address and example on the Connect page.", done: requests > 0, to: "/connect", action: "Open Connect" },
  ];
  if (steps.every((s) => s.done)) return null;
  const left = steps.filter((s) => !s.done).length;
  return (
    <Reveal>
      <section className="surface stack" aria-label="Get started">
        <div className="section-title">
          <h2>Get started</h2>
          <span className="count">{left} {left === 1 ? "step" : "steps"} left</span>
        </div>
        <div className="checklist">
          {steps.map((step, i) => (
            <div key={step.title} className={`check-step ${step.done ? "done" : ""}`}>
              <span className="check-mark" aria-hidden="true">{step.done ? "✓" : i + 1}</span>
              <div>
                <strong>{step.title}</strong>
                <span className="dim">{step.text}</span>
              </div>
              {step.done ? <span className="dim">Done</span> : <Link className="btn small" to={step.to}>{step.action}</Link>}
            </div>
          ))}
        </div>
      </section>
    </Reveal>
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
    <article className={`surface model ${awake ? "is-awake glow" : ""}`}>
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

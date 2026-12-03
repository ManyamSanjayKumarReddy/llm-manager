import { useState } from "react";

import { api } from "../../api/client";
import { Alert, PageHead } from "../../components/ui";
import { Pagination } from "../../components/Pagination";
import { useAsync } from "../../hooks/useAsync";
import { usePagedList } from "../../hooks/usePagedList";
import { dateTime } from "../../lib/format";
import { Link } from "../../router/Link";

const KINDS = [
  "woke", "sleep", "wake_failed", "sleep_failed", "rejected", "preempt", "resumed",
  "went_down", "back_online", "auto_restart", "restart_gave_up", "restart_failed",
  "alert_model_down", "alert_model_recovered", "alert_agent_offline", "alert_agent_recovered",
  "alert_delivery_failed", "startup",
] as const;

export function History() {
  return (
    <div className="page">
      <PageHead eyebrow="Activity" title="History">
        Every wake, sleep, swap and failure, newest first. Traffic, speed and GPU time are on the <Link to="/overview">Overview</Link>.
      </PageHead>
      <Events />
    </div>
  );
}

function Events() {
  const [model, setModel] = useState("");
  const [kind, setKind] = useState("");
  const names = useAsync(async () => Object.keys((await api.status()).models));
  const events = usePagedList((q) => api.events({ ...q, model, kind }), { model, kind }, { initialPageSize: 10, everyMs: 15_000 });
  const filtered = model !== "" || kind !== "";
  return (
    <div>
      <section className="surface stack">
        <div className="section-title"><h2>Wake &amp; sleep events</h2><span className="count">{events.total} {filtered ? "match" : "recorded"}</span></div>
        <div className="toolbar">
          <select className="input" aria-label="Filter by model" value={model} onChange={(e) => { setModel(e.target.value); }}>
            <option value="">All models</option>
            {(names.data ?? []).map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
          <select className="input" aria-label="Filter by event" value={kind} onChange={(e) => { setKind(e.target.value); }}>
            <option value="">All events</option>
            {KINDS.map((k) => <option key={k} value={k}>{k.replaceAll("_", " ")}</option>)}
          </select>
        </div>
        {events.error ? <Alert notice={{ kind: "error", text: events.error }} /> : null}
        {!events.loading && events.total === 0 ? (
          <p className="no-match">{filtered ? "No events match these filters." : "No events recorded yet."}</p>
        ) : (
          <div className={`table-wrap ${events.fetching ? "fetching" : ""}`}>
            <table className="cards">
              <thead><tr><th>When</th><th>Model</th><th>Event</th><th>Detail</th></tr></thead>
              <tbody>
                {events.items.map((e, i) => (
                  <tr key={`${e.t}-${i}`}>
                    <td className="primary dim">{dateTime(new Date(e.t * 1000).toISOString())}</td>
                    <td data-label="Model">{e.model ?? "router"}</td>
                    <td data-label="Event"><span className="action-chip">{e.kind.replaceAll("_", " ")}</span></td>
                    <td data-label="Detail" className="dim">{e.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Pagination page={events.page} pages={events.pages} total={events.total} pageSize={events.pageSize} noun="events" onPage={events.setPage} onPageSize={events.setPageSize} />
      </section>
    </div>
  );
}

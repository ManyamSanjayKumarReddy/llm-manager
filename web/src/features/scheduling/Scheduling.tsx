import { useState, type ReactNode, type SubmitEvent } from "react";

import { api } from "../../api/client";
import type { SchedulerSettings, SchedulerValues } from "../../api/types";
import { Reveal } from "../../components/Reveal";
import { Alert, Field, PageHead } from "../../components/ui";
import { useAsync } from "../../hooks/useAsync";
import { dateTime, seconds } from "../../lib/format";
import { useToast } from "../toast/context";

/** The form's text boxes. Numbers stay as text until they are checked and sent. */
interface Form {
  queue: string;
  turn: string;
  hold: string;
  stopRunning: boolean;
  stopAfter: string;
  resumeHold: string;
  continueStreams: boolean;
  bufferStreams: boolean;
  autoRestart: string;
  alerts: boolean;
  alertMinutes: string;
  webhook: string;
  wake: string;
  sleep: string;
  reaper: string;
  level: string;
}

const toForm = (v: SchedulerValues): Form => ({
  queue: String(v.queue_timeout_s),
  turn: String(v.min_awake_s),
  hold: String(v.priority_hold_s),
  stopRunning: v.preempt_after_s !== null,
  stopAfter: v.preempt_after_s === null ? "30" : String(v.preempt_after_s),
  resumeHold: String(v.resume_hold_s),
  continueStreams: v.continue_streams,
  bufferStreams: v.buffer_streams,
  autoRestart: String(v.auto_restart_max),
  alerts: v.alerts_enabled,
  alertMinutes: String(v.alert_after_minutes),
  webhook: v.alert_webhook_url ?? "",
  wake: String(v.wake_timeout_s),
  sleep: String(v.sleep_timeout_s),
  reaper: String(v.reaper_interval_s),
  level: String(v.sleep_level),
});

const num = (text: string): number => (text.trim() === "" ? Number.NaN : Number(text));
const isWebAddress = (text: string): boolean => /^https?:\/\/[^\s/]+/i.test(text.trim());

/** The values to send, or the first thing wrong with the form. */
function check(f: Form): { values: SchedulerValues } | { problem: string } {
  const positive: [string, string][] = [
    ["Queue timeout", f.queue],
    ["Wake-up call limit", f.wake],
    ["Sleep call limit", f.sleep],
    ["Idle check interval", f.reaper],
  ];
  for (const [label, text] of positive) {
    if (!(num(text) > 0)) return { problem: `${label} must be more than 0.` };
  }
  for (const [label, text] of [["Turn length", f.turn], ["Priority hold", f.hold], ["Hold time", f.resumeHold]] as const) {
    if (!(num(text) >= 0)) return { problem: `${label} must be 0 or more.` };
  }
  if (f.stopRunning) {
    if (!(num(f.stopAfter) > 0)) return { problem: "Stop after must be more than 0 seconds." };
    if (num(f.stopAfter) >= num(f.queue)) return { problem: "Stop after must be smaller than the queue timeout, or the request gives up first." };
  }
  const tries = num(f.autoRestart);
  if (!Number.isInteger(tries) || tries < 0 || tries > 10) return { problem: "Automatic restarts must be a whole number from 0 to 10." };
  const minutes = num(f.alertMinutes);
  if (!Number.isInteger(minutes) || minutes < 1 || minutes > 1440) return { problem: "Alert after must be a whole number of minutes from 1 to 1440." };
  if (f.webhook.trim() !== "" && !isWebAddress(f.webhook)) return { problem: "The webhook address must start with http:// or https://." };
  return {
    values: {
      queue_timeout_s: num(f.queue),
      min_awake_s: num(f.turn),
      priority_hold_s: num(f.hold),
      preempt_after_s: f.stopRunning ? num(f.stopAfter) : null,
      resume_hold_s: num(f.resumeHold),
      continue_streams: f.continueStreams,
      buffer_streams: f.bufferStreams,
      wake_timeout_s: num(f.wake),
      sleep_timeout_s: num(f.sleep),
      reaper_interval_s: num(f.reaper),
      sleep_level: Number(f.level),
      auto_restart_max: tries,
      alerts_enabled: f.alerts,
      alert_after_minutes: minutes,
      alert_webhook_url: f.webhook.trim() === "" ? null : f.webhook.trim(),
    },
  };
}

const TABS = [
  { id: "scheduling", label: "Scheduling" },
  { id: "long", label: "Long requests" },
  { id: "reliability", label: "Reliability" },
  { id: "alerts", label: "Alerts" },
  { id: "advanced", label: "Advanced" },
] as const;
type TabId = (typeof TABS)[number]["id"];

/** How the router behaves: waiting, turns, priority, stopped requests, crashed models and alerts. */
export function Scheduling() {
  const loaded = useAsync(() => api.schedulerSettings(), undefined, 0);
  return (
    <div className="page">
      <PageHead eyebrow="Admin" title="Scheduling">
        How the router behaves when models share a GPU: how long a request may wait, how long a model keeps its turn, which priority wins, what happens to stopped requests and crashed models, and who is told. Changes apply at once, no restart.
      </PageHead>
      <Alert notice={loaded.error ? { kind: "error", text: loaded.error } : undefined} />
      {loaded.data ? <Editor key={loaded.data.updated_at ?? "unsaved"} settings={loaded.data} onSaved={() => void loaded.reload()} /> : null}
    </div>
  );
}

function Editor({ settings, onSaved }: { settings: SchedulerSettings; onSaved: () => void }) {
  const toast = useToast();
  const [form, setForm] = useState(() => toForm(settings.values));
  const [tab, setTab] = useState<TabId>("scheduling");
  const [saving, setSaving] = useState(false);
  const set = (change: Partial<Form>) => { setForm((f) => ({ ...f, ...change })); };

  const result = check(form);
  const saved = JSON.stringify(toForm(settings.values));
  const changed = JSON.stringify(form) !== saved;
  const isDefault = JSON.stringify(form) === JSON.stringify(toForm(settings.defaults));

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    if (!("values" in result)) return;
    setSaving(true);
    try {
      await api.saveSchedulerSettings(result.values);
      toast.show("success", "Scheduling saved. It is in force now.");
      onSaved();
    } catch (err) {
      toast.show("error", err instanceof Error ? err.message : "That did not work.");
    } finally {
      setSaving(false);
    }
  }

  const input = (label: string, key: keyof Form, unit = "seconds", step = "any") => (
    <Field label={label}>
      <span className="unit-input">
        <input className="input" aria-label={label} type="number" min={0} step={step} inputMode="decimal" required value={String(form[key])} onChange={(e) => { set({ [key]: e.target.value }); }} />
        <span className="dim">{unit}{unit === "seconds" && num(String(form[key])) >= 60 ? ` · ${seconds(num(String(form[key])))}` : ""}</span>
      </span>
    </Field>
  );

  const toggle = (label: string, on: boolean, change: (on: boolean) => void, text: string) => (
    <label className="switch">
      <input type="checkbox" role="switch" aria-label={label} checked={on} onChange={(e) => { change(e.target.checked); }} />
      <span className="track"><i /></span>
      <span className="switch-text">
        <strong>{label}</strong>
        <span className="dim">{text}</span>
      </span>
    </label>
  );

  return (
    <Reveal>
      <form className="stack" onSubmit={(e) => void submit(e)}>
        <div className="tabs" role="tablist" aria-label="Settings topics">
          {TABS.map((t) => (
            <button key={t.id} type="button" role="tab" id={`tab-${t.id}`} aria-selected={tab === t.id} aria-controls={`panel-${t.id}`} className={`tab ${tab === t.id ? "on" : ""}`} onClick={() => { setTab(t.id); }}>
              {t.label}
            </button>
          ))}
        </div>

        <div className="stack" role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
          {tab === "scheduling" ? (
            <>
              <Section title="Waiting requests" intro="When a model is asleep or another model holds its GPU, requests for it wait in line.">
                {input("Queue timeout", "queue")}
                <p className="hint dim">After this long a waiting request gives up with a 503 and a Retry-After header, and your client can try again. Raise it if your requests are long (a 5 minute request needs more than 300 here). Applies to requests that are already waiting, too.</p>
              </Section>
              <Section title="Who goes first" intro="Applies to models that share a GPU on the same server.">
                <div className="row">
                  {input("Turn length", "turn")}
                  {input("Priority hold", "hold")}
                </div>
                <p className="hint dim"><strong>Turn length:</strong> with equal priorities, a model that has been awake this long stops taking new requests when another model is waiting, so the other one can swap in. Requests already running are never cut off.</p>
                <p className="hint dim"><strong>Priority hold:</strong> a lower-priority model waits this long after a higher-priority one last served before it may take the GPU.</p>
              </Section>
            </>
          ) : null}

          {tab === "long" ? (
            <>
              <Section title="Long-running requests" intro="What happens when a high-priority request waits for a lower-priority model that is busy.">
                {toggle("Stop a running lower-priority request", form.stopRunning, (on) => { set({ stopRunning: on }); }, form.stopRunning ? "A waiting higher-priority request may cancel it and take the GPU." : "Off: running requests always finish. The higher-priority request waits, up to the queue timeout.")}
                {form.stopRunning ? (
                  <>
                    {input("Stop after", "stopAfter")}
                    <p className="hint dim">Once a higher-priority request has waited this long, the lower-priority model's running requests are stopped. It must be smaller than the queue timeout. Equal or higher priorities are never stopped.</p>
                  </>
                ) : null}
              </Section>
              {form.stopRunning ? (
                <Section title="Requests that were stopped" intro="Stopped requests do not have to fail: they can wait and run again once the higher-priority work is done.">
                  {input("Hold time", "resumeHold")}
                  <p className="hint dim">A stopped request whose answer had not started is not failed: it waits and runs again, and its client just gets a slower answer. After this long it gets a 503. 0 answers 503 at once. Clients and proxies must allow this wait (for nginx, raise proxy_read_timeout).</p>
                  {num(form.resumeHold) > 0 ? (
                    <>
                      {toggle("Carry on answers that were already streaming", form.continueStreams, (on) => { set({ continueStreams: on }); }, form.continueStreams ? "Plain-text streams continue from the text already sent." : "Off: they end with an error and the client asks again.")}
                      <p className="hint dim">The model is asked to continue from the exact text the client already has, so the answer is coherent but not word for word what an uninterrupted run would have said. Only plain chat and completion text is carried on.</p>
                      {toggle("Hold back answers that cannot be carried on", form.bufferStreams, (on) => { set({ bufferStreams: on }); }, form.bufferStreams ? "Sent only when complete, so a stop runs them again in full." : "Off: they stream as they come and end with an error if stopped.")}
                      <p className="hint dim">For streams with tool calls, structured output, reasoning, several choices, log-probabilities or a fixed seed. The router keeps the answer until it is complete and only then sends it. The cost: these streams show no text as it is produced. Answers longer than 4 MB are sent as they come.</p>
                    </>
                  ) : null}
                </Section>
              ) : null}
            </>
          ) : null}

          {tab === "reliability" ? (
            <Section title="Crashed models" intro="A model whose container stops or stops answering shows as down, with the reason, and can be restarted from the Servers page.">
              {input("Automatic restarts", "autoRestart", "times in a row", "1")}
              <p className="hint dim">Restart a crashed container by itself, up to this many times in a row (0 never restarts). A container that stayed up for ten minutes starts counting from zero again. A container you stopped yourself is never restarted. Needs the container linked to its model and the server's agent connected.</p>
            </Section>
          ) : null}

          {tab === "alerts" ? (
            <Section title="Alerts" intro="Say so when a server's agent or a model stays down, and again when it is back.">
              {toggle("Raise alerts", form.alerts, (on) => { set({ alerts: on }); }, form.alerts ? "Alerts appear in the History and the Overview." : "Off: nothing is raised.")}
              {form.alerts ? (
                <>
                  {input("Alert after", "alertMinutes", "minutes", "1")}
                  <Field label="Webhook address (optional)">
                    <input className="input" aria-label="Webhook address" type="url" inputMode="url" placeholder="https://hooks.slack.com/services/..." value={form.webhook} onChange={(e) => { set({ webhook: e.target.value }); }} />
                  </Field>
                  <p className="hint dim">One alert per incident, once the problem has lasted this long. With a webhook address, every alert is also posted there as JSON (a <code>text</code> field makes it work with Slack and Teams).</p>
                </>
              ) : null}
            </Section>
          ) : null}

          {tab === "advanced" ? (
            <Section title="Wake and sleep" intro="Rarely needs changing.">
              <div className="row">
                {input("Wake-up call limit", "wake")}
                {input("Sleep call limit", "sleep")}
                {input("Idle check interval", "reaper")}
              </div>
              <Field label="Sleep level">
                <select className="input" value={form.level} onChange={(e) => { set({ level: e.target.value }); }}>
                  <option value="1">1 · weights kept in CPU RAM (fast wake)</option>
                  <option value="2">2 · weights dropped (slow wake, less RAM)</option>
                </select>
              </Field>
            </Section>
          ) : null}
        </div>

        {"problem" in result ? <div className="alert error" role="alert">{result.problem}</div> : null}
        <div className="actions-bar">
          <button className="btn primary" type="submit" disabled={saving || !changed || "problem" in result}>{saving ? "Saving…" : "Save changes"}</button>
          <button className="btn" type="button" disabled={isDefault} onClick={() => { setForm(toForm(settings.defaults)); }}>Reset to defaults</button>
          {changed ? <span className="pill warn"><span className="dot" />Unsaved changes</span> : null}
          <span className="foot-hint">{settings.updated_at ? `Last saved by ${settings.updated_by ?? "an admin"}, ${dateTime(settings.updated_at)}.` : "Never saved: the built-in values are in use."}</span>
        </div>
      </form>
    </Reveal>
  );
}

function Section({ title, intro, children }: { title: string; intro: string; children: ReactNode }) {
  return (
    <section className="surface stack-sm">
      <div>
        <h2>{title}</h2>
        <p className="hint dim">{intro}</p>
      </div>
      {children}
    </section>
  );
}

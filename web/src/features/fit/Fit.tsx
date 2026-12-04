import { useState, type SubmitEvent } from "react";

import { ApiError, api } from "../../api/client";
import type { FitRequest, FitResult, FitTrust, FitVerdict, Server } from "../../api/types";
import { PresetNumber } from "../../components/Controls";
import { Alert, Empty, Field, PageHead, Pill, type Tone } from "../../components/ui";
import { useAsync } from "../../hooks/useAsync";
import { imageRef, vllmProblems } from "../../lib/vllmCommand";
import { Link } from "../../router/Link";
import { CONTEXTS, DEFAULTS, paramsOf, type Form } from "../models/form";
import { GptOssAdvice } from "../models/GptOssAdvice";
import { GpuPicker } from "../models/GpuPicker";
import { serverLabel } from "../servers/label";

const VERDICTS: Record<FitVerdict, { text: string; tone: Tone }> = {
  fits: { text: "fits", tone: "ok" },
  close: { text: "tight", tone: "warn" },
  unknown: { text: "cannot tell", tone: "idle" },
  does_not_fit: { text: "does not fit", tone: "bad" },
};

const TRUST: Record<FitTrust, string> = {
  measured: "Measured: this model ran on this kind of GPU.",
  calibrated: "Calibrated: based on a similar model that was measured.",
  estimated: "Estimated: calculated only, so the margin is wider.",
  unsupported: "Not supported.",
};

const gb = (bytes: number) => `${(bytes / 2 ** 30).toFixed(1)} GB`;
const count = (n: number) => n.toLocaleString("en-US");
const reachable = (s: Server) => s.tunnel_connected || s.has_agent;

function requestOf(form: Form): FitRequest {
  return {
    model: form.model,
    image: imageRef(form.imageTag),
    gpus: form.gpus,
    max_model_len: Number(form.maxModelLen),
    max_num_seqs: Number(form.maxNumSeqs),
    memory_share: Number(form.memoryShare),
    extra_args: paramsOf(form).extraArgs.trim().replace(/\s+/g, " "),
    ...(form.hfToken ? { hf_token: form.hfToken } : {}),
  };
}

/** Would a model, with these settings, fit on a server? Asked before anything is started. */
export function Fit() {
  const servers = useAsync(() => api.servers());
  const [form, setForm] = useState<Form>(DEFAULTS);
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<{ asked: string; result?: FitResult; error?: string }>();
  const set = (patch: Partial<Form>) => { setForm((f) => ({ ...f, ...patch })); };

  const all = servers.data ?? [];
  const chosen = all.find((s) => s.name === form.server) ?? all.find(reachable) ?? all[0];
  const pickServer = (server: string) => {
    const cards = all.find((s) => s.name === server)?.gpu_count ?? 0;
    const kept = form.gpus.filter((g) => g < cards);
    set({ server, gpus: kept.length > 0 ? kept : [0] });
  };

  const request = requestOf(form);
  const asked = JSON.stringify([chosen?.name, request]);
  const shown = answer?.asked === asked ? answer : undefined; // changed settings need a new check
  const problem = form.model === "" ? undefined : form.model.includes("/") ? vllmProblems(paramsOf(form))[0] : "Model: the full Hugging Face id, such as openai/gpt-oss-20b.";
  const possible = chosen !== undefined && reachable(chosen) && form.model !== "" && problem === undefined;

  async function check(event: SubmitEvent) {
    event.preventDefault();
    if (!chosen || !possible) return;
    setBusy(true);
    try {
      setAnswer({ asked, result: await api.checkFit(chosen.name, request) });
    } catch (err) {
      setAnswer({ asked, error: err instanceof ApiError ? err.message : "The check failed." });
    }
    setBusy(false);
  }

  return (
    <div className="page">
      <PageHead eyebrow="Fleet" title="Will it fit?">
        Check a model against a server before you start it: GPU memory while it is awake, and server RAM for its sleep copy. Nothing is started or changed.
      </PageHead>
      {servers.error ? <div className="alert error" role="alert">{servers.error}</div> : null}
      {servers.loading ? (
        <div className="skeleton" aria-hidden="true" />
      ) : all.length === 0 ? (
        <section className="surface">
          <Empty icon="server" title="No servers yet">
            Add one on the <Link to="/servers">Servers</Link> page, with its agent, then come back.
          </Empty>
        </section>
      ) : (
        <div className="fit-grid">
          <form className="surface stack" aria-label="What to check" onSubmit={(e) => void check(e)}>
            <h2>What to check</h2>
            <Field label="Hugging Face model">
              <input className="input" type="text" placeholder="openai/gpt-oss-20b" spellCheck={false} autoCapitalize="none" autoComplete="off" value={form.model} onChange={(e) => { set({ model: e.target.value.trim() }); }} />
            </Field>
            <Field label="Server">
              <select className="input" value={chosen?.name ?? ""} onChange={(e) => { pickServer(e.target.value); }}>
                {all.map((s) => <option key={s.name} value={s.name}>{serverLabel(s)}</option>)}
              </select>
            </Field>
            {chosen && !reachable(chosen) ? <p className="hint dim">{chosen.name} has no connected agent, so its GPU and RAM cannot be read.</p> : null}
            <div className="field">
              <span>GPUs it fills while awake</span>
              <GpuPicker count={chosen?.gpu_count ?? 0} value={form.gpus} onChange={(gpus) => { set({ gpus }); }} />
            </div>
            <PresetNumber label="Context length (tokens)" options={CONTEXTS} value={form.maxModelLen} onChange={(v) => { set({ maxModelLen: v }); }} min={256} />
            <div className="field-row">
              <Field label="Requests at once">
                <input className="input" type="number" min={1} inputMode="numeric" value={form.maxNumSeqs} onChange={(e) => { set({ maxNumSeqs: e.target.value }); }} />
              </Field>
              <Field label={`GPU memory share · ${Math.round(Number(form.memoryShare) * 100)}%`}>
                <input className="range" type="range" min={0.5} max={0.98} step={0.01} value={form.memoryShare} onChange={(e) => { set({ memoryShare: e.target.value }); }} aria-label="GPU memory share" />
              </Field>
            </div>
            <GptOssAdvice form={form} server={chosen} onApply={set} />
            <details className="advanced">
              <summary>Image, arguments and token</summary>
              <div className="advanced-body">
                <Field label="vLLM image">
                  <input className="input" type="text" spellCheck={false} value={form.imageTag} onChange={(e) => { set({ imageTag: e.target.value.trim() }); }} />
                </Field>
                <Field label="Extra vLLM arguments">
                  <input className="input" type="text" spellCheck={false} placeholder="--dtype bfloat16" value={form.extraArgs} onChange={(e) => { set({ extraArgs: e.target.value }); }} />
                </Field>
                <Field label="Hugging Face token (gated models only)">
                  <input className="input" type="password" autoComplete="new-password" spellCheck={false} placeholder="hf_…" value={form.hfToken} onChange={(e) => { set({ hfToken: e.target.value.trim() }); }} />
                </Field>
                <p className="hint dim">The token is sent to Wakeful with the check, used to read the model&rsquo;s files, and not stored.</p>
              </div>
            </details>
            {problem ? <Alert notice={{ kind: "error", text: problem }} /> : null}
            <button type="submit" className="btn primary" disabled={!possible || busy}>{busy ? "Checking…" : "Check the fit"}</button>
          </form>

          <section className="surface stack" aria-label="Answer">
            <h2>Answer</h2>
            {shown?.error ? <Alert notice={{ kind: "error", text: shown.error }} /> : null}
            {shown?.result ? (
              <FitAnswer result={shown.result} onApply={set} />
            ) : shown?.error ? null : (
              <p className="dim hint">Enter a model and press &ldquo;Check the fit&rdquo;. Wakeful reads the model&rsquo;s file headers on Hugging Face (not the weights) and the server&rsquo;s GPU and free RAM.</p>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

function FitAnswer({ result, onApply }: { result: FitResult; onApply: (patch: Partial<Form>) => void }) {
  const { gpu, ram, suggestion, verdict } = result;
  return (
    <div className="fit" aria-label="Fit result" role="status">
      <p className="fit-head">
        <Pill tone={VERDICTS[verdict].tone}>{VERDICTS[verdict].text}</Pill>
        <span className="dim">{result.server} · {result.gpu_name} · {gb(result.gpu_total)}</span>
      </p>
      {result.sharing.length > 0 ? <p className="dim">Shares the GPU with {result.sharing.join(", ")}.</p> : null}
      {gpu ? (
        <div className="fit-part">
          <p className="fit-head"><Pill tone={VERDICTS[gpu.verdict].tone}>{VERDICTS[gpu.verdict].text}</Pill> <strong>GPU while awake</strong></p>
          <p>Weights {gb(gpu.weights)} + vLLM {gb(gpu.runtime)} leave {gb(gpu.kv_room)} of the memory share for the cache: about {count(gpu.kv_tokens)} tokens ({count(gpu.safe_kv_tokens)} with the safety margin).</p>
          <p>{gpu.full_length_requests > 0 ? `Room for ${count(gpu.full_length_requests)} full-length request${gpu.full_length_requests === 1 ? "" : "s"} at the same time.` : "Not even one full-length request fits with the margin."}</p>
          <p className="dim">{TRUST[gpu.label]}</p>
        </div>
      ) : null}
      {ram ? (
        <div className="fit-part">
          <p className="fit-head"><Pill tone={VERDICTS[ram.verdict].tone}>{VERDICTS[ram.verdict].text}</Pill> <strong>Server RAM for its sleep copy</strong></p>
          <p>Needs about {gb(ram.expected)}, at most {gb(ram.high)}.{ram.available !== null && ram.left !== null ? ` Free now: ${gb(ram.available)}, so ${ram.left < 0 ? `${gb(-ram.left)} short` : `${gb(ram.left)} would be left`}.` : ""}</p>
          <p className="dim">{TRUST[ram.label]}</p>
        </div>
      ) : null}
      {result.notes.length > 0 ? (
        <div className="findings">
          {result.notes.map((note) => <div key={note} className="finding">{note}</div>)}
        </div>
      ) : null}
      {suggestion ? (
        <div className="callout offer">
          <span>With a {Math.round(suggestion.memory_share * 100)}% memory share and a context of {count(suggestion.max_model_len)} tokens it fits on the GPU.</span>
          <button type="button" className="btn small" onClick={() => { onApply({ memoryShare: String(suggestion.memory_share), maxModelLen: String(suggestion.max_model_len) }); }}>Use these settings</button>
        </div>
      ) : null}
    </div>
  );
}

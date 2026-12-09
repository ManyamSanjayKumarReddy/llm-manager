import { useEffect, useState, type SubmitEvent } from "react";

import { api } from "../../api/client";
import type { Container, ContainerSettings } from "../../api/types";
import { ModalHeader } from "../../components/Modal";
import { Field } from "../../components/ui";
import { useAsync } from "../../hooks/useAsync";
import { useToast } from "../toast/context";
import { changesFor, fromSettings, type Form } from "./recreate";

interface Props {
  server: string;
  container: Container;
  onClose: () => void;
  /** The container was replaced: refresh whatever shows it. */
  onRecreated: () => void;
}

/** Change a container's settings and replace it: the same container, model and port, started again from the new settings. */
export function RecreateDialog(props: Props) {
  const loaded = useAsync(() => api.containerSettings(props.server, props.container.name), undefined, props.container.name);
  if (loaded.data) return <RecreateForm {...props} settings={loaded.data} />;
  return (
    <>
      <ModalHeader title={`Edit and recreate · ${props.container.name}`} onClose={props.onClose} />
      <div className="modal-body">
        {loaded.error ? <div className="alert error" role="alert">{loaded.error}</div> : <div className="skeleton" aria-hidden="true" />}
      </div>
    </>
  );
}

function RecreateForm({ server, container, settings, onClose, onRecreated }: Props & { settings: ContainerSettings }) {
  const toast = useToast();
  const [form, setForm] = useState<Form>(() => fromSettings(settings));
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<{ text?: string; problem?: string }>({});

  const changes = changesFor(settings, form);
  const changed = Object.keys(changes).length;
  const key = JSON.stringify(changes);

  // The real command, as the agent would build it, a moment after the last keystroke: a refused setting is explained here, before anything is touched.
  useEffect(() => {
    let current = true;
    const timer = setTimeout(() => {
      api.previewRecreate(server, container.name, changes).then(
        (shown) => { if (current) setPreview({ text: shown.command }); },
        (err: unknown) => { if (current) setPreview({ problem: err instanceof Error ? err.message : "Could not build the command." }); },
      );
    }, 400);
    return () => { current = false; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` stands for `changes`
  }, [key, server, container.name]);

  function set<K extends keyof Form>(name: K, value: Form[K]) {
    setForm((f) => ({ ...f, [name]: value }));
  }

  async function recreate(event: SubmitEvent) {
    event.preventDefault();
    if (changed === 0) return;
    setBusy(true);
    try {
      await api.recreateContainer(server, container.name, changes);
      toast.show("success", `${container.name} was recreated${container.registered_as ? `; “${container.registered_as}” is loading again` : ""}.`);
      onRecreated();
    } catch (err) {
      toast.show("error", err instanceof Error ? err.message : "That did not work.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={(e) => { void recreate(e); }}>
      <ModalHeader title={`Edit and recreate · ${container.name}`} subtitle="Change the settings, then replace the container with one made from them." onClose={onClose} />
      <div className="modal-body">
            <p className="dim">
              <strong>{settings.model}</strong> · port {settings.port} · GPU {settings.gpus.join(", ")}. The name, model, port and GPUs stay as they are, because they tie this container to {container.registered_as ? `“${container.registered_as}”` : "its model"}.
            </p>
            <div className="row">
              <Field label="Image"><input className="input" type="text" spellCheck={false} value={form.image} onChange={(e) => { set("image", e.target.value); }} /></Field>
              <Field label="Extra arguments"><input className="input" type="text" spellCheck={false} placeholder="e.g. --dtype auto" value={form.extraArgs} onChange={(e) => { set("extraArgs", e.target.value); }} /></Field>
            </div>
            <div className="row">
              <Field label="Longest context (tokens)"><input className="input" type="number" min={256} value={form.maxModelLen} onChange={(e) => { set("maxModelLen", e.target.value); }} /></Field>
              <Field label="Requests at once"><input className="input" type="number" min={1} value={form.maxNumSeqs} onChange={(e) => { set("maxNumSeqs", e.target.value); }} /></Field>
              <Field label="GPU memory share"><input className="input" type="number" min={0.1} max={0.98} step={0.01} value={form.memoryShare} onChange={(e) => { set("memoryShare", e.target.value); }} /></Field>
            </div>
            <div className="row">
              <Field label="Memory limit (GB)"><input className="input" type="number" min={1} placeholder="No limit" value={form.memoryGb} onChange={(e) => { set("memoryGb", e.target.value); }} /></Field>
              <Field label="CPU limit"><input className="input" type="number" min={0.1} step="any" placeholder="No limit" value={form.cpus} onChange={(e) => { set("cpus", e.target.value); }} /></Field>
            </div>
            <label className="check-line"><input type="checkbox" checked={form.toolCalling} onChange={(e) => { set("toolCalling", e.target.checked); }} /> Tool calling</label>
            {form.toolCalling ? <Field label="Tool-call parser"><input className="input" type="text" spellCheck={false} value={form.toolParser} onChange={(e) => { set("toolParser", e.target.value); }} /></Field> : null}
            <label className="check-line"><input type="checkbox" checked={form.allowLongContext} onChange={(e) => { set("allowLongContext", e.target.checked); }} /> Allow a context longer than the model says it supports</label>
            <label className="check-line"><input type="checkbox" checked={form.autoRestart} onChange={(e) => { set("autoRestart", e.target.checked); }} /> Start again by itself after a reboot</label>
            <div className="row">
              <div className="stack-tight">
                <Field label="API key">
                  <input className="input" type="password" autoComplete="new-password" spellCheck={false} disabled={form.removeApiKey} placeholder={settings.has_api_key ? "Leave empty to keep the current key" : "Leave empty for none"} value={form.apiKey} onChange={(e) => { set("apiKey", e.target.value.trim()); }} />
                </Field>
                {settings.has_api_key ? <label className="check-line"><input type="checkbox" aria-label="Remove the API key" checked={form.removeApiKey} disabled={form.apiKey !== ""} onChange={(e) => { set("removeApiKey", e.target.checked); }} /> Remove the key</label> : null}
              </div>
              <div className="stack-tight">
                <Field label="Hugging Face token">
                  <input className="input" type="password" autoComplete="new-password" spellCheck={false} disabled={form.removeHfToken} placeholder={settings.has_hf_token ? "Leave empty to keep the current token" : "Leave empty for none"} value={form.hfToken} onChange={(e) => { set("hfToken", e.target.value.trim()); }} />
                </Field>
                {settings.has_hf_token ? <label className="check-line"><input type="checkbox" aria-label="Remove the token" checked={form.removeHfToken} disabled={form.hfToken !== ""} onChange={(e) => { set("removeHfToken", e.target.checked); }} /> Remove the token</label> : null}
              </div>
            </div>
            <p className="hint dim">A key or token you do not type here is kept as it is. They stay on the server and are never shown.</p>

            <h3>The command it will be made with</h3>
            {preview.problem ? <div className="alert error" role="alert">{preview.problem}</div> : null}
            <pre className="command wrap" aria-label="New container command" tabIndex={0}>{preview.text ?? "…"}</pre>
      </div>
      <footer className="modal-foot">
        <p className="confirm-text">
          The container is stopped and replaced. {container.registered_as ? `“${container.registered_as}” cannot answer until the new one has loaded (a minute or more). ` : ""}Refused while its model is busy; if the new container cannot start, the old one is put back.
        </p>
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button type="submit" className="btn primary" disabled={busy || changed === 0 || preview.problem !== undefined}>{busy ? "Recreating…" : "Recreate container"}</button>
      </footer>
    </form>
  );
}

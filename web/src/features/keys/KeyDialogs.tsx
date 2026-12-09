import { useState, type SubmitEvent } from "react";

import { api } from "../../api/client";
import type { ApiKey } from "../../api/types";
import { Field } from "../../components/ui";
import { useToast } from "../toast/context";

/** Which models a key may call: nothing ticked means all of them. */
export function ModelChoice(props: { names: string[]; chosen: string[]; onChange: (chosen: string[]) => void }) {
  return (
    <div className="field">
      <span>Allowed models · none selected means all</span>
      <div className="chips">
        {props.names.map((name) => (
          <label key={name} className="chip-check">
            <input type="checkbox" checked={props.chosen.includes(name)} onChange={(e) => { props.onChange(e.target.checked ? [...props.chosen, name] : props.chosen.filter((n) => n !== name)); }} />
            <span>{name}</span>
          </label>
        ))}
      </div>
    </div>
  );
}

const same = (a: string[], b: string[]) => a.length === b.length && [...a].sort().join("\n") === [...b].sort().join("\n");

/** Change a live key's label, models and rate limit. The key itself stays the same, and so does what programs send. */
export function EditKeyForm(props: { apiKey: ApiKey; modelNames: string[]; onSaved: () => void; onCancel: () => void }) {
  const { apiKey } = props;
  const toast = useToast();
  const [label, setLabel] = useState(apiKey.label);
  const [rpm, setRpm] = useState(apiKey.rpm_limit ? String(apiKey.rpm_limit) : "");
  const [chosen, setChosen] = useState(apiKey.allowed_models ?? []);
  const [busy, setBusy] = useState(false);
  // A model that was removed since the key was made stays listed, so it can be unticked.
  const names = [...props.modelNames, ...(apiKey.allowed_models ?? []).filter((n) => !props.modelNames.includes(n))];

  async function save(event: SubmitEvent) {
    event.preventDefault();
    const changes: Parameters<typeof api.updateKey>[1] = {};
    if (label.trim() !== apiKey.label) changes.label = label.trim();
    if (!same(chosen, apiKey.allowed_models ?? [])) changes.allowed_models = chosen.length > 0 ? chosen : null;
    const limit = rpm ? Number(rpm) : null;
    if (limit !== apiKey.rpm_limit) changes.rpm_limit = limit;
    if (Object.keys(changes).length === 0) { props.onCancel(); return; }
    setBusy(true);
    try {
      await api.updateKey(apiKey.id, changes);
      toast.show("success", `“${label.trim()}” updated. It applies from the next request.`);
      props.onSaved();
    } catch (err) {
      toast.show("error", err instanceof Error ? err.message : "Could not change the key.");
    }
    setBusy(false);
  }

  return (
    <form className="stack" onSubmit={(e) => void save(e)}>
      <h2>Edit “{apiKey.label}”</h2>
      <p className="dim">The key itself does not change: programs keep using it, with the new settings from their next request.</p>
      <Field label="Label">
        <input className="input" type="text" required maxLength={100} value={label} onChange={(e) => { setLabel(e.target.value); }} />
      </Field>
      <Field label="Requests per minute">
        <input className="input" type="number" min={1} max={100000} placeholder="Unlimited" value={rpm} onChange={(e) => { setRpm(e.target.value); }} />
      </Field>
      <ModelChoice names={names} chosen={chosen} onChange={setChosen} />
      <div className="actions">
        <button className="btn" type="button" onClick={props.onCancel}>Cancel</button>
        <button className="btn primary" type="submit" disabled={busy || label.trim() === ""}>Save changes</button>
      </div>
    </form>
  );
}

/** A key's full token, shown to an admin who asked for it. */
export function ShownKey(props: { label: string; token: string; onClose: () => void }) {
  const [copied, setCopied] = useState<"yes" | "failed">();
  async function copy() {
    try {
      await navigator.clipboard.writeText(props.token);
      setCopied("yes");
    } catch {
      setCopied("failed");
    }
  }
  return (
    <div className="stack">
      <h2>“{props.label}”</h2>
      <p className="dim">Anyone with this key can call the models it allows. Looking at it is written to the audit log.</p>
      <code className="token-box">{props.token}</code>
      <div className="actions">
        <button className="btn" type="button" onClick={props.onClose}>Close</button>
        <button className="btn primary" type="button" onClick={() => void copy()}>
          {copied === "yes" ? "Copied" : copied === "failed" ? "Select and copy it manually" : "Copy key"}
        </button>
      </div>
    </div>
  );
}

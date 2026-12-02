import { useState, type SubmitEvent } from "react";

import { api } from "../../api/client";
import type { CreatedAccessToken } from "../../api/types";
import { CopyButton } from "../../components/CopyButton";
import { Modal } from "../../components/Modal";
import { Field, Pill } from "../../components/ui";
import { useAsync } from "../../hooks/useAsync";
import { ago } from "../../lib/format";
import { useToast } from "../toast/context";

/** Read-only tokens for programs that ask Wakeful about itself, such as the MCP server. */
export function AccessTokens({ onCreated, version = 0 }: { onCreated?: (token: string) => void; version?: number }) {
  const toast = useToast();
  const tokens = useAsync(() => api.accessTokens(), undefined, version); // a new version reloads
  const [label, setLabel] = useState("");
  const [created, setCreated] = useState<CreatedAccessToken>();
  const [revoking, setRevoking] = useState<{ id: string; label: string }>();

  async function create(event: SubmitEvent) {
    event.preventDefault();
    try {
      const made = await api.createAccessToken(label.trim());
      setCreated(made);
      onCreated?.(made.token);
      setLabel("");
      await tokens.reload();
    } catch (err) {
      toast.show("error", err instanceof Error ? err.message : "Could not create the token.");
    }
  }

  async function revoke() {
    if (!revoking) return;
    try {
      await api.revokeAccessToken(revoking.id);
      toast.show("success", `“${revoking.label}” revoked.`);
      await tokens.reload();
    } catch (err) {
      toast.show("error", err instanceof Error ? err.message : "Could not revoke the token.");
    }
    setRevoking(undefined);
  }

  const items = Array.isArray(tokens.data) ? tokens.data : [];
  return (
    <section className="surface stack" aria-label="Access tokens">
      <div className="section-title"><h2>Access tokens</h2><span className="count">Step 1 · read-only</span></div>
      <p className="dim">For an AI assistant through the Wakeful MCP server. A token can read models, servers, usage and events. It cannot call a model, change anything, or see people, keys or the audit trail.</p>
      <form className="row" onSubmit={(e) => void create(e)}>
        <Field label="Token name">
          <input className="input" type="text" required maxLength={100} placeholder="e.g. my-assistant" value={label} onChange={(e) => { setLabel(e.target.value); }} />
        </Field>
        <div><button className="btn primary" type="submit">Create token</button></div>
      </form>
      {created ? (
        <div className="new-access-token" role="status">
          <p><strong>Copy the token for “{created.label}” now.</strong> <span className="dim">It is shown only once.</span></p>
          <code className="token-box">{created.token}</code>
          <div className="row">
            <CopyButton value={created.token} label="access token" />
            <button className="btn small" type="button" onClick={() => { setCreated(undefined); }}>Done</button>
          </div>
        </div>
      ) : null}
      {tokens.error ? <p className="hint dim">Could not list the tokens: {tokens.error}</p> : null}
      {items.length > 0 ? (
        <div className="table-wrap">
          <table className="cards">
            <thead><tr><th>Name</th><th>Token</th><th>Last used</th><th>Status</th><th /></tr></thead>
            <tbody>
              {items.map((token) => (
                <tr key={token.id}>
                  <td className="primary"><strong>{token.label}</strong><div className="dim">by {token.created_by ?? "command line"}</div></td>
                  <td data-label="Token" className="mono">{token.prefix}…</td>
                  <td data-label="Last used" className="dim">{ago(token.last_used_at)}</td>
                  <td data-label="Status">{token.revoked_at ? <Pill tone="bad">revoked</Pill> : <Pill tone="ok">active</Pill>}</td>
                  <td data-label="" className="r">
                    {token.revoked_at ? null : (
                      <button className="btn small danger" type="button" onClick={() => { setRevoking({ id: token.id, label: token.label }); }}>Revoke token</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      <Modal open={revoking !== undefined} onClose={() => { setRevoking(undefined); }} label="Revoke access token">
        <form method="dialog" onSubmit={(e) => { e.preventDefault(); void revoke(); }}>
          <h2>Revoke “{revoking?.label}”?</h2>
          <p className="dim">Whatever uses this token can no longer read anything. This cannot be undone.</p>
          <div className="actions">
            <button className="btn" type="button" onClick={() => { setRevoking(undefined); }}>Cancel</button>
            <button className="btn danger" type="submit">Yes, revoke</button>
          </div>
        </form>
      </Modal>
    </section>
  );
}

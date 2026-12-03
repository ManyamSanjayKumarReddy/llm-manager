import { useState, type SubmitEvent } from "react";

import { checkAccessToken, type TokenCheck } from "../../api/client";
import { BRAND } from "../../brand";
import { CopyButton } from "../../components/CopyButton";
import { Field, PageHead } from "../../components/ui";
import { AccessTokens } from "./AccessTokens";
import { clientCommand, clientJson, mcpAddress, TOOLS } from "./setup";

/** Everything about letting an AI assistant read Wakeful: token, setup, a test, and what it sees. */
export function Mcp() {
  const [token, setToken] = useState(""); // the token just made; kept only while this page is open
  const [version, setVersion] = useState(0); // bumps to re-read "last used"
  return (
    <div className="page">
      <PageHead eyebrow="Developers" title="MCP">
        Let an AI assistant ask Wakeful about your models and GPU servers. It can only read: nothing can be started, stopped or changed through it.
      </PageHead>
      <div className="mcp-grid">
        <div className="mcp-steps">
          <AccessTokens onCreated={setToken} version={version} />
          <Setup token={token} />
          <Test key={token} initial={token} onTested={() => { setVersion((v) => v + 1); }} />
        </div>
        <aside className="mcp-side">
          <section className="surface stack" aria-label="What it can answer">
            <div className="section-title"><h2>What it can answer</h2><span className="count">{TOOLS.length} tools</span></div>
            <dl className="mcp-tools">
              {TOOLS.map((t) => <div key={t.name}><dt>{t.name}</dt><dd>{t.text}</dd></div>)}
            </dl>
          </section>
          <section className="surface stack" aria-label="What a token can see">
            <h2>What a token can see</h2>
            <p className="dim hint">Models, servers, usage per key name and events. Not people, API keys, the audit trail or container logs.</p>
            <p className="dim hint">Whatever the assistant reads is sent to the model behind it. Connect only an assistant that may see that.</p>
          </section>
        </aside>
      </div>
    </div>
  );
}

const CLIENTS = [
  { id: "command", label: "Claude Code" },
  { id: "json", label: "JSON config" },
] as const;

function Setup({ token }: { token: string }) {
  const [client, setClient] = useState<(typeof CLIENTS)[number]["id"]>("command");
  const origin = window.location.origin;
  const code = client === "command" ? clientCommand(origin, token) : clientJson(origin, token);
  return (
    <section className="surface stack" aria-label="Add it to your assistant">
      <div className="section-title"><h2>Add it to your assistant</h2><span className="count">Step 2</span></div>
      <p className="dim hint">Nothing to install: {BRAND.name} is the MCP server, at <code>{mcpAddress(origin)}</code>. Run this on the computer where your assistant runs. With a self-signed certificate, tell the assistant to trust it (for Claude Code, set <code>NODE_EXTRA_CA_CERTS</code> to the certificate file).</p>
      <div className="mcp-bar">
        <div className="segmented" role="group" aria-label="Assistant">
          {CLIENTS.map((c) => <button key={c.id} type="button" aria-pressed={client === c.id} onClick={() => { setClient(c.id); }}>{c.label}</button>)}
        </div>
        <CopyButton value={code} label="setup" />
      </div>
      <pre className="command" aria-label="Setup"><code>{code}</code></pre>
      {token ? <p className="hint dim">Your new token is filled in. It disappears when you leave this page.</p> : <p className="hint dim">Create a token above and it is filled in here.</p>}
    </section>
  );
}

function Test({ initial, onTested }: { initial: string; onTested: () => void }) {
  const [token, setToken] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<TokenCheck>();
  const [error, setError] = useState<string>();

  async function run(event: SubmitEvent) {
    event.preventDefault();
    setBusy(true);
    setResult(undefined);
    setError(undefined);
    try {
      setResult(await checkAccessToken(token.trim()));
      onTested();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The check could not be run.");
    }
    setBusy(false);
  }

  return (
    <section className="surface stack" aria-label="Check that it works">
      <div className="section-title"><h2>Check that it works</h2><span className="count">Step 3</span></div>
      <form className="row" onSubmit={(e) => void run(e)}>
        <Field label="Token to check">
          <input className="input" type="password" required maxLength={200} autoComplete="new-password" spellCheck={false} placeholder="wka_…" value={token} onChange={(e) => { setToken(e.target.value); }} />
        </Field>
        <div><button className="btn primary" type="submit" disabled={busy}>{busy ? "Checking…" : "Check connection"}</button></div>
      </form>
      {result ? (
        <div className="alert success" role="status">
          <strong>Working.</strong> This token reads {result.models} {result.models === 1 ? "model" : "models"} ({result.awake} awake) and {result.servers} {result.servers === 1 ? "server" : "servers"}.
        </div>
      ) : null}
      {error ? <div className="alert error" role="alert">{error}</div> : null}
      <p className="hint dim">This tests Wakeful and the token. To test the assistant too, ask it “Using wakeful, which models are asleep?” and watch <strong>Last used</strong> change in the list above.</p>
    </section>
  );
}

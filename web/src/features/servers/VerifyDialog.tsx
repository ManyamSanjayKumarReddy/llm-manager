import { useCallback, useEffect, useState } from "react";

import { api } from "../../api/client";
import type { Server, VerifyCheck, VerifyResult } from "../../api/types";
import { Icon } from "../../components/Icon";
import { ModalHeader } from "../../components/Modal";
import { Pill } from "../../components/ui";
import { ago } from "../../lib/format";

interface Props {
  server: Server;
  onClose: () => void;
  /** The result was saved on the server (it may now count as verified): refresh the list. */
  onChanged: () => void;
}

/** Looks at a server through its agent and says what would stop models from running on it. */
export function VerifyDialog({ server, onClose, onChanged }: Props) {
  const [result, setResult] = useState<VerifyResult>();
  const [error, setError] = useState<string>();
  const [running, setRunning] = useState(true);

  const run = useCallback(async () => {
    setRunning(true);
    setError(undefined);
    try {
      setResult(await api.verifyServer(server.name));
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The check could not be run.");
    }
    setRunning(false);
  }, [server.name, onChanged]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- runs the check once when it opens
    void run();
    // Only when the dialog opens: running again is the button's job.
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = running ? undefined : result;
  // What blocks models comes first, then what is worth a look.
  const attention = [...(shown?.checks.filter((c) => c.level === "fail") ?? []), ...(shown?.checks.filter((c) => c.level === "warn") ?? [])];
  const passed = shown?.checks.filter((c) => c.level === "pass") ?? [];

  return (
    <>
      <ModalHeader title={`Verify ${server.name}`} subtitle="What would stop models from running on this machine, and how to fix it." onClose={onClose} />
      <div className="modal-body verify">
        {running ? (
          <div className="verify-wait">
            <p role="status" className="hint dim">Checking {server.name}…</p>
            <div className="skeleton" aria-hidden="true" />
          </div>
        ) : null}
        {error && !running ? <div className="alert error" role="alert">{error}</div> : null}
        {shown ? <Summary result={shown} passed={passed.length} /> : null}
        {attention.length > 0 ? (
          <section className="verify-group">
            <h3>Needs your attention</h3>
            <ul className="verify-problems" aria-label="Needs your attention">
              {attention.map((check) => <Problem key={check.id} check={check} />)}
            </ul>
          </section>
        ) : null}
        {passed.length > 0 ? (
          <section className="verify-group">
            <h3>Passed</h3>
            <ul className="verify-passed" aria-label="Passed">
              {passed.map((check) => (
                <li key={check.id}>
                  <Icon name="check" size={15} />
                  <div><strong>{check.title}</strong><span>{check.detail}</span></div>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>
      <div className="modal-foot">
        <span className="foot-hint">{shown ? `Checked ${ago(shown.checked_at)}. Nothing on the server is changed.` : "Nothing on the server is changed."}</span>
        <button className="btn" type="button" onClick={onClose}>Done</button>
        <button className="btn primary" type="button" disabled={running} onClick={() => void run()}><Icon name="refresh" size={15} /> Run again</button>
      </div>
    </>
  );
}

function Summary({ result, passed }: { result: VerifyResult; passed: number }) {
  return (
    <div className={`verify-summary ${result.ok ? "ok" : "bad"}`} role={result.ok ? "status" : "alert"}>
      <span className="verify-badge" aria-hidden="true"><Icon name={result.ok ? "check" : "x"} size={20} /></span>
      <div>
        <strong>{result.ok ? "Ready for models." : "Not ready."}</strong>
        <span>
          {result.ok ? "Nothing blocks models on this server." : `${String(result.failures)} ${result.failures === 1 ? "thing blocks" : "things block"} models on this server.`}
        </span>
      </div>
      <dl>
        <div><dt>Passed</dt><dd>{passed}</dd></div>
        <div><dt>To look at</dt><dd>{result.warnings}</dd></div>
        <div><dt>To fix</dt><dd>{result.failures}</dd></div>
      </dl>
    </div>
  );
}

function Problem({ check }: { check: VerifyCheck }) {
  const fails = check.level === "fail";
  return (
    <li className={check.level}>
      <div className="verify-problem-head">
        <strong>{check.title}</strong>
        <Pill tone={fails ? "bad" : "warn"}>{fails ? "fix" : "check"}</Pill>
      </div>
      <p>{check.detail}</p>
      {check.fix ? <p className="verify-fix"><span>What to do</span>{check.fix}</p> : null}
    </li>
  );
}

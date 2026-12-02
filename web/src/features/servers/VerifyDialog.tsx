import { useCallback, useEffect, useState } from "react";

import { api } from "../../api/client";
import type { Server, VerifyCheck, VerifyResult } from "../../api/types";
import { Pill } from "../../components/ui";
import { ago } from "../../lib/format";

interface Props {
  server: Server;
  onClose: () => void;
  /** The result was saved on the server (it may now count as verified): refresh the list. */
  onChanged: () => void;
}

const TONE = { pass: "ok", warn: "warn", fail: "bad" } as const;
const WORD = { pass: "ok", warn: "check", fail: "fix" } as const;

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

  return (
    <div className="verify">
      <h2>Verify {server.name}</h2>
      <p className="dim">Asks the agent on this machine about its GPUs, driver, Docker, memory and disk, and tells you what to fix before models run on it.</p>
      {running ? <p role="status" className="hint dim">Checking {server.name}…</p> : null}
      {error ? <div className="alert error" role="alert">{error}</div> : null}
      {result && !running ? <Summary result={result} /> : null}
      {result && !running ? (
        <ul className="verify-list" aria-label="Checks">
          {result.checks.map((check) => <CheckRow key={check.id} check={check} />)}
        </ul>
      ) : null}
      <div className="actions">
        <button className="btn" type="button" onClick={onClose}>Close</button>
        <button className="btn primary" type="button" disabled={running} onClick={() => void run()}>Run again</button>
      </div>
    </div>
  );
}

function Summary({ result }: { result: VerifyResult }) {
  const warnings = result.warnings > 0 ? ` ${String(result.warnings)} to look at.` : "";
  return result.ok ? (
    <p className="alert success" role="status"><strong>Ready.</strong> Nothing blocks models on this server.{warnings} Checked {ago(result.checked_at)}.</p>
  ) : (
    <p className="alert error" role="alert"><strong>Not ready.</strong> {result.failures} {result.failures === 1 ? "thing blocks" : "things block"} models on this server.{warnings}</p>
  );
}

function CheckRow({ check }: { check: VerifyCheck }) {
  return (
    <li className={`verify-row ${check.level}`}>
      <Pill tone={TONE[check.level]}>{WORD[check.level]}</Pill>
      <div>
        <strong>{check.title}</strong>
        <p className="dim">{check.detail}</p>
        {check.fix ? <p className="verify-fix">{check.fix}</p> : null}
      </div>
    </li>
  );
}

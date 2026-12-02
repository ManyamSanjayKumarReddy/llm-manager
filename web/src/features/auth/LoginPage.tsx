import { useCallback, useEffect, useRef, useState, type SubmitEvent } from "react";

import { ApiError } from "../../api/client";
import { BRAND } from "../../brand";
import { Logo } from "../../components/Logo";
import { Alert, Field, type Notice } from "../../components/ui";
import { Icon } from "../../components/Icon";
import { Link } from "../../router/Link";
import { useAuth } from "./context";
import { RetryNotice, type Pause } from "./RetryNotice";

const ASSURANCES = [
  "Prompts and answers are never stored",
  "Accounts are created by an administrator",
  "Changes are recorded in an audit trail",
] as const;

export function LoginPage() {
  const { signIn } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>();
  const [pause, setPause] = useState<Pause>();
  const endPause = useCallback(() => { setPause(undefined); }, []);
  // The pause belongs to the name that was tried; someone else may still sign in from here.
  const paused = pause !== undefined && pause.username === username.trim().toLowerCase();
  const userInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    document.title = `Sign in · ${BRAND.name}`;
    userInput.current?.focus();
  }, []);

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    setBusy(true);
    setNotice(undefined);
    setPause(undefined);
    try {
      await signIn(username.trim(), password);
    } catch (err) {
      if (err instanceof ApiError && err.status === 429 && err.retryAfter !== undefined) {
        setPause({ until: Date.now() + err.retryAfter * 1000, username: username.trim().toLowerCase(), locked: err.message.startsWith("Too many failed") });
      } else {
        setNotice({ kind: "error", text: err instanceof Error ? err.message : "Sign-in failed." });
      }
      setPassword("");
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <header className="login-top">
        <Logo to="/" />
        <Link className="back-link" to="/"><Icon name="arrow-left" size={16} /> Back to home</Link>
      </header>

      <main className="login-main">
        <section className="login-intro">
          <p className="eyebrow">Self-hosted model serving</p>
          <h1>Sign in to your {BRAND.name} console</h1>
          <p className="dim lead">{BRAND.description}</p>
          <ul>
            {ASSURANCES.map((line) => <li key={line}><Icon name="check" size={16} />{line}</li>)}
          </ul>
        </section>

        <form className="login-card surface" onSubmit={(e) => void submit(e)}>
          <h2>Sign in</h2>
          <p className="dim">Use the account an administrator created for you.</p>
          <Alert notice={notice} />
          {paused ? <RetryNotice pause={pause} onOver={endPause} /> : null}
          <Field label="Username">
            <input
              ref={userInput}
              className="input"
              type="text"
              name="username"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              required
              maxLength={64}
              value={username}
              onChange={(e) => {
                setUsername(e.target.value);
              }}
            />
          </Field>
          <Field label="Password">
            <input
              className="input"
              type="password"
              name="password"
              autoComplete="current-password"
              required
              maxLength={256}
              value={password}
              onChange={(e) => {
                setPassword(e.target.value);
              }}
            />
          </Field>
          <button className="btn primary" type="submit" disabled={busy || paused}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </main>

      <footer className="footer">© {new Date().getFullYear()} {BRAND.name}</footer>
    </div>
  );
}

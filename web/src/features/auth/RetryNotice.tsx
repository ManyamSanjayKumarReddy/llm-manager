import { useEffect, useState } from "react";

/** When sign-in is paused: until what time, for which name, and why. */
export interface Pause {
  until: number;
  username: string;
  /** Too many wrong passwords for this name (else: too many attempts from this network address). */
  locked: boolean;
}

const MINUTE_MS = 60_000;

/** The clock time, rounded up to the minute so it is never too early. */
function clockTime(at: number): string {
  return new Date(Math.ceil(at / MINUTE_MS) * MINUTE_MS).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function countdown(ms: number): string {
  const seconds = Math.max(0, Math.ceil(ms / 1000));
  const minutes = Math.floor(seconds / 60);
  return minutes > 0 ? `${String(minutes)} min ${String(seconds % 60).padStart(2, "0")} s` : `${String(seconds)} s`;
}

/** Says when signing in works again and counts down to it; calls ``onOver`` when the time is up. */
export function RetryNotice({ pause, onOver }: { pause: Pause; onOver: () => void }) {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const timer = setInterval(() => {
      const current = Date.now();
      setNow(current);
      if (current >= pause.until) onOver();
    }, 1000);
    return () => { clearInterval(timer); };
  }, [pause.until, onOver]);

  return (
    <div className="retry-notice">
      {/* Only this sentence is announced; the countdown would be read out every second. */}
      <p role="alert">
        <strong>{pause.locked ? "Too many failed sign-in attempts." : "Too many attempts from your network."}</strong>{" "}
        You can sign in again at <strong>{clockTime(pause.until)}</strong>.
      </p>
      <p className="retry-count" aria-hidden="true">Time left: {countdown(pause.until - now)}</p>
      {pause.locked ? <p className="dim">Another administrator can end the wait sooner by resetting the password on the Users page.</p> : null}
    </div>
  );
}

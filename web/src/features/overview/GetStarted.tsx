import { useState } from "react";

import { Link } from "../../router/Link";
import type { SetupStep } from "./setup";

/**
 * The first steps for an admin, in a narrow column beside the live picture. Only the next step is
 * explained; the others are one line each. On narrow screens only the next step shows until asked.
 */
export function GetStarted({ steps }: { steps: SetupStep[] }) {
  const [open, setOpen] = useState(false);
  const done = steps.filter((s) => s.done).length;
  const left = steps.length - done;
  const next = steps.findIndex((s) => !s.done);
  return (
    <section className={`surface setup ${open ? "open" : ""}`} aria-label="Get started">
      <div className="section-title">
        <h2>Get started</h2>
        <span className="count">{left} {left === 1 ? "step" : "steps"} left</span>
      </div>
      <div className="bar" role="progressbar" aria-label="Setup progress" aria-valuemin={0} aria-valuemax={steps.length} aria-valuenow={done}>
        <i style={{ width: `${String((done / steps.length) * 100)}%` }} />
      </div>
      <ol>
        {steps.map((step, i) => (
          <li key={step.title} className={step.done ? "done" : i === next ? "next" : "todo"}>
            <span className="setup-mark" aria-hidden="true">{step.done ? "✓" : i + 1}</span>
            <div>
              <strong>{step.title}</strong>
              {step.done ? <span className="sr-only">Done</span> : null}
              {i === next ? <p>{step.text}</p> : null}
              {step.done ? null : <Link className={i === next ? "btn small primary" : "setup-link"} to={step.to}>{step.action}</Link>}
            </div>
          </li>
        ))}
      </ol>
      <button type="button" className="btn small setup-toggle" aria-expanded={open} onClick={() => { setOpen((o) => !o); }}>
        {open ? "Show less" : "Show all steps"}
      </button>
    </section>
  );
}

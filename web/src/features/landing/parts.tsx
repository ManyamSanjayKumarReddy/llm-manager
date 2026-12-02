import { useRef, type KeyboardEvent, type ReactNode } from "react";

import { useCopy } from "../../hooks/useCopy";

/** A section with its heading block: a short label, the heading, and one paragraph. */
export function Section({ id, label, title, intro, children, tone }: { id: string; label: string; title: string; intro?: string; children: ReactNode; tone?: "raised" }) {
  return (
    <section className={`lp-section ${tone ?? ""}`} id={id} aria-labelledby={`${id}-title`}>
      <div className="lp-wrap">
        <header className="lp-head">
          <p className="lp-label">{label}</p>
          <h2 id={`${id}-title`}>{title}</h2>
          {intro ? <p className="lp-intro">{intro}</p> : null}
        </header>
        {children}
      </div>
    </section>
  );
}

export function Check() {
  return (
    <svg className="lp-check" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m3 8.5 3.2 3.2L13 5" />
    </svg>
  );
}

/** Tabs that follow the usual keyboard rules: arrows, Home and End move between them. */
export function Tabs<T extends string>({ name, label, items, value, onChange }: { name: string; label: string; items: readonly { id: T; label: string }[]; value: T; onChange: (id: T) => void }) {
  const list = useRef<HTMLDivElement>(null);
  function move(event: KeyboardEvent) {
    const at = items.findIndex((i) => i.id === value);
    const to = event.key === "ArrowRight" ? at + 1 : event.key === "ArrowLeft" ? at - 1 : event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 : undefined;
    if (to === undefined) return;
    event.preventDefault();
    const next = items[(to + items.length) % items.length];
    if (!next) return;
    onChange(next.id);
    list.current?.querySelector<HTMLButtonElement>(`#${name}-tab-${next.id}`)?.focus();
  }
  return (
    <div className="lp-tabs" role="tablist" aria-label={label} ref={list} onKeyDown={move}>
      {items.map((item) => (
        <button key={item.id} id={`${name}-tab-${item.id}`} type="button" role="tab" aria-selected={item.id === value} aria-controls={`${name}-panel`} tabIndex={item.id === value ? 0 : -1} onClick={() => { onChange(item.id); }}>
          {item.label}
        </button>
      ))}
    </div>
  );
}

/** Code with a title bar and a copy button. */
export function CodeBlock({ title, code, name, children }: { title: string; code: string; name: string; children?: ReactNode }) {
  const [copied, copy] = useCopy();
  return (
    <div className="lp-code">
      <div className="lp-code-bar">
        {children ?? <span>{title}</span>}
        <button type="button" className="lp-copy" onClick={() => void copy(code)}>{copied ? "Copied" : "Copy"}</button>
      </div>
      <pre aria-label={name}><code>{code}</code></pre>
    </div>
  );
}

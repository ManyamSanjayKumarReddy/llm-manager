import { useEffect, useState } from "react";

import { Logo } from "../../components/Logo";
import { Link } from "../../router/Link";
import { NAV } from "./content";

/** The sticky top bar. On narrow screens the section links fold into a menu. */
export function Header({ signedIn, base = "" }: { signedIn: boolean; /** "/" on pages other than the front page, so the section links lead back to it */ base?: string }) {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return undefined;
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", close);
    return () => { window.removeEventListener("keydown", close); };
  }, [open]);

  return (
    <header className="lp-header">
      <div className="lp-wrap lp-header-row">
        <Logo to="/" />
        <nav aria-label="Page sections" id="lp-nav" className={`lp-nav ${open ? "open" : ""}`}>
          {NAV.map((item) => (
            <a key={item.href} href={`${base}${item.href}`} onClick={() => { setOpen(false); }}>{item.label}</a>
          ))}
        </nav>
        <div className="lp-header-actions">
          {signedIn ? (
            <Link className="lp-btn primary" to="/overview">Open dashboard</Link>
          ) : (
            <>
              <Link className="lp-btn ghost" to="/signin">Sign in</Link>
              <a className="lp-btn primary lp-hide-small" href={`${base}#pilot`}>Request a pilot</a>
            </>
          )}
          <button type="button" className="lp-menu" aria-expanded={open} aria-controls="lp-nav" onClick={() => { setOpen((v) => !v); }}>
            <span className="sr-only">Menu</span>
            <svg viewBox="0 0 20 20" width="20" height="20" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden="true">
              <path d={open ? "M5 5l10 10M15 5L5 15" : "M3 6h14M3 10h14M3 14h14"} />
            </svg>
          </button>
        </div>
      </div>
    </header>
  );
}

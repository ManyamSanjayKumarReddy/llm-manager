import { useEffect, useState } from "react";

import { BRAND } from "./brand";
import { Logo } from "./components/Logo";
import { Icon } from "./components/Icon";
import { AuthProvider } from "./features/auth/AuthProvider";
import { useAuth, useUser } from "./features/auth/context";
import { LoginPage } from "./features/auth/LoginPage";
import { Landing } from "./features/landing/Landing";
import { Limits } from "./features/landing/Limits";
import { NotFound } from "./features/NotFound";
import { ToastProvider } from "./features/toast/ToastProvider";
import { useRobots } from "./hooks/useRobots";
import { findPage, PAGES, safeNext, type DashboardPage } from "./pages";
import { Link } from "./router/Link";
import { navigate, useLocation } from "./router/router";

export function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <Root />
      </ToastProvider>
    </AuthProvider>
  );
}

/** Decides what the current address shows, for someone signed in or not. */
function Root() {
  const { state } = useAuth();
  const { path, search } = useLocation();
  const signedIn = state.status === "authenticated";
  const role = state.status === "authenticated" ? state.user.role : undefined;
  const page = findPage(path);
  useRobots(path === "/" || path === "/limits");

  let redirect: string | undefined;
  if (state.status === "anonymous" && page) redirect = `/signin?next=${encodeURIComponent(path)}`;
  else if (signedIn && path === "/signin") redirect = safeNext(search.get("next"));
  else if (signedIn && page?.admin && role !== "admin") redirect = "/overview";

  useEffect(() => {
    if (redirect) navigate(redirect, { replace: true });
  }, [redirect]);

  if (state.status === "loading" || redirect) return null;
  if (path === "/") return <Landing signedIn={signedIn} />;
  if (path === "/limits") return <Limits signedIn={signedIn} />;
  if (path === "/signin") return <LoginPage />;
  if (signedIn && page) return <Shell page={page} />;
  return <NotFound signedIn={signedIn} />;
}

/** The side navigation: pages without a group stand alone, the others sit under their group's heading. */
function navSections(tabs: DashboardPage[]): { group: string | undefined; pages: DashboardPage[] }[] {
  const sections: { group: string | undefined; pages: DashboardPage[] }[] = [];
  for (const tab of tabs) {
    const last = tab.group ? sections.find((s) => s.group === tab.group) : undefined;
    if (last) last.pages.push(tab);
    else sections.push({ group: tab.group, pages: [tab] });
  }
  return sections;
}

function Shell({ page }: { page: DashboardPage }) {
  const me = useUser();
  const { signOut } = useAuth();
  const [open, setOpen] = useState(false); // the navigation drawer, on narrow screens
  // Admin-only tabs are enforced by the API too; hiding them here is just tidiness.
  const tabs = PAGES.filter((p) => p.nav && (!p.admin || me.role === "admin"));
  const highlighted = page.parent ?? page.path;

  useEffect(() => {
    document.title = `${page.title} · ${BRAND.name}`;
  }, [page.title]);

  useEffect(() => {
    if (!open) return undefined;
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("keydown", escape); };
  }, [open]);

  // The pinned page title sits directly under the top bar.
  useEffect(() => {
    const bar = document.querySelector<HTMLElement>(".shell-bar");
    if (!bar) return undefined;
    const apply = () => { document.documentElement.style.setProperty("--header-h", `${bar.offsetHeight}px`); };
    apply();
    const observer = new ResizeObserver(apply);
    observer.observe(bar);
    return () => { observer.disconnect(); };
  }, []);

  return (
    <div className="shell">
      <aside className={`sidebar ${open ? "open" : ""}`} id="sidebar">
        <div className="side-brand"><Logo to="/" /></div>
        <nav className="side-nav" aria-label="Sections">
          {navSections(tabs).map(({ group, pages }) => (
            <div className="side-group" key={group ?? pages[0]?.path} role={group ? "group" : undefined} aria-label={group}>
              {group ? <p className="side-heading" aria-hidden="true">{group}</p> : null}
              {pages.map((p) => (
                <Link key={p.path} to={p.path} className="nav-item" aria-current={p.path === highlighted ? "page" : undefined} onClick={() => { setOpen(false); }}>
                  <Icon name={p.icon} size={17} />
                  {p.title}
                </Link>
              ))}
            </div>
          ))}
        </nav>
        <div className="who">
          <span className="avatar" aria-hidden="true">{me.username.slice(0, 1)}</span>
          <span className="who-text">
            {me.username}
            <small>{me.role}</small>
          </span>
          <button className="btn small" type="button" onClick={() => void signOut()}>Sign out</button>
        </div>
      </aside>
      {open ? <button type="button" className="side-shade" aria-label="Close navigation" onClick={() => { setOpen(false); }} /> : null}

      <div className="shell-main">
        <header className="shell-bar">
          <button type="button" className="side-toggle" aria-label="Navigation" aria-expanded={open} aria-controls="sidebar" onClick={() => { setOpen((o) => !o); }}>
            <Icon name={open ? "x" : "menu"} />
          </button>
          <p className="crumbs">
            {page.group ? <><span>{page.group}</span><Icon name="chevron-right" size={14} /></> : null}
            <strong>{page.title}</strong>
          </p>
        </header>
        {/* key: switching screens starts the new one fresh and stops the old one's polling */}
        <main key={page.path}>{page.view}</main>
        <footer className="footer">© {new Date().getFullYear()} {BRAND.name}</footer>
      </div>
    </div>
  );
}

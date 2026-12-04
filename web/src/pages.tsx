import type { ReactNode } from "react";

import type { IconName } from "./components/Icon";

import { Account } from "./features/account/Account";
import { Connect } from "./features/connect/Connect";
import { Audit } from "./features/audit/Audit";
import { Fit } from "./features/fit/Fit";
import { History } from "./features/history/History";
import { Live } from "./features/live/Live";
import { Mcp } from "./features/mcp/Mcp";
import { ApiKeys } from "./features/keys/ApiKeys";
import { Models } from "./features/models/Models";
import { Overview } from "./features/overview/Overview";
import { Usage } from "./features/usage/Usage";
import { Scheduling } from "./features/scheduling/Scheduling";
import { Servers } from "./features/servers/Servers";
import { Users } from "./features/users/Users";

/** One screen of the dashboard (everything after signing in). */
export interface DashboardPage {
  path: string;
  title: string;
  /** Shown beside the title in the side navigation. */
  icon: IconName;
  /** Only administrators may open it; the API enforces this too. */
  admin?: boolean;
  /** Shown in the navigation. */
  nav?: boolean;
  /** Pages with the same group sit under one heading in the side navigation. */
  group?: string;
  /** For screens without a tab of their own: the tab to highlight. */
  parent?: string;
  view: ReactNode;
}

export const PAGES: readonly DashboardPage[] = [
  { path: "/overview", title: "Overview", icon: "grid", nav: true, view: <Overview /> },
  { path: "/live", title: "Live status", icon: "activity", nav: true, group: "Fleet", view: <Live /> },
  { path: "/servers", title: "Servers", icon: "server", admin: true, nav: true, group: "Fleet", view: <Servers /> },
  { path: "/models", title: "Models", icon: "cube", admin: true, nav: true, group: "Fleet", view: <Models /> },
  { path: "/fit", title: "Will it fit?", icon: "gauge", admin: true, nav: true, group: "Fleet", view: <Fit /> },
  { path: "/usage", title: "Usage", icon: "chart", admin: true, nav: true, group: "Activity", view: <Usage /> },
  { path: "/history", title: "History", icon: "clock", nav: true, group: "Activity", view: <History /> },
  { path: "/api-keys", title: "API keys", icon: "key", admin: true, nav: true, group: "Developers", view: <ApiKeys /> },
  { path: "/connect", title: "Connect", icon: "plug", nav: true, group: "Developers", view: <Connect /> },
  { path: "/mcp", title: "MCP", icon: "spark", admin: true, nav: true, group: "Developers", view: <Mcp /> },
  { path: "/users", title: "Users", icon: "users", admin: true, nav: true, group: "Admin", view: <Users /> },
  { path: "/scheduling", title: "Scheduling", icon: "sliders", admin: true, nav: true, group: "Admin", view: <Scheduling /> },
  { path: "/audit", title: "Audit", icon: "list", admin: true, nav: true, group: "Admin", view: <Audit /> },
  { path: "/account", title: "Account", icon: "user", nav: true, view: <Account /> },
];

export function findPage(path: string): DashboardPage | undefined {
  return PAGES.find((page) => page.path === path);
}

/** Where to go after signing in: the page that was asked for, if it is one of ours. */
export function safeNext(next: string | null): string {
  return next !== null && findPage(next) ? next : "/overview";
}

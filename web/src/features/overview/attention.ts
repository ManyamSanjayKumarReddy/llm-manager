import type { Server, StatusData } from "../../api/types";

/** Something that needs a person: a model that is down, requests waiting, an agent that is away. */
export interface Attention {
  key: string;
  tone: "bad" | "warn";
  title: string;
  text: string;
  to?: string;
  action?: string;
}

export function attentionOf(data: StatusData, servers: Server[], isAdmin: boolean): Attention[] {
  const open = isAdmin ? { to: "/servers", action: "Open servers" } : { to: "/live", action: "Open live status" };
  const items: Attention[] = [];
  for (const server of servers) {
    if (server.tunnel && !server.tunnel_connected) {
      items.push({ key: `agent-${server.name}`, tone: "bad", title: `The agent on ${server.name} is not connected`, text: "Its models cannot be reached until it is back. Check that the agent is running on that server.", ...open });
    }
  }
  for (const [name, model] of Object.entries(data.models)) {
    if (model.state === "down") {
      const tries = model.auto_restarts ?? 0;
      const extra = tries > 0 ? ` Restarted automatically ${tries} ${tries === 1 ? "time" : "times"}.` : "";
      items.push({ key: `down-${name}`, tone: "bad", title: `${name} is down`, text: `${model.detail ?? "It does not answer."}${extra}`, ...open });
    }
    if ((model.held ?? 0) > 0) {
      items.push({ key: `held-${name}`, tone: "warn", title: `${model.held} ${model.held === 1 ? "request is" : "requests are"} waiting for ${name}`, text: "They were stopped for a more important model and run again once it is done." });
    }
  }
  return items;
}

import type { ModelStatus, StatusData } from "../../api/types";

export const NO_SERVER = "this-server";

/** The models of one server and the GPUs they may use, in the order the servers were first seen. */
export interface Group {
  name: string;
  models: [string, ModelStatus][];
  gpus: { gpu: number; model: string | null; state: string | null }[];
}

export function groupByServer(data: StatusData): Group[] {
  const groups = new Map<string, Group>();
  const of = (name: string) => {
    let group = groups.get(name);
    if (!group) {
      group = { name, models: [], gpus: [] };
      groups.set(name, group);
    }
    return group;
  };
  for (const entry of Object.entries(data.models)) of(entry[1].server ?? NO_SERVER).models.push(entry);
  for (const server of data.servers ?? []) of(server.name).gpus = server.gpus;
  return [...groups.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** GPUs are counted per server when the router says so, else from the flat list. */
export function gpuCount(data: StatusData): { used: number; total: number } {
  const cells = data.servers ? data.servers.flatMap((s) => s.gpus.map((g) => g.model !== null)) : Object.values(data.gpus).map(Boolean);
  return { used: cells.filter(Boolean).length, total: cells.length };
}

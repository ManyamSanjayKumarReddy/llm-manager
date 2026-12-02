/** The text a person copies to connect an assistant, and the list of tools (see mcp-server/). */

const PLACEHOLDER = "wka_YOUR_TOKEN";

/** Wakeful serves MCP itself, so an assistant needs only this address and a token. */
export function mcpAddress(origin: string): string {
  return `${origin}/api/mcp`;
}

export function clientCommand(origin: string, token: string): string {
  return `claude mcp add --transport http wakeful ${mcpAddress(origin)} \\
  --header "Authorization: Bearer ${token || PLACEHOLDER}"`;
}

export function clientJson(origin: string, token: string): string {
  return JSON.stringify(
    { mcpServers: { wakeful: { type: "http", url: mcpAddress(origin), headers: { Authorization: `Bearer ${token || PLACEHOLDER}` } } } },
    null,
    2,
  );
}

export const TOOLS = [
  { name: "get_status", text: "Model states, who holds each GPU, recent events" },
  { name: "list_models", text: "Registered models and their settings" },
  { name: "list_servers", text: "Servers, agent connection, last verification" },
  { name: "check_server", text: "What would stop models running, and the fix" },
  { name: "get_server_load", text: "GPU memory, RAM, disk and load" },
  { name: "get_usage", text: "Requests and tokens by day, key and model" },
  { name: "get_model_stats", text: "Errors, latency and queue wait" },
  { name: "list_events", text: "Wakes, sleeps, swaps and failures" },
  { name: "list_requirements", text: "What a GPU server needs" },
] as const;

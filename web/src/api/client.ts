// All calls to the backend. The session lives in an HttpOnly cookie (scripts cannot read it);
// the CSRF token returned at sign-in is sent back on every change.

import type {
  AccessToken,
  ApiKey,
  ApiKeyChanges,
  ContainerChanges,
  ContainerSettings,
  AuditEntry,
  CommandPreview,
  Container,
  ContainerLogs,
  CreatedAccessToken,
  CreatedApiKey,
  FitRequest,
  FitResult,
  HostStats,
  ManagedModel,
  ModelChanges,
  ModelCheck,
  OverviewData,
  NewApiKey,
  NewContainer,
  NewModel,
  NewUser,
  Page,
  Preflight,
  Requirement,
  RouterEvent,
  SchedulerSettings,
  SchedulerValues,
  Server,
  TunnelEnrolled,
  SessionInfo,
  StatusData,
  Usage,
  KeyUsage,
  User,
  VerifyResult,
} from "./types";

export class ApiError extends Error {
  readonly status: number;
  /** Seconds the server asked us to wait before trying again, if it said. */
  readonly retryAfter: number | undefined;

  constructor(status: number, message: string, retryAfter?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

let csrfToken = "";
let onUnauthorized: () => void = () => undefined;

export function setCsrfToken(token: string): void {
  csrfToken = token;
}

/** Called when a request that needed a session gets 401 (the session ended). */
export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler;
}

function describe(data: unknown, status: number): string {
  if (typeof data === "object" && data !== null && "detail" in data) {
    const { detail } = data;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const messages = (detail as unknown[]).flatMap((d) =>
        typeof d === "object" && d !== null && "msg" in d ? [String(d.msg)] : [],
      );
      if (messages.length > 0) return messages.join("; ");
    }
  }
  if (status === 429) return "Too many attempts. Wait a moment and try again.";
  return `Request failed (${status}).`;
}

async function send(method: Method, path: string, body?: unknown): Promise<void> {
  await request<unknown>(method, path, body);
}

async function request<T>(method: Method, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = csrfToken;

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      credentials: "same-origin",
      cache: "no-store",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server.");
  }
  if (response.status === 204) return undefined as T;

  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    // not JSON; the status code still says what happened
  }
  if (!response.ok) {
    if (response.status === 401 && path !== "/api/auth/login") onUnauthorized();
    const wait = Number(response.headers.get("retry-after"));
    throw new ApiError(response.status, describe(data, response.status), wait > 0 ? wait : undefined);
  }
  return data as T;
}

const id = encodeURIComponent;

/** What an access token can see right now. */
export interface TokenCheck {
  models: number;
  awake: number;
  servers: number;
}

/** Try an access token the way the MCP server uses it: no cookies, only the token. */
export async function checkAccessToken(token: string): Promise<TokenCheck> {
  async function read<T>(path: string): Promise<T> {
    let response: Response;
    try {
      response = await fetch(`/api/read/${path}`, { headers: { Authorization: `Bearer ${token}` }, credentials: "omit", cache: "no-store" });
    } catch {
      throw new ApiError(0, "Cannot reach the server.");
    }
    if (response.status === 401) throw new ApiError(401, "Wakeful refused this token: it is wrong or revoked.");
    if (!response.ok) throw new ApiError(response.status, `Wakeful answered ${String(response.status)}.`);
    return (await response.json()) as T;
  }
  const status = await read<StatusData>("status");
  const servers = await read<Server[]>("servers"); // the status only lists servers that have models
  const models = Object.values(status.models);
  return { models: models.length, awake: models.filter((m) => m.state === "awake").length, servers: servers.length };
}

/** Paging plus optional filters for a list call. Empty filters are left out of the URL. */
export interface ListQuery {
  page: number;
  pageSize: number;
  [filter: string]: string | number | undefined;
}

function query(params: ListQuery): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === "") continue;
    search.set(key === "pageSize" ? "page_size" : key, String(value));
  }
  return `?${search.toString()}`;
}

export const api = {
  login: (username: string, password: string) =>
    request<SessionInfo>("POST", "/api/auth/login", { username, password }),
  logout: () => send("POST", "/api/auth/logout"),
  me: () => request<SessionInfo>("GET", "/api/auth/me"),
  changePassword: (current_password: string, new_password: string) =>
    send("POST", "/api/auth/password", { current_password, new_password }),

  status: () => request<StatusData>("GET", "/api/status"),
  overview: (hours: number) => request<OverviewData>("GET", `/api/overview?hours=${hours}`),
  events: (q: ListQuery & { model?: string; kind?: string }) => request<Page<RouterEvent>>("GET", `/api/events${query(q)}`),
  audit: (q: ListQuery & { q?: string }) => request<Page<AuditEntry>>("GET", `/api/audit${query(q)}`),

  users: (q: ListQuery & { q?: string; role?: string }) => request<Page<User>>("GET", `/api/users${query(q)}`),
  createUser: (user: NewUser) => request<User>("POST", "/api/users", user),
  updateUser: (userId: string, changes: { is_active?: boolean; role?: string }) =>
    request<User>("PATCH", `/api/users/${id(userId)}`, changes),
  resetPassword: (userId: string, new_password: string) =>
    send("POST", `/api/users/${id(userId)}/password`, { new_password }),

  usage: (days: number, hours?: number) =>
    request<Usage>("GET", `/api/usage?days=${days}${hours ? `&hours=${hours}` : ""}`),
  keyUsage: (keyId: string, days: number, hours?: number) =>
    request<KeyUsage>("GET", `/api/usage/keys/${id(keyId)}?days=${days}${hours ? `&hours=${hours}` : ""}`),

  schedulerSettings: () => request<SchedulerSettings>("GET", "/api/settings/scheduler"),
  saveSchedulerSettings: (values: SchedulerValues) =>
    request<SchedulerSettings>("PUT", "/api/settings/scheduler", values),

  servers: () => request<Server[]>("GET", "/api/servers"),
  addServer: (server: { name: string; gpu_count: number; gpu_type: string | null }) => request<Server>("POST", "/api/servers", server),
  /** An empty ``agent_url`` removes the agent (and forgets its token). */
  updateServer: (name: string, changes: { gpu_count?: number; gpu_type?: string; agent_url?: string; agent_token?: string }) =>
    request<Server>("PATCH", `/api/servers/${id(name)}`, changes),
  removeServer: (name: string) => send("DELETE", `/api/servers/${id(name)}`),
  enrollTunnel: (name: string) => request<TunnelEnrolled>("POST", `/api/servers/${id(name)}/tunnel`),
  revokeTunnel: (name: string) => request<Server>("DELETE", `/api/servers/${id(name)}/tunnel`),

  verifyServer: (server: string) => request<VerifyResult>("POST", `/api/servers/${id(server)}/verify`),
  requirements: () => request<Requirement[]>("GET", "/api/requirements"),
  checkFit: (server: string, wanted: FitRequest) => request<FitResult>("POST", `/api/servers/${id(server)}/fit`, wanted),
  hostStats: (server: string) => request<HostStats>("GET", `/api/servers/${id(server)}/host`),
  containers: (server: string, q: ListQuery) => request<Page<Container>>("GET", `/api/servers/${id(server)}/containers${query(q)}`),
  preflight: (server: string, check: { port: number; gpus: number[]; name?: string; memoryShare: number }) =>
    request<Preflight>(
      "GET",
      `/api/servers/${id(server)}/preflight?port=${check.port}&gpus=${check.gpus.join(",")}&memory_share=${check.memoryShare}${check.name ? `&name=${id(check.name)}` : ""}`,
    ),
  previewContainer: (server: string, container: NewContainer) =>
    request<CommandPreview>("POST", `/api/servers/${id(server)}/containers/preview`, container),
  createContainer: (server: string, container: NewContainer) =>
    request<Container>("POST", `/api/servers/${id(server)}/containers`, container),
  startContainer: (server: string, name: string) => request<Container>("POST", `/api/servers/${id(server)}/containers/${id(name)}/start`),
  stopContainer: (server: string, name: string) => request<Container>("POST", `/api/servers/${id(server)}/containers/${id(name)}/stop`),
  restartContainer: (server: string, name: string) => request<Container>("POST", `/api/servers/${id(server)}/containers/${id(name)}/restart`),
  containerSettings: (server: string, name: string) => request<ContainerSettings>("GET", `/api/servers/${id(server)}/containers/${id(name)}/settings`),
  previewRecreate: (server: string, name: string, changes: ContainerChanges) =>
    request<CommandPreview>("POST", `/api/servers/${id(server)}/containers/${id(name)}/recreate/preview`, changes),
  recreateContainer: (server: string, name: string, changes: ContainerChanges) =>
    request<Container>("POST", `/api/servers/${id(server)}/containers/${id(name)}/recreate`, changes),
  /** ``removeModel`` must be true when a model is registered for the container. */
  removeContainer: (server: string, name: string, removeModel: boolean) =>
    send("DELETE", `/api/servers/${id(server)}/containers/${id(name)}?remove_model=${removeModel}`),
  containerLogs: (server: string, name: string, tail: number) =>
    request<ContainerLogs>("GET", `/api/servers/${id(server)}/containers/${id(name)}/logs?tail=${tail}`),

  models: (q: ListQuery & { q?: string }) => request<Page<ManagedModel>>("GET", `/api/models${query(q)}`),
  registerModel: (model: NewModel) => request<ManagedModel>("POST", "/api/models", model),
  updateModel: (name: string, changes: ModelChanges) =>
    request<ManagedModel>("PATCH", `/api/models/${id(name)}`, changes),
  sleepModel: (name: string) => send("POST", `/api/models/${id(name)}/sleep`),
  removeModel: (name: string) => send("DELETE", `/api/models/${id(name)}`),
  checkModel: (check: { url: string; server?: string; served_name: string | null; backend_api_key: string | null }) =>
    request<ModelCheck>("POST", "/api/models/check", check),

  keys: (q: ListQuery & { q?: string; status?: string }) => request<Page<ApiKey>>("GET", `/api/keys${query(q)}`),
  createKey: (key: NewApiKey) => request<CreatedApiKey>("POST", "/api/keys", key),
  updateKey: (keyId: string, changes: ApiKeyChanges) => request<ApiKey>("PATCH", `/api/keys/${id(keyId)}`, changes),
  revealKey: (keyId: string) => request<{ token: string }>("POST", `/api/keys/${id(keyId)}/reveal`),
  revokeKey: (keyId: string) => send("DELETE", `/api/keys/${id(keyId)}`),

  accessTokens: () => request<AccessToken[]>("GET", "/api/access-tokens"),
  createAccessToken: (label: string) => request<CreatedAccessToken>("POST", "/api/access-tokens", { label }),
  revokeAccessToken: (tokenId: string) => send("DELETE", `/api/access-tokens/${id(tokenId)}`),
};

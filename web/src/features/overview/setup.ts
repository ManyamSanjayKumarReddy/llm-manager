import type { Server } from "../../api/types";

/** One thing an administrator does to get from an empty install to a first request. */
export interface SetupStep {
  title: string;
  text: string;
  done: boolean;
  to: string;
  action: string;
}

export function setupSteps({ servers, models, keys, requests }: { servers: Server[]; models: number; keys: number; requests: number }): SetupStep[] {
  return [
    { title: "Add a server", text: "Register the machine with GPUs that will run your models.", done: servers.length > 0, to: "/servers", action: "Add a server" },
    { title: "Connect its agent", text: "One command on the server lets Wakeful control its containers, with no open port.", done: servers.some((s) => s.tunnel_connected), to: "/servers", action: "Connect agent" },
    { title: "Verify the server", text: "Checks the GPUs, driver and Docker, and says what to fix before models run.", done: servers.some((s) => s.verified_at !== null), to: "/servers", action: "Verify" },
    { title: "Add a model", text: "Create a vLLM container and register it, or register one you already run.", done: models > 0, to: "/models", action: "Add a model" },
    { title: "Create an API key", text: "Programs call your models with a key.", done: keys > 0, to: "/api-keys", action: "Create a key" },
    { title: "Send a first request", text: "Use the address and example on the Connect page.", done: requests > 0, to: "/connect", action: "Open Connect" },
  ];
}

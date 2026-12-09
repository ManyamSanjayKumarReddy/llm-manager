import type { ContainerChanges, ContainerSettings } from "../../api/types";

/** What the form holds, as text, so a half-typed number is not an error. */
export interface Form {
  image: string;
  maxModelLen: string;
  maxNumSeqs: string;
  memoryShare: string;
  allowLongContext: boolean;
  toolCalling: boolean;
  toolParser: string;
  autoRestart: boolean;
  extraArgs: string;
  memoryGb: string;
  cpus: string;
  apiKey: string;
  removeApiKey: boolean;
  hfToken: string;
  removeHfToken: boolean;
}

export const fromSettings = (s: ContainerSettings): Form => ({
  image: s.image, maxModelLen: String(s.max_model_len), maxNumSeqs: String(s.max_num_seqs), memoryShare: String(s.memory_share),
  allowLongContext: s.allow_long_context, toolCalling: s.tool_calling, toolParser: s.tool_parser, autoRestart: s.auto_restart,
  extraArgs: s.extra_args, memoryGb: s.memory_gb === null ? "" : String(s.memory_gb), cpus: s.cpus === null ? "" : String(s.cpus),
  apiKey: "", removeApiKey: false, hfToken: "", removeHfToken: false,
});

/** Only what differs from the container as it is now. Nothing is sent for what was not touched, so its key and token stay as they are. */
export function changesFor(s: ContainerSettings, f: Form): ContainerChanges {
  const c: ContainerChanges = {};
  if (f.image.trim() !== s.image) c.image = f.image.trim();
  if (f.maxModelLen !== String(s.max_model_len) && f.maxModelLen !== "") c.max_model_len = Number(f.maxModelLen);
  if (f.maxNumSeqs !== String(s.max_num_seqs) && f.maxNumSeqs !== "") c.max_num_seqs = Number(f.maxNumSeqs);
  if (f.memoryShare !== String(s.memory_share) && f.memoryShare !== "") c.memory_share = Number(f.memoryShare);
  if (f.allowLongContext !== s.allow_long_context) c.allow_long_context = f.allowLongContext;
  if (f.toolCalling !== s.tool_calling) c.tool_calling = f.toolCalling;
  if (f.toolParser.trim() !== s.tool_parser && f.toolParser.trim() !== "") c.tool_parser = f.toolParser.trim();
  if (f.autoRestart !== s.auto_restart) c.auto_restart = f.autoRestart;
  if (f.extraArgs.trim() !== s.extra_args) c.extra_args = f.extraArgs.trim();
  if (f.memoryGb !== (s.memory_gb === null ? "" : String(s.memory_gb))) c.memory_gb = f.memoryGb === "" ? null : Number(f.memoryGb);
  if (f.cpus !== (s.cpus === null ? "" : String(s.cpus))) c.cpus = f.cpus === "" ? null : Number(f.cpus);
  if (f.apiKey !== "") c.api_key = f.apiKey;
  else if (f.removeApiKey && s.has_api_key) c.api_key = null;
  if (f.hfToken !== "") c.hf_token = f.hfToken;
  else if (f.removeHfToken && s.has_hf_token) c.hf_token = null;
  return c;
}

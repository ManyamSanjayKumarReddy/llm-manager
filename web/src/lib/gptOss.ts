/**
 * What gpt-oss-20b needs that other models do not. Found on a 22 GB NVIDIA L4 with the patched
 * vLLM 0.10.2 image (December 2026); startup, tool calling and sleep/wake passed with these.
 *
 * - Its Hugging Face repository holds the weights twice. vLLM also downloads
 *   ``original/model.safetensors`` (13.8 GB), which it never uses: its own skip rule,
 *   ``original/**\/*``, misses a file directly in that folder.
 * - vLLM 0.10.x prepares 83 CUDA graphs for gpt-oss, up to 1024 tokens, whenever only one graph
 *   size is set (the default). Their memory is outside the GPU memory share, so on a card of
 *   24 GB or less the model runs out of memory while loading. Listing several sizes avoids it.
 * - Tool calling needs the ``openai`` parser, which vLLM has had since 0.10.2.
 *
 * gpt-oss-120b also downloads a second copy (seven files in ``original/``). Their names do not fit
 * in the extra arguments, which allow no ``*``, so nothing is skipped for it.
 */

import { imageRef } from "./vllmCommand";

/** Cards up to this size get the advice below. */
export const SMALL_GPU_MB = 24 * 1024;
const SMALL_GPU = { maxModelLen: 16384, memoryShare: 0.85 };
export const SKIP_SECOND_COPY = "--ignore-patterns original/model.safetensors";
const GRAPH_FLAG = /--cuda-graph-sizes(?:[ =]+\d+)+/g;

export const isGptOss20b = (model: string): boolean => /(^|\/)gpt-oss-20b$/i.test(model);

/** The graph sizes flag as written here belongs to vLLM 0.10.x. */
export const takesGraphSizes = (imageTag: string): boolean => /0\.10\.\d/.test(imageRef(imageTag));

/** The extra arguments the container really gets: gpt-oss-20b skips its unused second copy. */
export function withSecondCopySkipped(model: string, extraArgs: string): string {
  if (!isGptOss20b(model) || extraArgs.includes("--ignore-patterns")) return extraArgs;
  return `${extraArgs.trim()} ${SKIP_SECOND_COPY}`.trim();
}

/** The graph sizes vLLM would use for this many requests at once, without its gpt-oss rule. */
export function graphSizes(requests: number): number[] {
  const largest = Math.min(64, Math.max(8, requests * 2 || 8));
  const sizes = [1, 2, 4];
  for (let size = 8; size <= largest; size += 8) sizes.push(size);
  return sizes;
}

interface Capacity {
  maxModelLen: string;
  maxNumSeqs: string;
  memoryShare: string;
  extraArgs: string;
}

export const setForSmallGpu = (f: Capacity): boolean => f.extraArgs.includes("--cuda-graph-sizes") && Number(f.memoryShare) <= SMALL_GPU.memoryShare;

/** The settings for a small card. Anything already set lower is kept. */
export function forSmallGpu(f: Capacity): Omit<Capacity, "maxNumSeqs"> {
  const others = f.extraArgs.replace(GRAPH_FLAG, "").trim().replace(/\s+/g, " ");
  return {
    maxModelLen: String(Math.min(Number(f.maxModelLen) || SMALL_GPU.maxModelLen, SMALL_GPU.maxModelLen)),
    memoryShare: String(Math.min(Number(f.memoryShare) || SMALL_GPU.memoryShare, SMALL_GPU.memoryShare)),
    extraArgs: `${others} --cuda-graph-sizes ${graphSizes(Number(f.maxNumSeqs)).join(" ")}`.trim(),
  };
}

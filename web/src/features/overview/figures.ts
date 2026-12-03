import type { OverviewData, OverviewPoint } from "../../api/types";
import { dayLabel, millis, seconds } from "../../lib/format";

export const percent = (part: number, whole: number): string => (whole > 0 ? `${Math.round((part / whole) * 100)}%` : "–");

export const speed = (value: number | null): string => (value == null ? "–" : `${Math.round(value)} tokens/s`);

/** The start of a point, as short as it can be said: the local hour, or the UTC day. */
export function pointLabel(point: OverviewPoint, bucket: OverviewData["bucket"]): string {
  if (bucket === "day") return dayLabel(point.t.slice(0, 10));
  return new Date(point.t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export const requestsTold = (p: OverviewPoint, label: string): string =>
  `${label}: ${p.requests} request${p.requests === 1 ? "" : "s"}, ${p.errors} failed`;

export const firstTokenTold = (p: OverviewPoint, label: string): string =>
  `${label}: ${p.p50_ttft_ms == null ? "no streamed requests" : `first token after ${millis(p.p50_ttft_ms)}`}`;

export const gpuTold = (p: OverviewPoint, label: string): string =>
  `${label}: ${seconds(p.gpu_s)} GPU time, ${seconds(p.busy_gpu_s)} serving requests`;

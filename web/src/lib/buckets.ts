import type { UsageDay, UsageHour, UsageTotals } from "../api/types";
import { dayLabel, hourLabel, hourLong } from "./format";

/** One bar of the usage chart: a UTC day or an hour, with the words to put under it and in the readout. */
export interface Bucket extends UsageTotals {
  id: string;
  short: string;
  long: string;
}

export const dayBuckets = (daily: UsageDay[]): Bucket[] =>
  daily.map((d) => ({ ...d, id: d.day, short: dayLabel(d.day), long: dayLabel(d.day) }));

export const hourBuckets = (hourly: UsageHour[]): Bucket[] =>
  hourly.map((h) => ({ ...h, id: h.hour, short: hourLabel(h.hour), long: hourLong(h.hour) }));

/** The hourly series when the page asked for hours, otherwise the daily one. */
export const bucketsOf = (data: { hourly?: UsageHour[]; daily: UsageDay[] }): Bucket[] =>
  data.hourly && data.hourly.length > 0 ? hourBuckets(data.hourly) : dayBuckets(data.daily);

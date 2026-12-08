import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BarChart } from "../src/features/overview/BarChart";
import { tickAt } from "../src/lib/chart";

describe("chart time labels", () => {
  it("sit under the middle of their own bar", () => {
    expect(tickAt(0, 4)).toBe("12.5%");
    expect(tickAt(3, 4)).toBe("87.5%");
  });

  it("are placed by bar, not spread out evenly", () => {
    const bars = Array.from({ length: 10 }, (_, i) => ({ key: `h${i}`, label: `${i}:00`, told: `${i}`, parts: [i + 1] }));
    const { container } = render(<BarChart title="Requests" note="" bars={bars} series={[{ name: "ok", tone: "ok" }]} format={String} />);
    const labels = [...container.querySelectorAll<HTMLSpanElement>(".x span")];
    // every third bar from the newest: 9, 6, 3 and 0
    expect(labels.map((l) => [l.textContent, l.style.left])).toEqual([["0:00", "5%"], ["3:00", "35%"], ["6:00", "65%"], ["9:00", "95%"]]);
  });
});

import { Pill } from "../../components/ui";
import type { Group } from "./groups";

/** Who holds each GPU of one server right now. */
export function GpuStrip({ group }: { group: Group }) {
  return (
    <div className="gpu-strip" aria-label={`GPUs on ${group.name}`}>
      {group.gpus.map((g) => (
        <span key={g.gpu} className={`gpu-cell ${g.model ? (g.state === "awake" ? "used" : "warm") : ""}`}>
          <b>GPU {g.gpu}</b>
          {g.model ? <><span>{g.model}</span><Pill>{g.state ?? "awake"}</Pill></> : <span>free</span>}
        </span>
      ))}
    </div>
  );
}

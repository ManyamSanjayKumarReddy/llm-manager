import { useEffect, useState } from "react";

import { api } from "../../api/client";
import type { HostStats, Server } from "../../api/types";
import { SMALL_GPU_MB, forSmallGpu, isGptOss20b, setForSmallGpu, takesGraphSizes } from "../../lib/gptOss";
import type { Form } from "./form";

interface Props {
  form: Form;
  server: Server | undefined;
  onApply: (patch: Partial<Form>) => void;
}

/** gpt-oss-20b on a small card: says what it needs, and sets it in one click. */
export function GptOssAdvice({ form, server, onApply }: Props) {
  const relevant = isGptOss20b(form.model) && takesGraphSizes(form.imageTag);
  const asking = relevant && server !== undefined && (server.tunnel_connected || server.has_agent) ? server.name : undefined;
  const [host, setHost] = useState<{ server: string; stats: HostStats }>();
  useEffect(() => {
    if (asking === undefined) return undefined;
    let live = true;
    api.hostStats(asking)
      .then((stats) => { if (live) setHost({ server: asking, stats }); })
      .catch(() => undefined); // without the card's size the advice is still shown, in general words
    return () => { live = false; };
  }, [asking]);

  const cards = host && host.server === server?.name ? host.stats.gpus.filter((g) => form.gpus.includes(g.index)) : [];
  const smallest = cards.length > 0 ? Math.min(...cards.map((g) => g.memory_total_mb)) : undefined;
  if (!relevant || (smallest !== undefined && smallest > SMALL_GPU_MB)) return null;
  if (setForSmallGpu(form)) return <p className="hint dim">Set up for gpt-oss on a small GPU: a few small CUDA graphs, and room left on the card for them.</p>;
  return (
    <div className={`callout offer ${smallest === undefined ? "" : "warn"}`}>
      <span>
        <strong>{smallest === undefined ? "gpt-oss on a GPU of 24 GB or less needs other settings." : `This GPU has ${Math.round(smallest / 1024)} GB, too little for gpt-oss with these settings.`}</strong>{" "}
        vLLM prepares 83 CUDA graphs for it, and the model runs out of memory while loading. The settings tested on a 22 GB card: 16k context, 85% memory share and only small graphs.
      </span>
      <button type="button" className="btn small" onClick={() => { onApply(forSmallGpu(form)); }}>Use the small-GPU settings</button>
    </div>
  );
}

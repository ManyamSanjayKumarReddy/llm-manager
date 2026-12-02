import { useState } from "react";

import { Pill } from "../../components/ui";
import { EVENT_EXAMPLE, KEY_EXAMPLE, PLATFORM_TABS, SWAP_EXAMPLE, VERIFY_EXAMPLE, type PlatformTab } from "./content";
import { Check, Section, Tabs } from "./parts";

const LEVEL = { pass: { tone: "ok", word: "ok" }, warn: { tone: "warn", word: "check" }, fail: { tone: "bad", word: "fix" } } as const;

export function Platform() {
  const [tab, setTab] = useState<PlatformTab>("scheduling");
  const current = PLATFORM_TABS.find((t) => t.id === tab) ?? PLATFORM_TABS[0];
  return (
    <Section id="platform" label="Platform" title="Everything needed to run models as a shared service" intro="Scheduling, server operations, access control and monitoring in one console, behind one API.">
      <Tabs name="platform" label="Platform areas" items={PLATFORM_TABS} value={tab} onChange={setTab} />
      <div className="lp-panel" id="platform-panel" role="tabpanel" aria-labelledby={`platform-tab-${tab}`}>
        <div className="lp-panel-text">
          <h3>{current.title}</h3>
          <p>{current.text}</p>
          <ul className="lp-points">
            {current.points.map((point) => <li key={point}><Check />{point}</li>)}
          </ul>
        </div>
        <figure className="lp-example">
          <figcaption>Example</figcaption>
          <Example tab={tab} />
        </figure>
      </div>
    </Section>
  );
}

function Example({ tab }: { tab: PlatformTab }) {
  if (tab === "scheduling") {
    return (
      <ol className="lp-rows">
        {SWAP_EXAMPLE.map((s, i) => (
          <li key={i}><span className="lp-num">{i + 1}</span><div><strong>{s.who}</strong><span>{s.text}</span></div><Pill>{s.state}</Pill></li>
        ))}
      </ol>
    );
  }
  if (tab === "operations") {
    return (
      <ul className="lp-rows">
        {VERIFY_EXAMPLE.map((c) => (
          <li key={c.title}><Pill tone={LEVEL[c.level].tone}>{LEVEL[c.level].word}</Pill><div><strong>{c.title}</strong><span>{c.detail}</span></div></li>
        ))}
      </ul>
    );
  }
  if (tab === "access") {
    return (
      <div className="lp-table-scroll">
        <table className="lp-table">
          <thead><tr><th>Key</th><th>Models</th><th>Limit</th><th>Tokens, 7 d</th></tr></thead>
          <tbody>
            {KEY_EXAMPLE.map((k) => <tr key={k.label}><td><strong>{k.label}</strong></td><td>{k.models}</td><td>{k.limit}</td><td>{k.tokens}</td></tr>)}
          </tbody>
        </table>
      </div>
    );
  }
  return (
    <ul className="lp-rows">
      {EVENT_EXAMPLE.map((e) => (
        <li key={e.time}><span className="lp-time">{e.time}</span><div><strong>{e.kind}</strong><span>{e.text}</span></div></li>
      ))}
    </ul>
  );
}

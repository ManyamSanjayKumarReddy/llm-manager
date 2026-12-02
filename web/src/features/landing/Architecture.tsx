import { Section } from "./parts";

function Node({ title, sub, items }: { title: string; sub: string; items: readonly string[] }) {
  return (
    <div className="lp-node">
      <h3>{title}</h3>
      <p>{sub}</p>
      <ul>{items.map((i) => <li key={i}>{i}</li>)}</ul>
    </div>
  );
}

function Wire({ top, bottom, reverse = false }: { top: string; bottom: string; reverse?: boolean }) {
  return (
    <div className={`lp-wire ${reverse ? "reverse" : ""}`}>
      <span>{top}</span>
      <i aria-hidden="true" />
      <span>{bottom}</span>
    </div>
  );
}

export function Architecture() {
  return (
    <Section id="architecture" label="Architecture" title="Fits inside your network" intro="Applications talk to one router. GPU servers connect out to it, so nothing on them has to be exposed." tone="raised">
      <div className="lp-diagram">
        <Node title="Your applications" sub="Anything that speaks the OpenAI API" items={["Internal tools", "Assistants and agents", "Batch jobs"]} />
        <Wire top="HTTPS" bottom="with an API key" />
        <Node title="Wakeful" sub="Router and console, on a machine you control" items={["OpenAI-compatible router", "Wake and sleep scheduler", "Web console", "PostgreSQL"]} />
        <Wire top="Encrypted WebSocket" bottom="opened by the server" reverse />
        <Node title="GPU servers" sub="One or many" items={["Wakeful agent", "vLLM containers", "Your NVIDIA GPUs"]} />
      </div>
      <p className="lp-note">The GPU server opens its connection, which is why that arrow points towards Wakeful. Requests and commands then travel back down it.</p>
    </Section>
  );
}

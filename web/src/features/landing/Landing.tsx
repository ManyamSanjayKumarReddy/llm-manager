import { useEffect } from "react";

import { BRAND } from "../../brand";
import { Link } from "../../router/Link";
import { Architecture } from "./Architecture";
import { ConsolePreview } from "./ConsolePreview";
import { ASSURANCES, MEASURED, METRICS } from "./content";
import { Header } from "./Header";
import { Check } from "./parts";
import { Platform } from "./Platform";
import { Assistants, Deployment, Developers, Faq, Footer, Pilot, Requirements, Security, UseCases } from "./Sections";

export function Landing({ signedIn }: { signedIn: boolean }) {
  useEffect(() => {
    document.title = `${BRAND.name} · Self-hosted model serving for vLLM`;
  }, []);
  return (
    <div className="lp">
      <a className="lp-skip" href="#main">Skip to content</a>
      <Header signedIn={signedIn} />
      <main id="main">
        <Hero signedIn={signedIn} />
        <Metrics />
        <Platform />
        <Architecture />
        <Deployment />
        <Security />
        <Developers />
        <Assistants />
        <UseCases />
        <Requirements />
        <Faq />
        <Pilot />
      </main>
      <Footer signedIn={signedIn} />
    </div>
  );
}

function Hero({ signedIn }: { signedIn: boolean }) {
  return (
    <section className="lp-hero" aria-labelledby="hero-title">
      <div className="lp-wrap">
        <p className="lp-label">Self-hosted model serving for vLLM</p>
        <h1 id="hero-title">Run more models on the GPUs you already own</h1>
        <p className="lp-lead">{BRAND.name} puts idle models to sleep, wakes them when a request arrives, and serves them all through one OpenAI-compatible API, on infrastructure you control.</p>
        <div className="lp-actions center">
          {signedIn ? <Link className="lp-btn primary large" to="/overview">Open dashboard</Link> : <a className="lp-btn primary large" href="#pilot">Request a pilot</a>}
          <a className="lp-btn large" href="#architecture">See the architecture</a>
        </div>
        <ul className="lp-assurances">
          {ASSURANCES.map((a) => <li key={a}><Check />{a}</li>)}
        </ul>
        <ConsolePreview />
      </div>
    </section>
  );
}

function Metrics() {
  return (
    <section className="lp-metrics" aria-label="Key figures">
      <div className="lp-wrap">
        <dl>
          {METRICS.map((m) => (
            <div key={m.label}><dt>{m.label}{m.note ? <sup>*</sup> : null}</dt><dd>{m.value}</dd></div>
          ))}
        </dl>
        <p className="lp-note"><sup>*</sup> {MEASURED}</p>
      </div>
    </section>
  );
}

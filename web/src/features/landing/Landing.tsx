import { useState } from "react";

import { BRAND } from "../../brand";
import { Logo } from "../../components/Logo";
import { Marquee } from "../../components/Marquee";
import { Reveal } from "../../components/Reveal";
import { Deco } from "../../components/Stickers";
import { Pill } from "../../components/ui";
import { Link } from "../../router/Link";
import { AUDIENCE, CONNECT_STEPS, FACTS, FAQ, FEATURES, NEEDS, NOT_BUILT, PARTNER, PRIORITY_STEPS, STEPS, TICKER, TRUST, VERIFY_EXAMPLE, type IconName } from "./content";
import { HeroDemo } from "./HeroDemo";

const ICONS: Record<IconName, string> = {
  bolt: "M13 2 4 14h7l-1 8 9-12h-7z",
  layers: "m12 3 9 5-9 5-9-5zM3 13l9 5 9-5M3 17.5l9 5 9-5",
  gauge: "M4 18a8 8 0 1 1 16 0M12 18l4-6",
  plug: "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4",
  key: "M14 10a5 5 0 1 1-4.6-5M13 10l8 8M18 15l3 3M16 17l2 2",
  chart: "M4 20V4M4 20h16M8 16v-4M12 16V8M16 16v-6",
  shield: "M12 3 5 6v6c0 4.4 3 7.3 7 9 4-1.7 7-4.6 7-9V6z",
  sliders: "M4 7h10M18 7h2M4 17h2M10 17h10M14 5v4M8 15v4",
  server: "M4 5h16v5H4zM4 14h16v5H4zM8 7.5h.01M8 16.5h.01",
  box: "m12 3 8 4.5v9L12 21l-8-4.5v-9zM12 12l8-4.5M12 12v9M12 12 4 7.5",
  pulse: "M3 12h4l3-7 4 14 3-7h4",
};

function Icon({ name }: { name: IconName }) {
  return (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={ICONS[name]} />
    </svg>
  );
}

export function Landing({ signedIn }: { signedIn: boolean }) {
  return (
    <div className="landing">
      <div className="landing-glow" aria-hidden="true" />
      <Nav signedIn={signedIn} />
      <main>
        <Hero signedIn={signedIn} />
        <Marquee items={TICKER} />
        <Problem />
        <HowItWorks />
        <Connect />
        <Verify />
        <Trust />
        <Features />
        <Priority />
        <Snippet />
        <Audience />
        <Requirements />
        <Faq />
        <Partner />
        <Closing signedIn={signedIn} />
      </main>
      <Footer signedIn={signedIn} />
    </div>
  );
}

/** The main call to action: sign in, or straight to the dashboard when already signed in. */
function Cta({ signedIn, big = false }: { signedIn: boolean; big?: boolean }) {
  return (
    <Link className={`btn primary ${big ? "big" : ""}`} to={signedIn ? "/overview" : "/signin"}>
      {signedIn ? "Open dashboard" : "Sign in"}
    </Link>
  );
}

function Nav({ signedIn }: { signedIn: boolean }) {
  return (
    <header className="landing-nav">
      <Logo to="/" />
      <nav aria-label="Page sections" className="landing-links">
        <a href="#how">How it works</a>
        <a href="#verify">Verify</a>
        <a href="#security">Security</a>
        <a href="#features">Features</a>
        <a href="#requirements">Requirements</a>
        <a href="#faq">FAQ</a>
      </nav>
      <Cta signedIn={signedIn} />
    </header>
  );
}

function Hero({ signedIn }: { signedIn: boolean }) {
  return (
    <section className="hero" aria-labelledby="hero-title">
      <div className="hero-copy">
        <span className="eyebrow"><span className="live-dot" /> Self-hosted vLLM, on your own GPUs</span>
        <h1 id="hero-title">
          Models that <em>wake</em> when you call.
        </h1>
        <p className="dim lead">{BRAND.description}</p>
        <div className="row hero-cta">
          <Cta signedIn={signedIn} big />
          <a className="btn big" href="#partner">Become a design partner</a>
          <a className="btn big" href="#how">See how it works</a>
        </div>
        <ul className="facts-row">
          {FACTS.map((f) => <li key={f.label}><strong>{f.value}</strong><span>{f.label}</span></li>)}
        </ul>
        <p className="fine dim">Measured in our cloud test: gpt-oss-20b, vLLM 0.10.1, one RTX 4090. Yours depends on the model and the GPU.</p>
      </div>
      <div className="hero-visual">
        <HeroDemo />
        <div className="hero-stickers" aria-hidden="true">
          <Deco name="metal" size={92} rotate={-10} className="s1" />
          <Deco name="star" size={84} delay={1.4} rotate={8} className="s2" />
          <Deco name="pill" size={96} delay={0.7} rotate={-4} className="s3" />
        </div>
      </div>
    </section>
  );
}

function Problem() {
  return (
    <section className="section split" aria-labelledby="problem-title">
      <Reveal>
        <span className="eyebrow">The problem</span>
        <h2 id="problem-title" className="display">Your GPUs are full. Your models are mostly <em>idle</em>.</h2>
        <p className="dim lead">A model that stays loaded all day holds its GPU memory even when nobody is asking. Every new model then needs another card, or does not get to run.</p>
      </Reveal>
      <Reveal delay={120}>
        <div className="compare">
          <div className="surface compare-card">
            <Pill tone="bad">before</Pill>
            <h3>Always loaded</h3>
            <p className="dim">Each model keeps its own card full around the clock. The next one waits for hardware.</p>
            <div className="meter-row"><span>GPU 0</span><div className="bar"><i className="full" /></div></div>
            <div className="meter-row"><span>GPU 1</span><div className="bar"><i className="full" /></div></div>
          </div>
          <div className="surface compare-card glow">
            <Pill tone="ok">{`with ${BRAND.name}`}</Pill>
            <h3>Taking turns</h3>
            <p className="dim">Models sleep when idle and wake on the next request, so several can share the same cards.</p>
            <div className="meter-row"><span>GPU 0</span><div className="bar"><i className="low" /></div></div>
            <div className="meter-row"><span>GPU 1</span><div className="bar"><i className="low" /></div></div>
          </div>
        </div>
      </Reveal>
    </section>
  );
}

function HowItWorks() {
  return (
    <section className="section" id="how" aria-labelledby="how-title">
      <Reveal>
        <span className="eyebrow">How it works</span>
        <h2 id="how-title" className="display">Connect, verify, then <em>call</em> it.</h2>
      </Reveal>
      <div className="steps">
        {STEPS.map((step, i) => (
          <Reveal key={step.no} delay={i * 100}>
            <article className="surface step-card">
              <span className="big-no mono">{step.no}</span>
              <h3>{step.title}</h3>
              <p className="dim">{step.text}</p>
            </article>
          </Reveal>
        ))}
      </div>
    </section>
  );
}

function Connect() {
  const [copied, setCopied] = useState(false);
  const origin = window.location.origin;
  const command = `curl -fsSL ${origin}/install-agent.sh | sudo bash -s -- wkt_YOUR_TOKEN`;

  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      setTimeout(() => { setCopied(false); }, 2000);
    } catch {
      // clipboard blocked: the text stays selectable
    }
  }
  return (
    <section className="section split" id="connect" aria-labelledby="connect-title">
      <Reveal>
        <span className="eyebrow">Connect a server</span>
        <h2 id="connect-title" className="display">One command connects a <em>GPU server</em>.</h2>
        <p className="dim lead">The agent runs as a small container on the machine and connects out to {BRAND.name}. No open port, no certificate, no inbound firewall rule.</p>
        <ol className="flow-list">
          {CONNECT_STEPS.map((step, i) => (
            <li key={step.title}>
              <span className="tl-no mono">{i + 1}</span>
              <div><strong>{step.title}</strong><span className="dim">{step.text}</span></div>
            </li>
          ))}
        </ol>
      </Reveal>
      <Reveal delay={120}>
        <div className="code-card surface">
          <div className="code-tabs">
            <span className="mono dim small-text">on the GPU server</span>
            <button type="button" className="btn small copy-code" onClick={() => void copy()}>{copied ? "Copied" : "Copy"}</button>
          </div>
          <pre className="command wrap" aria-label="Install command"><code>{command}</code></pre>
        </div>
      </Reveal>
    </section>
  );
}

const LEVEL = { pass: { tone: "ok", word: "ok" }, warn: { tone: "warn", word: "check" }, fail: { tone: "bad", word: "fix" } } as const;

function Verify() {
  return (
    <section className="section split" id="verify" aria-labelledby="verify-title">
      <Reveal>
        <span className="eyebrow">Verify a server</span>
        <h2 id="verify-title" className="display">Find the problem <em>before</em> a model does.</h2>
        <p className="dim lead">A missing driver or container runtime usually shows up as a model that will not start. {BRAND.name} checks the machine first and tells you what to do about each problem.</p>
        <p className="dim">It looks at the GPUs, driver, Docker and its NVIDIA runtime, the vLLM image, RAM, disk and the way out to Hugging Face. It changes nothing on the server.</p>
      </Reveal>
      <Reveal delay={120}>
        <figure className="surface check-demo" aria-label="Example of a server check">
          <figcaption className="mono dim small-text">Example result</figcaption>
          <ul>
            {VERIFY_EXAMPLE.map((c) => (
              <li key={c.title}>
                <Pill tone={LEVEL[c.level].tone}>{LEVEL[c.level].word}</Pill>
                <div>
                  <strong>{c.title}</strong>
                  <div className="dim">{c.detail}</div>
                  {c.fix ? <div className={`check-fix ${c.level}`}>{c.fix}</div> : null}
                </div>
              </li>
            ))}
          </ul>
        </figure>
      </Reveal>
    </section>
  );
}

function Trust() {
  return (
    <section className="section" id="security" aria-labelledby="security-title">
      <Reveal>
        <span className="eyebrow">Private by design</span>
        <h2 id="security-title" className="display">Your models stay on <em>your</em> machines.</h2>
        <p className="dim lead">Run {BRAND.name} yourself and requests stay inside your network. Your GPU servers need no port open to it.</p>
      </Reveal>
      <div className="trust-grid">
        {TRUST.map((t, i) => (
          <Reveal key={t.title} delay={i * 90}>
            <article className="surface feature">
              <span className="icon-tile"><Icon name={t.icon} /></span>
              <h3>{t.title}</h3>
              <p className="dim">{t.text}</p>
            </article>
          </Reveal>
        ))}
      </div>
    </section>
  );
}

function Audience() {
  return (
    <section className="section" id="who" aria-labelledby="who-title">
      <Reveal>
        <span className="eyebrow">Who it is for</span>
        <h2 id="who-title" className="display">For people who run models on <em>their own</em> GPUs.</h2>
      </Reveal>
      <div className="audience-grid">
        {AUDIENCE.map((a, i) => (
          <Reveal key={a.title} delay={(i % 4) * 70}>
            <article className="audience">
              <h3>{a.title}</h3>
              <p className="dim">{a.text}</p>
            </article>
          </Reveal>
        ))}
      </div>
    </section>
  );
}

function Requirements() {
  return (
    <section className="section split top" id="requirements" aria-labelledby="requirements-title">
      <Reveal>
        <span className="eyebrow">Before you start</span>
        <h2 id="requirements-title" className="display">What your server <em>needs</em>.</h2>
        <ul className="needs">
          {NEEDS.map((n) => (
            <li key={n.title}><strong>{n.title}</strong><span className="dim">{n.text}</span></li>
          ))}
        </ul>
      </Reveal>
      <Reveal delay={120}>
        <div className="surface not-built">
          <span className="eyebrow">Straight with you</span>
          <h3>Not built yet</h3>
          <ul>
            {NOT_BUILT.map((item) => <li key={item}>{item}</li>)}
          </ul>
          <p className="dim">If one of these decides it for you, better to know now.</p>
        </div>
      </Reveal>
    </section>
  );
}

function Features() {
  return (
    <section className="section" id="features" aria-labelledby="features-title">
      <Reveal>
        <span className="eyebrow">What you get</span>
        <h2 id="features-title" className="display">Everything around the <em>wake-up</em>, too.</h2>
      </Reveal>
      <div className="feature-grid">
        {FEATURES.map((f, i) => (
          <Reveal key={f.title} delay={(i % 4) * 70}>
            <article className="surface feature">
              <span className="icon-tile"><Icon name={f.icon} /></span>
              <h3>{f.title}</h3>
              <p className="dim">{f.text}</p>
            </article>
          </Reveal>
        ))}
      </div>
    </section>
  );
}

function Priority() {
  return (
    <section className="section split" id="priority" aria-labelledby="priority-title">
      <Reveal>
        <span className="eyebrow">Priority</span>
        <h2 id="priority-title" className="display">When two models want one GPU, the <em>important</em> one goes first.</h2>
        <p className="dim lead">Give each model a number. If both have requests waiting, the higher one is next. The other finishes what it is already answering and steps aside.</p>
        <p className="dim">A lower-priority model never interrupts a busy higher one, and equal priorities take turns. If something important cannot wait, you can switch on preemption, which stops a less important model’s running requests after a delay you choose. It is off by default.</p>
      </Reveal>
      <Reveal delay={120}>
        <ol className="timeline-demo surface">
          {PRIORITY_STEPS.map((s, i) => (
            <li key={i}>
              <span className="tl-no mono">{i + 1}</span>
              <div>
                <strong>{s.who}</strong> <span className="dim mono small-text">{s.note}</span>
                <div className="dim">{s.text}</div>
              </div>
              <Pill>{s.state}</Pill>
            </li>
          ))}
        </ol>
      </Reveal>
    </section>
  );
}

const CURL = (origin: string) => `curl ${origin}/v1/chat/completions \\
  -H "Authorization: Bearer $YOUR_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "gpt-oss-20b",
    "messages": [{"role": "user", "content": "Hello!"}]
  }'`;

const PYTHON = (origin: string) => `from openai import OpenAI

client = OpenAI(base_url="${origin}/v1", api_key="YOUR_API_KEY")
reply = client.chat.completions.create(
    model="gpt-oss-20b",
    messages=[{"role": "user", "content": "Hello!"}],
)
print(reply.choices[0].message.content)`;

function Snippet() {
  const [tab, setTab] = useState<"curl" | "python">("curl");
  const [copied, setCopied] = useState(false);
  const origin = window.location.origin;
  const code = tab === "curl" ? CURL(origin) : PYTHON(origin);

  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => { setCopied(false); }, 2000);
    } catch {
      // clipboard blocked: the text stays selectable
    }
  }
  return (
    <section className="section split" aria-labelledby="snippet-title">
      <Reveal>
        <span className="eyebrow">Drop-in</span>
        <h2 id="snippet-title" className="display">Same API. Different <em>base URL</em>.</h2>
        <p className="dim lead">Any tool that speaks the OpenAI API works. If the model you ask for is asleep, the request waits for it to wake, then streams the answer as usual.</p>
      </Reveal>
      <Reveal delay={120}>
        <div className="code-card surface">
          <div className="code-tabs" role="tablist" aria-label="Language">
            {(["curl", "python"] as const).map((t) => (
              <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => { setTab(t); }}>{t === "curl" ? "curl" : "Python"}</button>
            ))}
            <button type="button" className="btn small copy-code" onClick={() => void copy()}>{copied ? "Copied" : "Copy"}</button>
          </div>
          <pre className="command" aria-label="Example request"><code>{code}</code></pre>
        </div>
      </Reveal>
    </section>
  );
}

function Faq() {
  return (
    <section className="section" id="faq" aria-labelledby="faq-title">
      <Reveal>
        <span className="eyebrow">FAQ</span>
        <h2 id="faq-title" className="display">Straight <em>answers</em>.</h2>
      </Reveal>
      <Reveal delay={80}>
        <div className="faq">
          {FAQ.map((item) => (
            <details key={item.q}>
              <summary>{item.q}</summary>
              <p className="dim">{item.a}</p>
            </details>
          ))}
        </div>
      </Reveal>
    </section>
  );
}

const PARTNER_MAIL = `mailto:${PARTNER.email}?subject=${encodeURIComponent(PARTNER.subject)}`;

function Partner() {
  return (
    <section className="section split top" id="partner" aria-labelledby="partner-title">
      <Reveal>
        <span className="eyebrow">Design partners</span>
        <h2 id="partner-title" className="display">Become a design <em>partner</em>.</h2>
        <p className="dim lead">We are looking for a few teams to run {BRAND.name} on their own GPUs and tell us what is missing.</p>
        <div className="row hero-cta">
          <a className="btn primary big" href={PARTNER_MAIL}>Email us to join</a>
          <span className="dim mono small-text partner-mail">{PARTNER.email}</span>
        </div>
      </Reveal>
      <Reveal delay={120}>
        <div className="surface partner-card">
          <div>
            <h3>What you get</h3>
            <ul>{PARTNER.get.map((item) => <li key={item}>{item}</li>)}</ul>
          </div>
          <div>
            <h3>What we ask</h3>
            <ul>{PARTNER.ask.map((item) => <li key={item}>{item}</li>)}</ul>
          </div>
        </div>
      </Reveal>
    </section>
  );
}

function Closing({ signedIn }: { signedIn: boolean }) {
  return (
    <section className="closing" aria-labelledby="closing-title">
      <Reveal>
        <div className="closing-card surface glow">
          <div className="closing-stickers" aria-hidden="true">
            <Deco name="rocket" size={110} rotate={-6} />
            <Deco name="sparkles" size={90} delay={1.2} rotate={8} />
          </div>
          <h2 id="closing-title" className="display">Give your GPUs a <em>rest</em>.</h2>
          <p className="dim lead">{signedIn ? "Register your models and watch them wake and sleep." : "Sign in to register your models and watch them wake and sleep."}</p>
          <Cta signedIn={signedIn} big />
        </div>
      </Reveal>
    </section>
  );
}

function Footer({ signedIn }: { signedIn: boolean }) {
  return (
    <footer className="landing-footer">
      <Logo size={22} to="/" />
      <nav aria-label="Footer">
        <a href="#how">How it works</a>
        <a href="#verify">Verify</a>
        <a href="#security">Security</a>
        <a href="#requirements">Requirements</a>
        <a href="#faq">FAQ</a>
        <a href="#partner">Design partners</a>
        <Link to={signedIn ? "/overview" : "/signin"}>{signedIn ? "Dashboard" : "Sign in"}</Link>
      </nav>
      <span className="mono dim small-text">© {new Date().getFullYear()} {BRAND.name}</span>
    </footer>
  );
}

import { useState } from "react";

import { BRAND } from "../../brand";
import { Logo } from "../../components/Logo";
import { Link } from "../../router/Link";
import { API_NOTES, DEPLOY_STEPS, FAQ, MCP_EXAMPLE, MCP_NOTE, MCP_POINTS, NAV, NEEDS, NOT_BUILT, PARTNER, SECURITY_GROUPS, USE_CASES } from "./content";
import { Check, CodeBlock, Section, Tabs } from "./parts";

const PARTNER_MAIL = `mailto:${PARTNER.email}?subject=${encodeURIComponent(PARTNER.subject)}`;

export function Deployment() {
  const command = `curl -fsSL ${window.location.origin}/install-agent.sh | sudo bash -s -- wkt_YOUR_TOKEN`;
  return (
    <Section id="deployment" label="Deployment" title="From a bare GPU server to a shared API" intro="Four steps, and the second one is a single command on each GPU machine.">
      <ol className="lp-steps">
        {DEPLOY_STEPS.map((step, i) => (
          <li key={step.title}><span className="lp-num">{i + 1}</span><h3>{step.title}</h3><p>{step.text}</p></li>
        ))}
      </ol>
      <CodeBlock title="On each GPU server" name="Install command" code={command} />
    </Section>
  );
}

export function Security() {
  return (
    <Section id="security" label="Security" title="Built to run where your data lives" intro={`Run ${BRAND.name} on your own infrastructure. These controls are in the product today.`} tone="raised">
      <div className="lp-controls">
        {SECURITY_GROUPS.map((group) => (
          <div key={group.title} className="lp-control">
            <h3>{group.title}</h3>
            <ul className="lp-points">
              {group.items.map((item) => <li key={item}><Check />{item}</li>)}
            </ul>
          </div>
        ))}
      </div>
    </Section>
  );
}

const LANGUAGES = [
  { id: "curl", label: "curl" },
  { id: "python", label: "Python" },
  { id: "node", label: "Node.js" },
] as const;
type Language = (typeof LANGUAGES)[number]["id"];

function sample(language: Language, origin: string): string {
  if (language === "curl") {
    return `curl ${origin}/v1/chat/completions \\
  -H "Authorization: Bearer $YOUR_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "gpt-oss-20b",
    "messages": [{"role": "user", "content": "Hello!"}]
  }'`;
  }
  if (language === "python") {
    return `from openai import OpenAI

client = OpenAI(base_url="${origin}/v1", api_key="YOUR_API_KEY")
reply = client.chat.completions.create(
    model="gpt-oss-20b",
    messages=[{"role": "user", "content": "Hello!"}],
)
print(reply.choices[0].message.content)`;
  }
  return `import OpenAI from "openai";

const client = new OpenAI({ baseURL: "${origin}/v1", apiKey: "YOUR_API_KEY" });
const reply = await client.chat.completions.create({
  model: "gpt-oss-20b",
  messages: [{ role: "user", content: "Hello!" }],
});
console.log(reply.choices[0].message.content);`;
}

export function Developers() {
  const [language, setLanguage] = useState<Language>("curl");
  return (
    <Section id="developers" label="Developers" title="No new SDK to learn" intro="Keep your OpenAI client. Change the base URL and the key.">
      <div className="lp-split">
        <ul className="lp-notes">
          {API_NOTES.map((n) => <li key={n.title}><h3>{n.title}</h3><p>{n.text}</p></li>)}
        </ul>
        <div id="code-panel" role="tabpanel" aria-labelledby={`code-tab-${language}`}>
          <CodeBlock title="Example" name="Example request" code={sample(language, window.location.origin)}>
            <Tabs name="code" label="Language" items={LANGUAGES} value={language} onChange={setLanguage} />
          </CodeBlock>
        </div>
      </div>
    </Section>
  );
}

export function Assistants() {
  const command = `claude mcp add --transport http wakeful \\
  ${window.location.origin}/api/mcp \\
  --header "Authorization: Bearer wka_YOUR_TOKEN"`;
  return (
    <Section id="mcp" label="MCP for AI assistants" title="Ask your GPU fleet a question" intro={`${BRAND.name} is an MCP server. Connect Claude or another MCP client and ask about models, servers, usage and failures in plain words.`} tone="raised">
      <div className="lp-split">
        <div className="lp-assist">
          <ul className="lp-points">
            {MCP_POINTS.map((point) => <li key={point}><Check />{point}</li>)}
          </ul>
          <CodeBlock title="Connect Claude Code" name="Assistant setup" code={command} />
          <p className="lp-note">{MCP_NOTE}</p>
        </div>
        <figure className="lp-example">
          <figcaption>Example conversation</figcaption>
          <ol className="lp-chat">
            {MCP_EXAMPLE.map((turn) => (
              <li key={turn.tool}>
                <p className="lp-ask">{turn.ask}</p>
                <div className="lp-answer"><span>{turn.tool}</span><p>{turn.answer}</p></div>
              </li>
            ))}
          </ol>
        </figure>
      </div>
    </Section>
  );
}

export function UseCases() {
  return (
    <Section id="use-cases" label="Use cases" title="For teams that run models on GPUs they control">
      <div className="lp-cards">
        {USE_CASES.map((u) => <article key={u.title}><h3>{u.title}</h3><p>{u.text}</p></article>)}
      </div>
    </Section>
  );
}

export function Requirements() {
  return (
    <Section id="requirements" label="Before you start" title="Requirements and current limitations" intro="What a GPU server needs, and what the product does not do yet." tone="raised">
      <div className="lp-split">
        <div className="lp-box">
          <h3>Server requirements</h3>
          <dl>
            {NEEDS.map((n) => <div key={n.title}><dt>{n.title}</dt><dd>{n.text}</dd></div>)}
          </dl>
        </div>
        <div className="lp-box">
          <h3>Not available today</h3>
          <ul className="lp-missing">{NOT_BUILT.map((item) => <li key={item}>{item}</li>)}</ul>
          <p className="lp-note">If one of these is essential for you, tell us. Design partners help decide the order. <Link to="/limits">All the limits</Link></p>
        </div>
      </div>
    </Section>
  );
}

export function Faq() {
  return (
    <Section id="faq" label="FAQ" title="Common questions">
      <div className="lp-faq">
        {FAQ.map((item) => (
          <details key={item.q}>
            <summary>{item.q}</summary>
            <p>{item.a}</p>
          </details>
        ))}
      </div>
    </Section>
  );
}

export function Pilot() {
  return (
    <section className="lp-section" id="pilot" aria-labelledby="pilot-title">
      <div className="lp-wrap">
        <div className="lp-pilot">
          <div>
            <p className="lp-label">Design partner programme</p>
            <h2 id="pilot-title">Pilot {BRAND.name} on your own GPUs</h2>
            <p className="lp-intro">We are looking for a few teams to run it on real workloads and tell us what is missing.</p>
            <div className="lp-actions">
              <a className="lp-btn primary large" href={PARTNER_MAIL}>Email us about a pilot</a>
              <span className="lp-mail">{PARTNER.email}</span>
            </div>
          </div>
          <div className="lp-terms">
            <div><h3>What you get</h3><ul className="lp-points">{PARTNER.get.map((i) => <li key={i}><Check />{i}</li>)}</ul></div>
            <div><h3>What we ask</h3><ul className="lp-points">{PARTNER.ask.map((i) => <li key={i}><Check />{i}</li>)}</ul></div>
          </div>
        </div>
      </div>
    </section>
  );
}

export function Footer({ signedIn, base = "" }: { signedIn: boolean; base?: string }) {
  return (
    <footer className="lp-footer">
      <div className="lp-wrap">
        <div className="lp-footer-top">
          <div className="lp-footer-brand">
            <Logo size={24} to="/" />
            <p>Self-hosted model serving for vLLM: one API, many models, the GPUs you already have.</p>
          </div>
          <nav aria-label="Footer" className="lp-footer-nav">
            <div><h2>Product</h2>{NAV.slice(0, 4).map((n) => <a key={n.href} href={`${base}${n.href}`}>{n.label}</a>)}</div>
            <div><h2>Resources</h2><a href={`${base}#developers`}>API examples</a><a href={`${base}#mcp`}>MCP server</a><a href={`${base}#requirements`}>Requirements</a><Link to="/limits">Limits</Link><a href={`${base}#faq`}>FAQ</a></div>
            <div><h2>Contact</h2><a href={`${base}#pilot`}>Design partners</a><a href={PARTNER_MAIL}>Email</a><Link to={signedIn ? "/overview" : "/signin"}>{signedIn ? "Dashboard" : "Sign in"}</Link></div>
          </nav>
        </div>
        <p className="lp-legal">© {new Date().getFullYear()} {BRAND.name}. All rights reserved.</p>
      </div>
    </footer>
  );
}

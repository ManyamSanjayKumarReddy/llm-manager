import { useEffect } from "react";

import { BRAND } from "../../brand";
import { Link } from "../../router/Link";
import { Header } from "./Header";
import { LIMIT_GROUPS, NOT_BUILT, PARTNER } from "./content";
import { Section } from "./parts";
import { Footer } from "./Sections";

/** A public page that says what the product does not do, so nobody finds out after installing it. */
export function Limits({ signedIn }: { signedIn: boolean }) {
  useEffect(() => {
    document.title = `Limits · ${BRAND.name}`;
  }, []);
  return (
    <div className="lp">
      <a className="lp-skip" href="#main">Skip to content</a>
      <Header signedIn={signedIn} base="/" />
      <main id="main">
        <section className="lp-section" aria-labelledby="limits-title">
          <div className="lp-wrap">
            <header className="lp-head">
              <p className="lp-label">Before you start</p>
              <h1 id="limits-title">What {BRAND.name} does not do</h1>
              <p className="lp-intro">The limits we know about today, in plain words. If one of them matters to you, <a href={`mailto:${PARTNER.email}`}>tell us</a>: it helps decide what we build next.</p>
            </header>
          </div>
        </section>
        {LIMIT_GROUPS.map((group, i) => (
          <Section key={group.title} id={`limits-${i}`} label="Limits" title={group.title} tone={i % 2 === 0 ? "raised" : undefined}>
            <dl className="lp-limits">
              {group.items.map((item) => <div key={item.title}><dt>{item.title}</dt><dd>{item.text}</dd></div>)}
            </dl>
          </Section>
        ))}
        <Section id="not-built" label="Not built yet" title="Missing features" intro="These are not in the product today." tone="raised">
          <ul className="lp-missing">{NOT_BUILT.map((item) => <li key={item}>{item}</li>)}</ul>
          <p className="lp-note"><Link to="/">Back to the overview</Link></p>
        </Section>
      </main>
      <Footer signedIn={signedIn} base="/" />
    </div>
  );
}

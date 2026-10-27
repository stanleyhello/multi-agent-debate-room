import React from 'react';
import { Link } from 'react-router-dom';
import content from '../content.json';

function Home() {
  const { home } = content;

  return (
    <div className="app-page">
      <header>
        <h1>{home.heroTitle}</h1>
        <p>{home.heroSubtitle}</p>
      </header>
      <div className="page-actions">
        <Link className="page-button" to="/enhanced-debate/configuration">{home.heroPrimaryCta}</Link>
        <Link className="page-button page-button-secondary" to="/contact">{home.heroSecondaryCta}</Link>
      </div>
      <article className="page-callout">
        <h2>{home.heroCardTitle}</h2>
        <p>{home.heroCardText}</p>
      </article>

      <section className="page-section">
        <h2>{home.overviewTitle}</h2>
        <p className="page-muted">{home.overviewSubtitle}</p>
        {home.offers.map((offer, index) => (
          <article key={`${offer.title}-${index}`}>
            <div className="page-card-heading">
              <span className="page-badge">{index + 1}</span>
              <h3>{offer.title}</h3>
            </div>
            <p>{offer.text}</p>
          </article>
        ))}
      </section>

      <article className="page-callout">
        <h2>{home.ctaTitle}</h2>
        <p>{home.ctaSubtitle}</p>
        <Link className="page-button" to="/contact">{home.ctaButton}</Link>
      </article>
    </div>
  );
}

export default Home;

import React from 'react';
import { Link } from 'react-router-dom';
import content from '../content.json';

function Findings() {
  const { findings } = content;

  return (
    <div className="app-page">
      <header>
        <h1>{findings.headerTitle}</h1>
        <p>{findings.headerSubtitle}</p>
      </header>

      <p className="page-notice">{findings.dataNotice}</p>

      <section className="page-section" aria-labelledby="findings-metrics">
        <h2 id="findings-metrics">{findings.metricsTitle}</h2>
        <div className="page-stats">
          {findings.metrics.map(metric => (
            <article className="page-callout" key={metric.label}>
              <h3>{metric.label}</h3>
              <p className="page-metric-value">{metric.value}</p>
              <p className="page-muted">{metric.description}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="page-section" aria-labelledby="findings-hypotheses">
        <h2 id="findings-hypotheses">{findings.hypothesesTitle}</h2>
        <p className="page-muted">{findings.hypothesesDescription}</p>
        {findings.hypotheses.map(hypothesis => (
          <article key={hypothesis.title}>
            <div className="page-card-heading">
              <h3>{hypothesis.title}</h3>
              <span className="page-badge">{findings.hypothesisStatus}</span>
            </div>
            <p>{hypothesis.assertion}</p>
            <p className="page-muted"><strong>{findings.evidenceLabel}</strong> {hypothesis.evidenceNeeded}</p>
          </article>
        ))}
      </section>

      <section className="page-section" aria-labelledby="findings-methodology">
        <h2 id="findings-methodology">{findings.methodologyTitle}</h2>
        <ul>
          {findings.methodology.map(item => <li key={item}>{item}</li>)}
        </ul>
      </section>

      <article className="page-callout">
        <h2>{findings.ctaTitle}</h2>
        <p>{findings.ctaSubtitle}</p>
        <Link className="page-button" to="/debate-room">{findings.ctaButton}</Link>
      </article>
    </div>
  );
}

export default Findings;

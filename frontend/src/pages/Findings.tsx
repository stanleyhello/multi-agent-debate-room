import React from 'react';
import { Link } from 'react-router-dom';
import content from '../content.json';

function Findings() {
  const { findings } = content;
  const sections = [
    findings.abstract,
    findings.introduction,
    findings.methods,
    findings.results,
    findings.discussion,
    findings.references,
  ];

  return (
    <article className="app-page findings-manuscript" aria-labelledby="manuscript-title">
      <header className="manuscript-header">
        <p className="eyebrow">{findings.manuscriptType}</p>
        <h1 id="manuscript-title">{findings.headerTitle}</h1>
        <p className="manuscript-authors">{findings.authors}</p>
        <p>{findings.headerSubtitle}</p>
      </header>

      <p className="page-notice">{findings.dataNotice}</p>

      <nav className="manuscript-contents" aria-label={findings.contentsTitle}>
        <ol>
          {sections.map(section => (
            <li key={section.id}><a href={`#${section.id}`}>{section.title}</a></li>
          ))}
        </ol>
      </nav>

      <section className="page-section manuscript-abstract" aria-labelledby={findings.abstract.id}>
        <h2 id={findings.abstract.id}>{findings.abstract.title}</h2>
        <p>{findings.abstract.text}</p>
      </section>

      <section className="page-section" aria-labelledby={findings.introduction.id}>
        <h2 id={findings.introduction.id}>{findings.introduction.title}</h2>
        {findings.introduction.paragraphs.map(paragraph => <p key={paragraph}>{paragraph}</p>)}
        <h3>{findings.introduction.literatureTitle}</h3>
        {findings.introduction.literature.map(item => (
          <p key={item.referenceId}>
            {item.text} <a href={`#${item.referenceId}`}>{item.citation}</a>
          </p>
        ))}
        <h3>{findings.introduction.objectivesTitle}</h3>
        <p>{findings.introduction.objectives}</p>
        <section aria-labelledby="findings-hypotheses">
          <h3 id="findings-hypotheses">{findings.hypothesesTitle}</h3>
          <p className="page-muted">{findings.hypothesesDescription}</p>
          <ol className="manuscript-hypotheses">
            {findings.hypotheses.map(hypothesis => (
              <li key={hypothesis.title}>
                <p><strong>{hypothesis.title}.</strong> {hypothesis.assertion}</p>
                <p className="page-muted"><strong>{findings.evidenceLabel}</strong> {hypothesis.evidenceNeeded}</p>
              </li>
            ))}
          </ol>
        </section>
      </section>

      <section className="page-section" aria-labelledby={findings.methods.id}>
        <h2 id={findings.methods.id}>{findings.methods.title}</h2>
        <p className="page-muted">{findings.methods.status}</p>
        {findings.methods.subsections.map(section => (
          <div className="manuscript-subsection" key={section.title}>
            <h3>{section.title}</h3>
            {section.paragraphs.map(paragraph => <p key={paragraph}>{paragraph}</p>)}
          </div>
        ))}
      </section>

      <section className="page-section" aria-labelledby={findings.results.id}>
        <h2 id={findings.results.id}>{findings.results.title}</h2>
        <p>{findings.results.text}</p>
        <table className="manuscript-table" id="findings-metrics">
          <caption>{findings.results.tableCaption}</caption>
          <thead>
            <tr>{findings.results.columns.map(column => <th scope="col" key={column}>{column}</th>)}</tr>
          </thead>
          <tbody>
            {findings.metrics.map(metric => (
              <tr key={metric.label}>
                <th scope="row">{metric.label}</th>
                <td>{metric.value}</td>
                <td>{metric.description}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="page-muted">{findings.results.note}</p>
      </section>

      <section className="page-section" aria-labelledby={findings.discussion.id}>
        <h2 id={findings.discussion.id}>{findings.discussion.title}</h2>
        {findings.discussion.subsections.map(section => (
          <div className="manuscript-subsection" key={section.title}>
            <h3>{section.title}</h3>
            {section.paragraphs.map(paragraph => <p key={paragraph}>{paragraph}</p>)}
          </div>
        ))}
      </section>

      <section className="page-section" aria-labelledby={findings.references.id}>
        <h2 id={findings.references.id}>{findings.references.title}</h2>
        <p className="page-muted">{findings.references.description}</p>
        <ol className="manuscript-references">
          {findings.references.entries.map(reference => (
            <li id={reference.id} key={reference.id}>
              <p>{reference.authors} ({reference.year}). <a href={reference.url}>{reference.title}</a> {reference.publication}</p>
              <p className="page-muted">{reference.annotation}</p>
            </li>
          ))}
        </ol>
      </section>

      <aside className="manuscript-demo" aria-labelledby="findings-demo">
        <h2 id="findings-demo">{findings.ctaTitle}</h2>
        <p>{findings.ctaSubtitle}</p>
        <Link className="page-button" to="/debate-room">{findings.ctaButton}</Link>
      </aside>
    </article>
  );
}

export default Findings;

import React from 'react';
import content from '../content.json';

function About() {
  const { about } = content;

  return (
    <div className="app-page">
      <header>
        <h1>{about.headerTitle}</h1>
        <p>{about.headerSubtitle}</p>
      </header>

      <section className="page-section">
        <h2>{about.storyTitle}</h2>
        <p>{about.storyParagraph1}</p>
        <p>{about.storyParagraph2}</p>
        <article className="page-callout">
          <h3>{about.photoTitle}</h3>
          <p className="page-muted">{about.photoSubtitle}</p>
        </article>
      </section>

      <section className="page-section">
        <h2>{about.missionValuesTitle}</h2>
        <article>
          <h3>{about.missionTitle}</h3>
          <p>{about.missionText}</p>
        </article>
        <article>
          <h3>{about.valuesTitle}</h3>
          <ul>
            {about.valuesList.map((value, index) => (
              <li key={`${value.label}-${index}`}><strong>{value.label}:</strong> {value.text}</li>
            ))}
          </ul>
        </article>
      </section>

      <section className="page-section">
        <h2>{about.teamTitle}</h2>
        <p className="page-muted">{about.teamSubtitle}</p>
        {about.team.map((member, index) => (
          <article key={`${member.name}-${index}`}>
            <div className="page-card-heading">
              <span className="page-badge">{member.initials}</span>
              <h3>{member.name}</h3>
            </div>
            <p className="page-muted">{member.role}</p>
            <p>{member.text}</p>
          </article>
        ))}
      </section>
    </div>
  );
}

export default About;

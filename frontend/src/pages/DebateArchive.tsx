import React from 'react';
import content from '../content.json';

function DebateArchive() {
  const { debateArchive } = content;

  return (
    <div className="app-page debate-archive">
      <header>
        <h1>{debateArchive.title}</h1>
      </header>

      <section className="page-section" aria-labelledby="archive-section-title">
        <h2 id="archive-section-title">{debateArchive.sectionTitle}</h2>
        <p id="archive-instructions" className="page-notice archive-instructions">
          {debateArchive.instructions}
        </p>

        <ul className="archive-list" role="list" aria-labelledby="archive-section-title">
          {debateArchive.samples.map(debate => (
            <li className="archive-row" key={debate.name}>
              <div className="archive-summary">
                {debate.name}, <time dateTime={debate.date}>{debate.date}</time>
              </div>
              <button
                type="button"
                className="page-button archive-action"
                disabled
                aria-label={`${debateArchive.updateLabel} ${debate.name}`}
                aria-describedby="archive-instructions"
              >
                {debateArchive.updateLabel}
              </button>
              <button
                type="button"
                className="page-button archive-action"
                disabled
                aria-label={`${debateArchive.deleteLabel} ${debate.name}`}
                aria-describedby="archive-instructions"
              >
                {debateArchive.deleteLabel}
              </button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

export default DebateArchive;

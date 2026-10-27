import React from 'react';
import { Link, useNavigate } from 'react-router-dom';
import DebateForm from '../../components/DebateForm';
import { useEnhancedDebate } from '../../components/EnhancedDebateLayout';
import content from '../../content.json';

export default function DebateConfiguration() {
  const { configuration, setConfiguration, debate } = useEnhancedDebate();
  const navigate = useNavigate();
  const copy = content.enhancedDebate.configuration;

  function startDebate() {
    if (debate.running) return;
    void debate.start(configuration);
    navigate('/enhanced-debate/room');
  }

  return (
    <>
      <header>
        <p className="eyebrow">{content.nav.enhancedDebate}</p>
        <h1>{copy.title}</h1>
        <p>{copy.description}</p>
      </header>
      <article className="page-callout">
        <h2>{copy.noticeTitle}</h2>
        <p>{copy.notice}</p>
      </article>
      {debate.running && (
        <p role="status">
          A debate is already running. <Link to="/enhanced-debate/room">Return to the live debate.</Link>
        </p>
      )}
      <DebateForm configuration={configuration} onChange={setConfiguration} onStart={startDebate}
        running={debate.running} submitLabel="Start Debate" />
    </>
  );
}

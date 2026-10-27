import React from 'react';
import { Link, Navigate } from 'react-router-dom';
import { useEnhancedDebate } from '../../components/EnhancedDebateLayout';
import DebateTranscript from '../../components/DebateTranscript';
import { countWords } from '../../debate';
import content from '../../content.json';

export default function DebateAnalysis() {
  const { debate, canAnalyze } = useEnhancedDebate();
  const copy = content.enhancedDebate.analysis;
  if (!debate.configuration) return <Navigate to="/enhanced-debate/configuration" replace />;
  if (!canAnalyze) return <Navigate to="/enhanced-debate/room" replace />;

  const words = debate.messages.reduce((total, message) => total + countWords(message.content), 0);
  const reported = debate.messages.map(message => message.usage?.total_tokens)
    .filter((tokens): tokens is number => tokens !== undefined);
  const allTokensReported = reported.length === debate.messages.length;
  const totalTokens = reported.reduce((total, tokens) => total + tokens, 0);

  return (
    <>
      <header>
        <p className="eyebrow">{content.nav.enhancedDebate}</p>
        <h1>{copy.title}</h1>
        <p>{copy.description}</p>
      </header>
      <p className="contribution">{debate.configuration.question.trim()}</p>
      <section className="page-section" aria-label="Debate summary">
        <div className="page-stats">
          <article><h2>Completed responses</h2><p className="page-metric-value">{debate.messages.length}</p></article>
          <article><h2>Total words</h2><p className="page-metric-value">{words}</p></article>
          <article><h2>Total tokens</h2><p className="page-metric-value">{allTokensReported ? totalTokens : 'Not available'}</p></article>
        </div>
        <p className="page-muted">
          Token totals reported for {reported.length} of {debate.messages.length} responses.
          {' '}{copy.tokenNote}
        </p>
      </section>
      <p className="page-notice">{copy.limitations}</p>
      <DebateTranscript messages={debate.messages} showMetrics />
      <div className="page-actions">
        <Link className="page-button" to="/enhanced-debate/configuration">Configure Another Debate</Link>
        <Link className="page-button page-button-secondary" to="/enhanced-debate/room">Back to Debate Room</Link>
      </div>
    </>
  );
}

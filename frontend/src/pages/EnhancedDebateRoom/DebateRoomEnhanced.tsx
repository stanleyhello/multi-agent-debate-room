import React from 'react';
import { Link, Navigate } from 'react-router-dom';
import { useEnhancedDebate } from '../../components/EnhancedDebateLayout';
import DebateTranscript from '../../components/DebateTranscript';
import SaveStatusBanner from '../../components/SaveStatusBanner';
import { getModelLabel } from '../../debate';
import content from '../../content.json';

export default function DebateRoomEnhanced() {
  const { debate, canAnalyze } = useEnhancedDebate();
  const copy = content.enhancedDebate.room;
  const configuration = debate.configuration;
  if (!configuration) return <Navigate to="/enhanced-debate/configuration" replace />;

  return (
    <>
      <header>
        <p className="eyebrow">{content.nav.enhancedDebate}</p>
        <h1>{copy.title}</h1>
        <p>{copy.description}</p>
      </header>
      <article aria-label="Active debate configuration">
        <h2>{configuration.question.trim()}</h2>
        <p>Rounds: {configuration.rounds} · Word limit: {configuration.argumentWordLimit} · First speaker: {configuration.firstSpeaker}</p>
        <p className="page-muted">
          Agent A: {getModelLabel(configuration.agentAModel)}<br />
          Agent B: {getModelLabel(configuration.agentBModel)}<br />
          Judge: {getModelLabel(configuration.judgeModel)}
        </p>
      </article>
      <p role="status" aria-live="polite" className="status">{debate.status}</p>
      {debate.error && <p role="alert" className="error">{debate.error}</p>}
      {debate.phase === 'completed' && !canAnalyze && <p role="alert" className="error">{copy.noVerdict}</p>}
      <DebateTranscript messages={debate.messages} />
      {debate.phase === 'completed' && <SaveStatusBanner status={debate.saveStatus} />}
      <div className="page-actions">
        {canAnalyze && <Link className="page-button" to="/enhanced-debate/analysis">Analyze the Debate</Link>}
        <Link className="page-button page-button-secondary" to="/enhanced-debate/configuration">Back to Configuration</Link>
      </div>
    </>
  );
}

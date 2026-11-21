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

  // Mirrors the backend schedule: two agent turns per round, then one Judge turn.
  const rounds = Number(configuration.rounds);
  const agentTurns = rounds * 2;
  const totalSteps = agentTurns + 1;
  const completedSteps = Math.min(debate.messages.length, totalSteps);
  const speakers = configuration.firstSpeaker === 'Agent B' ? ['Agent B', 'Agent A'] : ['Agent A', 'Agent B'];
  const pendingStep = completedSteps < agentTurns
    ? `Round ${Math.floor(completedSteps / 2) + 1} of ${rounds} · ${speakers[completedSteps % 2]} is preparing a response`
    : completedSteps < totalSteps ? 'The judge is preparing the verdict' : 'Finalizing and saving the debate';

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
      {debate.phase === 'running' && (
        <section aria-label="Debate progress" className="debate-progress">
          <div className="debate-progress-heading">
            <span className="debate-progress-spinner" aria-hidden="true" />
            <strong>{copy.progressTitle}</strong>
            <span className="page-muted">{completedSteps} of {totalSteps} responses complete</span>
          </div>
          <progress value={completedSteps} max={totalSteps} aria-label="Responses complete"
            aria-valuetext={`${completedSteps} of ${totalSteps} responses complete`} />
          <p className="page-muted">Up next: {pendingStep}…</p>
        </section>
      )}
      {debate.phase === 'completed' && <SaveStatusBanner status={debate.saveStatus} />}
      <div className="page-actions">
        {canAnalyze && <Link className="page-button" to="/enhanced-debate/analysis">Analyze the Debate</Link>}
        <Link className="page-button page-button-secondary" to="/enhanced-debate/configuration">Back to Configuration</Link>
      </div>
    </>
  );
}

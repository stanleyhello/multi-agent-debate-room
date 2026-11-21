import React, { useLayoutEffect } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { useEnhancedDebate } from '../../components/EnhancedDebateLayout';
import DebateTranscript from '../../components/DebateTranscript';
import { countWords, DebateMessage, getModelLabel } from '../../debate';
import content from '../../content.json';

type TokenField = 'prompt_tokens' | 'completion_tokens';

function roleTokenTotal(messages: DebateMessage[], speaker: string, field: TokenField) {
  const turns = messages.filter(message => message.speaker === speaker);
  const values = turns.map(message => message.usage?.[field])
    .filter((value): value is number => value !== undefined);
  if (values.length === 0 || values.length !== turns.length) return undefined;
  return values.reduce((total, value) => total + value, 0);
}

function formatTokens(value: number | undefined) {
  return value === undefined ? 'Not available' : value.toLocaleString();
}

export default function DebateAnalysis() {
  const { debate, canAnalyze } = useEnhancedDebate();
  const copy = content.enhancedDebate.analysis;
  // Router links keep the room's scroll offset; open the analysis at the top like a new page.
  // 'instant' bypasses Bootstrap's smooth root scrolling, which would visibly scroll up from the verdict.
  useLayoutEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' });
  }, []);
  if (!debate.configuration) return <Navigate to="/enhanced-debate/configuration" replace />;
  if (!canAnalyze) return <Navigate to="/enhanced-debate/room" replace />;

  const words = debate.messages.reduce((total, message) => total + countWords(message.content), 0);
  const reported = debate.messages.map(message => message.usage?.total_tokens)
    .filter((tokens): tokens is number => tokens !== undefined);
  const allTokensReported = reported.length === debate.messages.length;
  const totalTokens = reported.reduce((total, tokens) => total + tokens, 0);
  const configuration = debate.configuration;
  const judgeContent = debate.messages.find(message => message.speaker === 'Judge')?.content ?? '';
  const verdictMatch = /^[^\p{L}\p{N}_]*verdict[^\p{L}\p{N}_]*(agent\s*a|agent\s*b|tie)(?![\p{L}\p{N}_])/iu.exec(judgeContent);
  const verdictWord = verdictMatch?.[1].toLowerCase();
  const winner = !verdictWord || verdictWord === 'tie'
    ? undefined
    : verdictWord.endsWith('a') ? 'Agent A' : 'Agent B';
  const verdict = winner ?? (verdictMatch ? 'Tie' : 'Unparsed');
  const winningModel = winner
    ? debate.messages.find(message => message.speaker === winner)?.model
      ?? (winner === 'Agent A' ? configuration.agentAModel : configuration.agentBModel)
    : undefined;
  const firstTurn = debate.messages.find(message => message.speaker !== 'Judge');
  const judgeTurn = debate.messages.find(message => message.speaker === 'Judge');
  const firstPromptTokens = firstTurn?.usage?.prompt_tokens;
  const judgePromptTokens = judgeTurn?.usage?.prompt_tokens;
  const allModelsMatch = configuration.agentAModel === configuration.agentBModel
    && configuration.agentAModel === configuration.judgeModel;

  return (
    <>
      <header>
        <p className="eyebrow">{content.nav.enhancedDebate}</p>
        <h1>{copy.title}</h1>
        <p>{copy.description}</p>
      </header>
      <h1>Issue or Question:</h1>
      <p className="contribution">{debate.configuration.question.trim()}</p>
      <section className="page-section" aria-label="Debate summary">
        <h1>Metrics:</h1>
        <div className="page-stats">
          <article><h2>Completed responses</h2><p className="page-metric-value">{debate.messages.length}</p></article>
          <article><h2>Total words</h2><p className="page-metric-value">{words}</p></article>
          <article><h2>Total tokens</h2><p className="page-metric-value">{allTokensReported ? totalTokens : 'Not available'}</p></article>
          <article aria-label="Verdict">
            <h2>Verdict</h2>
            <p className="page-metric-value">{verdict}</p>
            {winningModel && <p className="page-muted">Winning model: {getModelLabel(winningModel)}</p>}
          </article>
          <article aria-label="Matchup">
            <h2>Matchup</h2>
            <p className="page-muted">Agent A: {getModelLabel(configuration.agentAModel)}</p>
            <p className="page-muted">Agent B: {getModelLabel(configuration.agentBModel)}</p>
            <p className="page-muted">Judge: {getModelLabel(configuration.judgeModel)}</p>
            {allModelsMatch
              ? <p className="page-muted">All three roles use the same model.</p>
              : <>
                {configuration.agentAModel === configuration.agentBModel
                  && <p className="page-muted">Both agents use the same model.</p>}
                {configuration.judgeModel === configuration.agentAModel
                  && <p className="page-muted">Judge shares Agent A&apos;s model.</p>}
                {configuration.judgeModel === configuration.agentBModel
                  && <p className="page-muted">Judge shares Agent B&apos;s model.</p>}
              </>}
          </article>
          <article aria-label="Tokens by role">
            <h2>Tokens by role</h2>
            {['Agent A', 'Agent B', 'Judge'].map(speaker => (
              <p className="page-muted" key={speaker}>
                {speaker}: Prompt {formatTokens(roleTokenTotal(debate.messages, speaker, 'prompt_tokens'))}
                {' · '}Completion {formatTokens(roleTokenTotal(debate.messages, speaker, 'completion_tokens'))}
              </p>
            ))}
          </article>
          <article aria-label="Context growth">
            <h2>Context growth</h2>
            <p className="page-metric-value">
              {formatTokens(firstPromptTokens)} → {formatTokens(judgePromptTokens)}
            </p>
            <p className="page-muted">Prompt tokens, first turn → Judge</p>
            {firstPromptTokens !== undefined && judgePromptTokens !== undefined && (
              <p className="page-muted">
                {judgePromptTokens >= firstPromptTokens ? '+' : ''}
                {(judgePromptTokens - firstPromptTokens).toLocaleString()} tokens
              </p>
            )}
          </article>
        </div>
        <p className="page-muted">
          Token totals reported for {reported.length} of {debate.messages.length} responses.
          {' '}{copy.tokenNote}
        </p>
      </section>
      <p className="page-notice">{copy.limitations}</p>
      <h1>Transcript:</h1>
      <DebateTranscript messages={debate.messages} showMetrics />
      <div className="page-actions">
        <Link className="page-button" to="/enhanced-debate/configuration">Configure Another Debate</Link>
        <Link className="page-button page-button-secondary" to="/enhanced-debate/room">Back to Debate Room</Link>
      </div>
    </>
  );
}

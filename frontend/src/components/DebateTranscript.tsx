import React from 'react';
import ProviderLogo from '../ProviderLogo';
import { countWords, DebateMessage, getModelLabel } from '../debate';

export default function DebateTranscript({ messages, showMetrics = false }: { messages: DebateMessage[]; showMetrics?: boolean }) {
  return (
    <section aria-label="Debate transcript" className="transcript">
      {messages.map((message, index) => {
        const isJudge = message.speaker === 'Judge';
        return (
          <article key={index} className={isJudge ? 'verdict' : ''}>
            <div className="page-card-heading">
              <h2>{isJudge ? 'Judge’s Verdict' : `Round ${message.round} · ${message.speaker}`}</h2>
              <div className="page-badge">
                <ProviderLogo modelId={message.model} size={15} />
                <span>{getModelLabel(message.model)}</span>
              </div>
            </div>
            {showMetrics && (
              <p className="page-muted response-metrics">
                Words: {countWords(message.content)} · Prompt tokens: {message.usage?.prompt_tokens ?? 'Not reported'}
                {' · '}Completion tokens: {message.usage?.completion_tokens ?? 'Not reported'}
                {' · '}Total tokens: {message.usage?.total_tokens ?? 'Not reported'}
              </p>
            )}
            <p className="contribution">{message.content}</p>
          </article>
        );
      })}
    </section>
  );
}

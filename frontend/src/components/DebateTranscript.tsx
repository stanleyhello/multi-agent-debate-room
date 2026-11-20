/**
 * Generative AI Code Citation
 * This code was generated with the help of Claude Code.
 * This transcript (available in docs/genai_prompts/ne-collaborationroom-bugfixes.md)
 * documents the GenAI interaction that led to my code.
 */

import React from 'react';
import ProviderLogo from '../ProviderLogo';
import { countWords, DebateMessage, getModelLabel } from '../debate';

// judgeTitle lets pages without a verdict (the collaboration room) relabel the final judge card.
export default function DebateTranscript({ messages, showMetrics = false, judgeTitle = 'Judge’s Verdict' }: { messages: DebateMessage[]; showMetrics?: boolean; judgeTitle?: string }) {
  return (
    <section aria-label="Debate transcript" className="transcript">
      {messages.map((message, index) => {
        const isJudge = message.speaker === 'Judge';
        return (
          <article key={index} className={isJudge ? 'verdict' : ''}>
            <div className="page-card-heading">
              <h2>{isJudge ? judgeTitle : `Round ${message.round} · ${message.speaker}`}</h2>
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

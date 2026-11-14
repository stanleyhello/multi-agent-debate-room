/**
 * Generative AI Code Citation
 * This code was generated with the help of Claude Code.  
 * This transcript (availabile in docs/genai_prompts/task_101_claude_prompts.md) 
 * documents the GenAI interaction that led to my code. * 
 */

import React from 'react';

const CONFETTI_COLORS = ['#2e7d32', '#f2b705', '#263e64', '#e8590c', '#7189ac', '#28a745'];

export default function SaveStatusBanner({ status }: { status: 'saved' | 'failed' | null }) {
  if (!status) return null;
  const saved = status === 'saved';
  return (
    <div role="status" className={`save-banner ${saved ? 'save-banner-success' : 'save-banner-failure'}`}>
      <svg className="save-banner-icon" viewBox="0 0 52 52" aria-hidden="true">
        <circle className="save-banner-circle" cx="26" cy="26" r="23" fill="none" strokeWidth="3" />
        {saved
          ? <path className="save-banner-mark" d="M15 27 l8 8 l15 -16" fill="none" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round" />
          : <path className="save-banner-mark" d="M17 17 L35 35 M35 17 L17 35" fill="none" strokeWidth="3.5" strokeLinecap="round" />}
      </svg>
      {saved && (
        <span className="save-confetti" aria-hidden="true">
          {CONFETTI_COLORS.concat(CONFETTI_COLORS).map((color, i) => (
            <span key={i} style={{ '--angle': `${i * 30}deg`, background: color } as React.CSSProperties} />
          ))}
        </span>
      )}
      <span>{saved ? 'Nice, your debate was saved.' : 'Oops, something went wrong - this run was not saved.'}</span>
    </div>
  );
}

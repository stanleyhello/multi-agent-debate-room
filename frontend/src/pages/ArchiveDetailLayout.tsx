import React, { useEffect, useState, type ReactNode } from 'react';
import { Link, useLocation } from 'react-router-dom';
import content from '../content.json';
import ProviderLogo from '../ProviderLogo';
import { getModelLabel } from '../debate';

// Unknown formats fall back to their raw name, so a new format is still labeled before anyone adds a translation.
export const formatLabel = (format: string, t: typeof content.debateArchive) =>
  (t.formats as Record<string, string>)[format] ?? format;

export function archiveStatusBadge(status?: string) {
  const t = content.debateArchive;
  if (status === 'running') return t.running;
  if (status === 'failed') return t.failed;
}

function ArchiveFormatBadges({ format, badge }: { format: string; badge?: string }) {
  return (
    <div className="archive-format-badges">
      <span className={`page-badge archive-format archive-format-${format}`}>{formatLabel(format, content.debateArchive)}</span>
      {badge && <span className="page-badge">{badge}</span>}
    </div>
  );
}

export function ArchiveCardHeading({ title, format, badge }: { title: string; format: string; badge?: string }) {
  return (
    <div className="archive-top">
      <div className="archive-question">{title}</div>
      <ArchiveFormatBadges format={format} badge={badge} />
    </div>
  );
}

export type Participant = { label: string; model: string | null; provider: string | null; assigned_side: string | null };

// ProviderLogo matches on model-id substrings and falls back to OpenAI, so map known providers
// to a matching key and render nothing for anything else.
const LOGO_KEYS: Record<string, string> = { anthropic: 'claude', google: 'gemini', gemini: 'gemini', openai: 'openai' };

function PromptToggle({ prompt, t }: { prompt?: string | null; t: typeof content.debateArchive }) {
  const [open, setOpen] = useState(false);
  if (!prompt) return null;
  return (
    <div className="archive-prompt">
      <button type="button" className="archive-prompt-toggle" aria-expanded={open} onClick={() => setOpen(o => !o)}>
        {open ? t.hidePrompt : t.showPrompt}
      </button>
      {open && <p className="contribution archive-prompt-text">{prompt}</p>}
    </div>
  );
}

export function archiveParticipantTone(label?: string) {
  return label === 'Agent A' ? ' archive-participant-a' : label === 'Agent B' ? ' archive-participant-b' : '';
}

export function ArchiveParticipant({ p, winner, t, prompt, order, exactModel = false }: {
  p: Participant; winner?: boolean; t: typeof content.debateArchive; prompt?: string | null;
  order?: string; exactModel?: boolean;
}) {
  const key = LOGO_KEYS[(p.provider ?? '').toLowerCase()];
  const tone = archiveParticipantTone(p.label);
  const side = p.assigned_side;
  const sideText = side?.toLowerCase() === 'for' ? t.for : side?.toLowerCase() === 'against' ? t.against : side;
  return (
    <div className={`archive-participant${tone}${winner ? ' archive-winner' : ''}`}>
      <div className="archive-label">
        {p.label}
        {winner && <span className="page-badge">{t.winner}</span>}
      </div>
      <div className="archive-model">
        {key && <ProviderLogo modelId={key} size={14} />}
        {(exactModel ? p.model : getModelLabel(p.model ?? undefined)) ?? p.label}
      </div>
      {(sideText || order) && <div className="archive-side">{[sideText, order].filter(Boolean).join(' · ')}</div>}
      <PromptToggle prompt={prompt} t={t} />
    </div>
  );
}

export function ArchiveJudge({ label, model, prompt, exactModel = false }: {
  label: string; model: string | null; prompt?: string | null; exactModel?: boolean;
}) {
  return (
    <div className="archive-judge">
      <div className="archive-label">{label}</div>
      <div className="archive-model">
        {model && <ProviderLogo modelId={model} size={14} />}
        {(exactModel ? model : getModelLabel(model ?? undefined)) ?? '—'}
      </div>
      <PromptToggle prompt={prompt} t={content.debateArchive} />
    </div>
  );
}

export function ArchiveDate({ date }: { date: string | null }) {
  if (!date) return null;
  return (
    <time dateTime={date}>
      {new Date(date).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}
    </time>
  );
}

export function ArchiveStatTile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <article>
      <div className="page-muted">{label}</div>
      <div className="page-metric-value">{value}</div>
      {sub && <div className="page-muted">{sub}</div>}
    </article>
  );
}

export function ArchiveDetailPage({ format, badge, backTo = '/debate-archive', children }: {
  format?: string; badge?: string; backTo?: string; children: ReactNode;
}) {
  const t = content.debateArchive;
  const { pathname } = useLocation();
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  return (
    <div className="app-page debate-archive archive-detail">
      <div className="archive-detail-bar">
        <Link to={backTo}>‹ {t.back}</Link>
        {format && <ArchiveFormatBadges format={format} badge={badge} />}
      </div>
      {children}
    </div>
  );
}

export function ArchiveDetailHeading({ title, date, count, status }: {
  title: string; date: string | null; count: string; status: string;
}) {
  return (
    <header>
      <h1>{title}</h1>
      <div className="archive-meta">
        <ArchiveDate date={date} />
        <span>{count}</span>
        <span className="archive-status">{status}</span>
      </div>
    </header>
  );
}

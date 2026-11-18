/**
 * Generative AI Code Citation
 * This code was generated with the help of Claude Code.
 * This transcript (available in docs/genai_prompts/ne-collaborationroom-saving.md)
 * documents the GenAI interaction that led to my code.
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import content from '../content.json';
import ProviderLogo from '../ProviderLogo';
import { getModelLabel } from '../debate';
import { apiUrl } from '../useDebate';

const PAGE_SIZE = 20;

// Tabs filter by debate_run.format; add a format here (and in content.json) to get a new tab.
const TAB_FORMATS = ['debate_room', 'collaboration_room'];
// Unknown formats fall back to their raw name, so a new format is still labeled before anyone adds a translation.
const formatLabel = (format: string, t: typeof content.debateArchive) =>
  (t.formats as Record<string, string>)[format] ?? format;

type Participant = { label: string; model: string | null; provider: string | null; assigned_side: string | null };
type DebateListItem = {
  run_id: number;
  question_text: string;
  status: string;
  started_at: string | null;
  round_count: number;
  source: 'app' | 'research';
  format: string;
  participants: Participant[];
  winner: string | null;
};
type Message = {
  round_number: number;
  sequence_number: number;
  message_type: string;
  speaker: string | null;
  content: string | null;
  model: string | null;
  system_prompt: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  latency_ms: number | null;
  cost_usd: number | null;
};
type Judgment = {
  winner: string | null;
  reasoning: string | null;
  judge_model: string | null;
  position_order: string | null;
  confidence: number | null;
  judge_prompt: string | null;
};
type DebateDetail = Omit<DebateListItem, 'winner'> & {
  completed_at: string | null;
  messages: Message[];
  judgment: Judgment | null;
};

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

function Participant({ p, winner, t, prompt, order }: { p: Participant; winner: boolean; t: typeof content.debateArchive; prompt?: string | null; order?: string }) {
  const key = LOGO_KEYS[(p.provider ?? '').toLowerCase()];
  const tone = p.label === 'Agent A' ? ' archive-participant-a' : p.label === 'Agent B' ? ' archive-participant-b' : '';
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
        {getModelLabel(p.model ?? undefined) ?? p.label}
      </div>
      {(sideText || order) && <div className="archive-side">{[sideText, order].filter(Boolean).join(' · ')}</div>}
      <PromptToggle prompt={prompt} t={t} />
    </div>
  );
}

const isCollab = (d: { format: string }) => d.format === 'collaboration_room';
// Collaboration agents work together, so the debate-only For/Against label would be wrong.
const noSide = (d: { format: string }, p: Participant): Participant => (isCollab(d) ? { ...p, assigned_side: null } : p);

function outcome(d: DebateListItem, t: typeof content.debateArchive) {
  if (d.winner) return `${d.winner} ${t.won}`;
  return d.status === 'completed' ? t.tie : t.noVerdict;
}

function DebateArchive() {
  const t = content.debateArchive;
  const [items, setItems] = useState<DebateListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [format, setFormat] = useState('');
  const abortRef = useRef<AbortController | null>(null);

  const load = useCallback(async (offset: number, format: string) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(false);
    try {
      const res = await fetch(`${apiUrl}/debates?limit=${PAGE_SIZE}&offset=${offset}${format ? `&format=${format}` : ''}`, { signal: controller.signal });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const page: DebateListItem[] = await res.json();
      setItems(prev => (offset === 0 ? page : [...prev, ...page]));
      setHasMore(page.length >= PAGE_SIZE);
      setLoading(false);
    } catch (e) {
      if (controller.signal.aborted) return;
      setError(true);
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // Drop the previous tab's rows so a failed first request can't be retried at a stale offset.
    setItems([]);
    setHasMore(false);
    load(0, format); // refetch from the first page whenever the tab changes
    return () => abortRef.current?.abort();
  }, [load, format]);

  return (
    <div className="app-page debate-archive">
      <header>
        <h1>{t.title}</h1>
      </header>

      <section className="page-section" aria-labelledby="archive-section-title">
        <h2 id="archive-section-title">{t.sectionTitle}</h2>

        <div className="archive-tabs" role="tablist">
          {['', ...TAB_FORMATS].map(f => (
            <button key={f} type="button" role="tab" aria-selected={format === f}
              className={`page-button${format === f ? '' : ' page-button-secondary'}`} onClick={() => setFormat(f)}>
              {f ? formatLabel(f, t) : t.all}
            </button>
          ))}
        </div>

        {items.length > 0 && (
          <ul className="archive-list" role="list" aria-labelledby="archive-section-title">
            {items.map(d => (
              <li key={d.run_id}>
                <Link className="archive-row" to={`/debate-archive/${d.run_id}`}>
                  <div className="archive-top">
                    <div className="archive-question">{d.question_text}</div>
                    <span className={`page-badge archive-format archive-format-${d.format}`}>{formatLabel(d.format, t)}</span>
                    {(d.status === 'running' || d.status === 'failed') && (
                      <span className="page-badge">{d.status === 'running' ? t.running : t.failed}</span>
                    )}
                  </div>
                  {d.participants.length > 0 && (
                    <div className="archive-participants">
                      {d.participants.map((p, i) => (
                        <Participant key={i} p={noSide(d, p)} winner={d.winner !== null && p.label === d.winner} t={t} />
                      ))}
                    </div>
                  )}
                  <div className="archive-meta">
                    {!isCollab(d) && <span>{outcome(d, t)}</span>}  {/* no winner or tie in a collaboration */}
                    <span>{d.round_count} {d.round_count === 1 ? t.round : t.rounds}</span>
                    {d.started_at && (
                      <time dateTime={d.started_at}>
                        {new Date(d.started_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}
                      </time>
                    )}
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}

        {loading && <p className="status" role="status">{t.loading}</p>}
        {!loading && !error && items.length === 0 && <p className="page-notice">{t.empty}</p>}
        {error && (
          <div>
            <p className="error" role="alert">{t.error}</p>
            <button type="button" className="page-button" onClick={() => load(items.length, format)}>{t.retry}</button>
          </div>
        )}
        {!loading && !error && hasMore && (
          <button type="button" className="page-button archive-more" onClick={() => load(items.length, format)}>{t.loadMore}</button>
        )}
      </section>
    </div>
  );
}

const fmtTokens = (n: number | null) => (n === null ? '—' : n.toLocaleString());
const fmtCost = (n: number | null) => (n === null ? '—' : `$${n.toFixed(4)}`);
const fmtSeconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

function messageTokens(m: Message) {
  return m.input_tokens === null && m.output_tokens === null ? null : (m.input_tokens ?? 0) + (m.output_tokens ?? 0);
}

// Sums tokens and cost, keeping null (shown as "—") when no message reported the value.
function totals(ms: Message[]) {
  const tokens = ms.map(messageTokens).filter((n): n is number => n !== null);
  const costs = ms.map(m => m.cost_usd).filter((n): n is number => n !== null);
  return {
    tokens: tokens.length ? tokens.reduce((a, b) => a + b, 0) : null,
    cost: costs.length ? costs.reduce((a, b) => a + b, 0) : null,
  };
}

function duration(start: string | null, end: string | null) {
  if (!start || !end) return null;
  const s = Math.round((new Date(end).getTime() - new Date(start).getTime()) / 1000);
  if (Number.isNaN(s) || s < 0) return null;
  return s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}

function StatTile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <article>
      <div className="page-muted">{label}</div>
      <div className="page-metric-value">{value}</div>
      {sub && <div className="page-muted">{sub}</div>}
    </article>
  );
}

function DetailBody({ d, t }: { d: DebateDetail; t: typeof content.debateArchive }) {
  const j = d.judgment;
  const collab = isCollab(d);
  const judgeLabel = collab ? t.summary : t.judge; // a collaboration is summarized, not judged
  const promptFor = (label: string) => d.messages.find(m => m.speaker === label && m.system_prompt)?.system_prompt ?? null;
  const all = totals(d.messages);
  const rounds: Message[][] = [];
  d.messages.forEach(m => {
    const last = rounds[rounds.length - 1];
    if (last && last[0].round_number === m.round_number) last.push(m);
    else rounds.push([m]);
  });
  const verdictTitle = !j ? t.verdict : j.winner ? `${j.winner} ${t.wonCap}` : d.status === 'completed' ? t.tie : t.noVerdict;
  const verdictTone = j?.winner === 'Agent A' ? ' archive-verdict-a' : j?.winner === 'Agent B' ? ' archive-verdict-b' : '';
  const noJudgment = d.status === 'running' ? t.inProgress : d.status === 'failed' ? t.failedNoVerdict : t.noVerdict;

  return (
    <>
      {(d.participants.length > 0 || j) && (
        <div className="archive-participants">
          {d.participants.map((p, i) => (
            <Participant key={i} p={noSide(d, p)} winner={!!j?.winner && p.label === j.winner} t={t} prompt={promptFor(p.label)} order={i === 0 ? t.spokeFirst : i === 1 ? t.spokeSecond : undefined} />
          ))}
          {j && (
            <div className="archive-judge">
              <div className="archive-label">{judgeLabel}</div>
              <div className="archive-model">
                {j.judge_model && <ProviderLogo modelId={j.judge_model} size={14} />}
                {j.judge_model ? getModelLabel(j.judge_model) : '—'}
              </div>
              <PromptToggle prompt={j.judge_prompt} t={t} />
            </div>
          )}
        </div>
      )}

      <div className="page-stats archive-stats">
        {d.participants.map((p, i) => {
          const s = totals(d.messages.filter(m => m.speaker === p.label));
          return <StatTile key={i} label={`${p.label} ${t.tokens}`} value={fmtTokens(s.tokens)} sub={fmtCost(s.cost)} />;
        })}
        <StatTile label={t.totalTokens} value={fmtTokens(all.tokens)} sub={fmtCost(all.cost)} />
        <StatTile label={t.duration} value={duration(d.started_at, d.completed_at) ?? '—'} />
        {j?.confidence != null && (
          <StatTile label={t.confidence} value={j.confidence.toLocaleString(undefined, { maximumFractionDigits: 2 })} />
        )}
      </div>

      <section className="page-section" aria-labelledby="archive-transcript-title">
        <div className="archive-transcript-head">
          <h2 id="archive-transcript-title">{t.transcript}</h2>
          <span className="page-muted">{d.messages.length} {d.messages.length === 1 ? t.message : t.messages}</span>
        </div>
        {rounds.length === 0 && <p className="page-muted">{t.noMessages}</p>}
        {rounds.map(round => (
          <div key={round[0].round_number} className="archive-round">
            <h3 className="archive-round-title">{t.roundLabel} {round[0].round_number} · {round[0].message_type}</h3>
            {round.map(m => {
              const tone = m.speaker === 'Agent A' ? ' archive-participant-a' : m.speaker === 'Agent B' ? ' archive-participant-b' : '';
              const tokens = messageTokens(m);
              const meta = [
                tokens !== null ? `${tokens.toLocaleString()} ${t.tokens}` : null,
                m.latency_ms !== null ? fmtSeconds(m.latency_ms) : null,
                m.cost_usd !== null ? fmtCost(m.cost_usd) : null,
              ].filter((x): x is string => x !== null);
              return (
                <article key={m.sequence_number} className={`archive-participant archive-message${tone}`}>
                  <div className="archive-message-head">
                    <span className="archive-label">{m.speaker}</span>
                    {m.model && (
                      <div className="page-badge">
                        <ProviderLogo modelId={m.model} size={15} />
                        <span>{getModelLabel(m.model)}</span>
                      </div>
                    )}
                  </div>
                  <p className="contribution">{m.content}</p>
                  {meta.length > 0 && <div className="archive-meta">{meta.map(x => <span key={x}>{x}</span>)}</div>}
                </article>
              );
            })}
          </div>
        ))}
      </section>

      <article className={`verdict archive-verdict${verdictTone}`}>
        {j && (
          <div className="archive-verdict-judge">
            <span className="archive-label">{judgeLabel}</span>
            {j.judge_model && (
              <div className="page-badge">
                <ProviderLogo modelId={j.judge_model} size={15} />
                <span>{getModelLabel(j.judge_model)}</span>
              </div>
            )}
          </div>
        )}
        {!collab && ( // the Summary label above already titles this block
          <div className="archive-verdict-head">
            <h2>{verdictTitle}</h2>
          </div>
        )}
        <div className="archive-verdict-body">
          {j?.reasoning ? (
            <>
              <p className="page-muted">{collab ? t.summaryIntro : t.reasoningIntro}</p>
              <p className="contribution">{j.reasoning}</p>
            </>
          ) : (
            <p className="page-muted">{j ? t.noVerdict : noJudgment}</p>
          )}
        </div>
      </article>
    </>
  );
}

export function DebateArchiveDetail() {
  const t = content.debateArchive;
  const { runId } = useParams();
  const [data, setData] = useState<DebateDetail | null>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'notfound' | 'error'>('loading');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setState('loading');
    (async () => {
      try {
        const res = await fetch(`${apiUrl}/debates/${encodeURIComponent(runId ?? '')}`, { signal: controller.signal });
        if (res.status === 404 || res.status === 422) {
          setState('notfound');
          return;
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        setData(await res.json());
        setState('ready');
      } catch {
        if (!controller.signal.aborted) setState('error');
      }
    })();
    return () => controller.abort();
  }, [runId, attempt]);

  const d = state === 'ready' ? data : null;

  return (
    <div className="app-page debate-archive archive-detail">
      <div className="archive-detail-bar">
        <Link to="/debate-archive">‹ {t.back}</Link>
        {d && (
          <div className="archive-detail-badges">
            <span className={`page-badge archive-format archive-format-${d.format}`}>{formatLabel(d.format, t)}</span>
            {(d.status === 'running' || d.status === 'failed') && (
              <span className="page-badge">{d.status === 'running' ? t.running : t.failed}</span>
            )}
          </div>
        )}
      </div>

      {state === 'loading' && <p className="status" role="status">{t.detailLoading}</p>}
      {state === 'notfound' && <p className="page-notice">{t.notFound}</p>}
      {state === 'error' && (
        <div>
          <p className="error" role="alert">{t.detailError}</p>
          <button type="button" className="page-button" onClick={() => setAttempt(n => n + 1)}>{t.retry}</button>
        </div>
      )}
      {d && (
        <>
          <header>
            <h1>{d.question_text}</h1>
            <div className="archive-meta">
              {d.started_at && (
                <time dateTime={d.started_at}>
                  {new Date(d.started_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}
                </time>
              )}
              <span>{d.round_count} {d.round_count === 1 ? t.round : t.rounds}</span>
              <span className="archive-status">{d.status}</span>
            </div>
          </header>
          <DetailBody d={d} t={t} />
        </>
      )}
    </div>
  );
}

export default DebateArchive;

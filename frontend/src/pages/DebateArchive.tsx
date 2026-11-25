/**
 * Generative AI Code Citation
 * This code was generated with the help of Claude Code.
 * This transcript (available in docs/genai_prompts/ne-collaborationroom-saving.md)
 * documents the GenAI interaction that led to my code.
 */

import React, { useEffect, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import content from '../content.json';
import ProviderLogo from '../ProviderLogo';
import { getModelLabel } from '../debate';
import { apiUrl } from '../useDebate';
import { ArchiveCardHeading, ArchiveDate, ArchiveDetailHeading, ArchiveDetailPage, ArchiveJudge,
  ArchiveParticipant, ArchiveStatTile, archiveParticipantTone, archiveStatusBadge, formatLabel, type Participant } from './ArchiveDetailLayout';
import { archiveRequest, evaluationStatusLabel, loadEvaluationCards, type EvaluationCard, type EvaluationFormat } from './archiveEvaluations';

const PAGE_SIZE = 20;

const TAB_FORMATS = ['', 'debate_room', 'collaboration_room', 'mmlu', 'forecasting'] as const;
type ArchiveFormat = typeof TAB_FORMATS[number];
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

const isCollab = (d: { format: string }) => d.format === 'collaboration_room';
// Collaboration agents work together, so the debate-only For/Against label would be wrong.
const noSide = (d: { format: string }, p: Participant): Participant => (isCollab(d) ? { ...p, assigned_side: null } : p);

function outcome(d: DebateListItem, t: typeof content.debateArchive) {
  if (d.winner) return `${d.winner} ${t.won}`;
  return d.status === 'completed' ? t.tie : t.noVerdict;
}

function RoomRow({ d, t }: { d: DebateListItem; t: typeof content.debateArchive }) {
  return (
    <Link className="archive-row" to={`/debate-archive/${d.run_id}`}>
      <ArchiveCardHeading title={d.question_text} format={d.format} badge={archiveStatusBadge(d.status)} />
      {d.participants.length > 0 && (
        <div className="archive-participants">
          {d.participants.map((p, i) => (
            <ArchiveParticipant key={i} p={noSide(d, p)} winner={d.winner !== null && p.label === d.winner} t={t} />
          ))}
        </div>
      )}
      <div className="archive-meta">
        {!isCollab(d) && <span>{outcome(d, t)}</span>}
        <span>{d.round_count} {d.round_count === 1 ? t.round : t.rounds}</span>
        <ArchiveDate date={d.started_at} />
      </div>
    </Link>
  );
}

function EvaluationRow({ card, fromAll }: { card: EvaluationCard; fromAll: boolean }) {
  const badge = archiveStatusBadge(card.status);
  return (
    <Link className="archive-row archive-evaluation"
      to={`/debate-archive/${card.format}/${encodeURIComponent(card.id)}`} state={{ fromAll }}>
      <ArchiveCardHeading title={card.mode} format={card.format} badge={badge} />
      <div className="archive-evaluation-body">
        <div>
          {card.model && <div className="archive-evaluation-model">{card.model}</div>}
          <div className="archive-meta">
            <ArchiveDate date={card.date} />
            <span>{card.total} {card.total === 1 ? 'question' : 'questions'}</span>
            {!badge && <span className="archive-evaluation-status">{evaluationStatusLabel(card.status)}</span>}
          </div>
        </div>
        <div className="archive-evaluation-score">
          {card.status === 'completed' && <><strong>{card.score ?? '—'}</strong><span>{card.metric}</span></>}
          <span>{card.coverage}</span>
        </div>
      </div>
    </Link>
  );
}

type RoomPage = { items: DebateListItem[]; hasMore: boolean };
type EvaluationPages = Partial<Record<EvaluationFormat, EvaluationCard[]>>;
type ArchiveItem = DebateListItem | EvaluationCard;

function dateOrder(item: ArchiveItem) {
  const date = 'run_id' in item ? item.started_at : item.date;
  return (date && Date.parse(date)) || 0;
}

function ArchiveFeed({ format, t }: { format: ArchiveFormat; t: typeof content.debateArchive }) {
  const [rooms, setRooms] = useState<RoomPage>({ items: [], hasMore: true });
  const [evaluations, setEvaluations] = useState<EvaluationPages>({});
  const [size, setSize] = useState(PAGE_SIZE);
  const [loading, setLoading] = useState(true);
  const [failure, setFailure] = useState<{ size: number; sources: string[] } | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const roomTab = format === 'debate_room' || format === 'collaboration_room';
  const includeRooms = roomTab || format === '';

  async function load(nextSize: number) {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setFailure(null);
    const { signal } = controller;
    const tasks: { source: string; load: Promise<unknown> }[] = [];

    // The N newest room rows and all evaluation headers contain the N newest rows overall.
    if (includeRooms && rooms.hasMore && rooms.items.length < nextSize) {
      const path = `/debates?limit=${PAGE_SIZE}&offset=${rooms.items.length}${roomTab ? `&format=${format}` : ''}`;
      tasks.push({ source: 'rooms', load: archiveRequest<DebateListItem[]>(path, signal).then(page => {
        if (!signal.aborted) setRooms({ items: [...rooms.items, ...page], hasMore: page.length === PAGE_SIZE });
      }) });
    }
    for (const kind of ['mmlu', 'forecasting'] as const) {
      if ((format === '' || format === kind) && !evaluations[kind]) {
        tasks.push({ source: formatLabel(kind, t), load: loadEvaluationCards(kind, signal).then(cards => {
          if (!signal.aborted) setEvaluations(prev => ({ ...prev, [kind]: cards }));
        }) });
      }
    }
    const sources = (await Promise.all(tasks.map(async ({ source, load }) => {
      try {
        await load;
        return null;
      } catch {
        return source;
      }
    }))).filter(Boolean);
    if (signal.aborted) return;
    if (sources.length) setFailure({ size: nextSize, sources });
    else setSize(nextSize);
    setLoading(false);
  }

  useEffect(() => {
    void load(PAGE_SIZE);
    return () => abortRef.current?.abort();
  }, []); // The feed remounts when the selected format changes.

  const all: ArchiveItem[] = [...rooms.items, ...(evaluations.mmlu ?? []), ...(evaluations.forecasting ?? [])];
  const items = (roomTab ? all : all.sort((a, b) => dateOrder(b) - dateOrder(a))).slice(0, size);
  const hasMore = all.length > size || (includeRooms && rooms.hasMore);

  return (
    <>
      {items.length > 0 && (
        <ul className="archive-list" role="list" aria-labelledby="archive-section-title">
          {items.map(item => 'run_id' in item
            ? <li key={`room-${item.run_id}`}><RoomRow d={item} t={t} /></li>
            : <li key={`${item.format}-${item.id}`}><EvaluationRow card={item} fromAll={format === ''} /></li>)}
        </ul>
      )}
      {loading && <p className="status" role="status">{t.loading}</p>}
      {!loading && !failure && items.length === 0 && <p className="page-notice">{t.empty}</p>}
      {failure && (
        <div>
          <p className="error" role="alert">Could not load {failure.sources.join(' and ')}.</p>
          <button type="button" className="page-button" onClick={() => load(failure.size)}>{t.retry}</button>
        </div>
      )}
      {!loading && !failure && hasMore && (
        <button type="button" className="page-button archive-more" onClick={() => load(size + PAGE_SIZE)}>{t.loadMore}</button>
      )}
    </>
  );
}

function DebateArchive() {
  const t = content.debateArchive;
  const [params, setParams] = useSearchParams();
  const format = TAB_FORMATS.find(tab => tab === params.get('tab')) ?? '';
  return (
    <div className="app-page debate-archive">
      <header>
        <h1>{t.title}</h1>
      </header>
      <section className="page-section" aria-labelledby="archive-section-title">
        <h2 id="archive-section-title">{t.sectionTitle}</h2>
        <div className="archive-tabs" role="tablist" aria-label="Archive formats">
          {TAB_FORMATS.map(tab => (
            <button key={tab} type="button" role="tab" aria-selected={format === tab}
              className={`page-button${format === tab ? '' : ' page-button-secondary'}`} onClick={() => {
                if (tab === format) return;
                const next = new URLSearchParams(params);
                if (tab) next.set('tab', tab);
                else next.delete('tab');
                setParams(next, { replace: true });
              }}>
              {tab ? formatLabel(tab, t) : t.all}
            </button>
          ))}
        </div>
        <ArchiveFeed key={format} format={format} t={t} />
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
            <ArchiveParticipant key={i} p={noSide(d, p)} winner={!!j?.winner && p.label === j.winner} t={t} prompt={promptFor(p.label)} order={i === 0 ? t.spokeFirst : i === 1 ? t.spokeSecond : undefined} />
          ))}
          {j && <ArchiveJudge label={judgeLabel} model={j.judge_model} prompt={j.judge_prompt} />}
        </div>
      )}

      <div className="page-stats archive-stats">
        {d.participants.map((p, i) => {
          const s = totals(d.messages.filter(m => m.speaker === p.label));
          return <ArchiveStatTile key={i} label={`${p.label} ${t.tokens}`} value={fmtTokens(s.tokens)} sub={fmtCost(s.cost)} />;
        })}
        <ArchiveStatTile label={t.totalTokens} value={fmtTokens(all.tokens)} sub={fmtCost(all.cost)} />
        <ArchiveStatTile label={t.duration} value={duration(d.started_at, d.completed_at) ?? '—'} />
        {j?.confidence != null && (
          <ArchiveStatTile label={t.confidence} value={j.confidence.toLocaleString(undefined, { maximumFractionDigits: 2 })} />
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
              const tone = archiveParticipantTone(m.speaker);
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
    <ArchiveDetailPage format={d?.format} badge={archiveStatusBadge(d?.status)}>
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
          <ArchiveDetailHeading title={d.question_text} date={d.started_at}
            count={`${d.round_count} ${d.round_count === 1 ? t.round : t.rounds}`} status={d.status} />
          <DetailBody d={d} t={t} />
        </>
      )}
    </ArchiveDetailPage>
  );
}

export default DebateArchive;

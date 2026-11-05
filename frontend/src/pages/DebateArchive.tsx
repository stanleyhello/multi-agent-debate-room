import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import content from '../content.json';
import ProviderLogo from '../ProviderLogo';
import { getModelLabel } from '../debate';
import { apiUrl } from '../useDebate';

const PAGE_SIZE = 20;

type Participant = { label: string; model: string | null; provider: string | null; assigned_side: string | null };
type DebateListItem = {
  run_id: number;
  question_text: string;
  status: string;
  started_at: string | null;
  round_count: number;
  source: 'app' | 'research';
  participants: Participant[];
  winner: string | null;
};

// ProviderLogo matches on model-id substrings and falls back to OpenAI, so map known providers
// to a matching key and render nothing for anything else.
const LOGO_KEYS: Record<string, string> = { anthropic: 'claude', google: 'gemini', gemini: 'gemini', openai: 'openai' };

function Participant({ p, winner, t }: { p: Participant; winner: boolean; t: typeof content.debateArchive }) {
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
      {sideText && <div className="archive-side">{sideText}</div>}
    </div>
  );
}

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
  const abortRef = useRef<AbortController | null>(null);

  const load = useCallback(async (offset: number) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(false);
    try {
      const res = await fetch(`${apiUrl}/debates?limit=${PAGE_SIZE}&offset=${offset}`, { signal: controller.signal });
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
    load(0);
    return () => abortRef.current?.abort();
  }, [load]);

  return (
    <div className="app-page debate-archive">
      <header>
        <h1>{t.title}</h1>
      </header>

      <section className="page-section" aria-labelledby="archive-section-title">
        <h2 id="archive-section-title">{t.sectionTitle}</h2>

        {items.length > 0 && (
          <ul className="archive-list" role="list" aria-labelledby="archive-section-title">
            {items.map(d => (
              <li key={d.run_id}>
                <Link className="archive-row" to={`/debate-archive/${d.run_id}`}>
                  <div className="archive-top">
                    <div className="archive-question">{d.question_text}</div>
                    <span className="page-badge">{d.source === 'app' ? t.app : t.research}</span>
                    {(d.status === 'running' || d.status === 'failed') && (
                      <span className="page-badge">{d.status === 'running' ? t.running : t.failed}</span>
                    )}
                  </div>
                  {d.participants.length > 0 && (
                    <div className="archive-participants">
                      {d.participants.map((p, i) => (
                        <Participant key={i} p={p} winner={d.winner !== null && p.label === d.winner} t={t} />
                      ))}
                    </div>
                  )}
                  <div className="archive-meta">
                    <span>{outcome(d, t)}</span>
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
            <button type="button" className="page-button" onClick={() => load(items.length)}>{t.retry}</button>
          </div>
        )}
        {!loading && !error && hasMore && (
          <button type="button" className="page-button archive-more" onClick={() => load(items.length)}>{t.loadMore}</button>
        )}
      </section>
    </div>
  );
}

export function DebateArchiveDetail() {
  const t = content.debateArchive;
  return (
    <div className="app-page">
      <p className="page-notice">{t.placeholder}</p>
      <Link to="/debate-archive">{t.back}</Link>
    </div>
  );
}

export default DebateArchive;

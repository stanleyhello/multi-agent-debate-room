import React, { useEffect, useState } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import content from '../content.json';
import { ArchiveDetailHeading, ArchiveDetailPage, ArchiveJudge, ArchiveParticipant, ArchiveStatTile, archiveParticipantTone, archiveStatusBadge } from './ArchiveDetailLayout';
import { apiUrl } from '../useDebate';
import { batchPath, loadBatch, questionStatus, type ArchiveBatch, type ArchiveQuestion } from './archiveBatch';
import { ArchiveRequestError, evaluationStatusLabel, type EvaluationFormat } from './archiveEvaluations';

const QUESTIONS_PER_PAGE = 25;
const formatValue = (value: string | number | null | undefined) =>
  typeof value === 'number' ? value.toLocaleString() : value ?? '—';

function Fields({ fields }: { fields: ArchiveBatch['settings'] }) {
  const visible = fields?.filter(([, value]) => value != null && value !== '');
  if (!visible?.length) return null;
  return (
    <dl className="archive-batch-fields">
      {visible.map(([label, value]) => (
        <div key={label}><dt>{label}</dt><dd>{formatValue(value)}</dd></div>
      ))}
    </dl>
  );
}

function Tiles({ fields }: { fields: ArchiveBatch['settings'] }) {
  return (
    <div className="page-stats archive-stats">
      {fields.filter(([, value]) => value != null && value !== '').map(([label, value]) =>
        <ArchiveStatTile key={label} label={label} value={formatValue(value)} />)}
    </div>
  );
}

function Question({ question }: { question: ArchiveQuestion }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="archive-batch-question" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>
        <span className="archive-batch-question-text">{question.text}</span>
        <span className="archive-batch-question-meta">
          {question.subject && <span>{question.subject.replace(/_/g, ' ')} · #{question.id}</span>}
          {question.result.map(([label, value]) => <span key={label}>{label} <strong>{formatValue(value)}</strong></span>)}
          <span className={`page-badge archive-result-${question.status}`}>{questionStatus[question.status]}</span>
        </span>
      </summary>
      {open && <div className="archive-batch-question-body">
        {question.options?.length > 0 && <ol type="A">{question.options.map((option, index) => <li key={index}>{option}</li>)}</ol>}
        <Fields fields={question.context} />
        {question.notes?.map((note, index) => <p key={index}>{note}</p>)}
        {question.calls?.map((call, index) => (
          <article key={index} className={`archive-participant archive-message${archiveParticipantTone(call.speaker)}`}>
            <div className="archive-message-head">
              <strong className="archive-label">{call.label}</strong>
              {call.model && <span className="page-badge">{call.model}</span>}
              {call.result && <span className="page-badge">{call.result}</span>}
            </div>
            {call.content && <p className="contribution">{call.content}</p>}
            {call.error && <p className="page-muted">{call.error}</p>}
            {(call.tokens != null || call.latency != null) && (
              <div className="archive-meta">
                {call.tokens != null && <span>{call.tokens.toLocaleString()} tokens</span>}
                {call.latency != null && <span>{(call.latency / 1000).toFixed(1)} s</span>}
              </div>
            )}
          </article>
        ))}
      </div>}
    </details>
  );
}

function Questions({ questions, format }: { questions: ArchiveQuestion[]; format: EvaluationFormat }) {
  const [status, setStatus] = useState('all');
  const [page, setPage] = useState(0);
  const filtered = status === 'all' ? questions : questions.filter(question => question.status === status);
  const first = page * QUESTIONS_PER_PAGE;
  const last = Math.min(first + QUESTIONS_PER_PAGE, filtered.length);
  const statuses = format === 'mmlu'
    ? ['correct', 'incorrect', 'invalid', 'error', 'pending'] as const
    : ['scored', 'invalid', 'error', 'pending'] as const;

  return (
    <section className="page-section archive-batch-questions" aria-labelledby="archive-questions-title">
      <div className="archive-transcript-head">
        <h2 id="archive-questions-title">Questions <span className="page-muted">({questions.length})</span></h2>
        <label>
          <span>Question status</span>
          <select value={status} onChange={event => { setStatus(event.target.value); setPage(0); }}>
            <option value="all">All questions</option>
            {statuses.map(key => <option key={key} value={key}>{questionStatus[key]}</option>)}
          </select>
        </label>
      </div>
      {filtered.length ? (
        <>
          {filtered.length > QUESTIONS_PER_PAGE && (
            <nav className="archive-batch-pagination" aria-label="Question pages">
              <button className="page-button page-button-secondary" type="button" disabled={page === 0}
                onClick={() => setPage(page - 1)}>Previous</button>
              <span aria-live="polite">{first + 1}–{last} of {filtered.length}</span>
              <button className="page-button page-button-secondary" type="button" disabled={last === filtered.length}
                onClick={() => setPage(page + 1)}>Next</button>
            </nav>
          )}
          {filtered.slice(first, last).map(question => <Question key={question.id} question={question} />)}
        </>
      ) : <p className="page-muted">No questions match this status.</p>}
    </section>
  );
}

function BatchDetailPage({ format, runId }: { format: EvaluationFormat; runId: string }) {
  const t = content.debateArchive;
  const { state } = useLocation();
  const backTo = state?.fromAll === true ? '/debate-archive' : `/debate-archive?tab=${format}`;
  const [data, setData] = useState<ArchiveBatch | null>(null);
  const [error, setError] = useState<'missing' | 'failed' | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    loadBatch(format, runId, signal).then(batch => {
      if (!signal.aborted) setData(batch);
    }).catch(error => {
      if (signal.aborted) return;
      const missing = error instanceof ArchiveRequestError && [404, 422].includes(error.status);
      setError(missing ? 'missing' : 'failed');
    });
    return () => controller.abort();
  }, [format, runId, attempt]);

  const card = data?.card;
  return (
    <ArchiveDetailPage format={format} badge={archiveStatusBadge(card?.status)} backTo={backTo}>
      {!data && !error && <p role="status" className="status">Loading saved batch…</p>}
      {error === 'missing' && <p className="page-notice">Batch not found.</p>}
      {error === 'failed' && (
        <div>
          <p role="alert" className="error">Could not load this saved batch.</p>
          <button type="button" className="page-button" onClick={() => {
            setError(null);
            setAttempt(value => value + 1);
          }}>{t.retry}</button>
        </div>
      )}
      {data && (
        <>
          <ArchiveDetailHeading title={card.mode} date={card.date}
            count={`${card.total} ${card.total === 1 ? 'question' : 'questions'}`} status={evaluationStatusLabel(card.status)} />
          <div className="archive-participants">
            {data.models.map(({ label, model }) => label === 'Judge'
              ? <ArchiveJudge key={label} label={label} model={model} exactModel />
              : <ArchiveParticipant key={label} p={{ label, model, provider: null, assigned_side: null }} t={t} exactModel />)}
          </div>
          <Tiles fields={data.metrics} />
          <section className="archive-run-settings" aria-labelledby="archive-run-settings-title">
            <div className="archive-transcript-head">
              <h2 id="archive-run-settings-title">Run settings</h2>
            </div>
            <Tiles fields={data.keySettings} />
            <details className="archive-batch-settings">
              <summary className="archive-prompt-toggle">More run settings</summary>
              <Fields fields={[['Run ID', card.id], ...data.settings]} />
            </details>
          </section>
          <div className="archive-batch-actions">
            <a href={`${apiUrl}${batchPath(format, runId)}/export`} download>Download JSON</a>
            <Link to={card.evaluationHref}>Open in Evaluation</Link>
          </div>
          <Questions questions={data.questions} format={format} />
        </>
      )}
    </ArchiveDetailPage>
  );
}

export default function ArchiveBatchDetails() {
  const { format, runId } = useParams();
  if ((format !== 'mmlu' && format !== 'forecasting') || !/^[a-f0-9]{32}$/.test(runId ?? '')) {
    return <ArchiveDetailPage><p className="page-notice">Batch not found.</p></ArchiveDetailPage>;
  }
  return <BatchDetailPage key={`${format}-${runId}`} format={format} runId={runId} />;
}

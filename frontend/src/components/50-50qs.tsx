/*
File Name:   50-50qs.tsx
Feature:  Reusable component for generating debate questions

Created On:   11/10/2026
Created By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Generate boilerplate tests for the question generator component.

Modified Date:  11/12/2026
Modified By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot Fusion
Scope of Help:  Modify type DebateQuestionGeneratorProps to include new optional props.
Minor style adjustments for new props.

*/


import { Fragment, useEffect, useId, useRef, useState } from 'react';
import content from '../content.json';
import { isRecord } from '../debate';
import { apiUrl } from '../useDebate';
import { downloadQuestionSet, isQuestionSet, QuestionSet } from '../questionSets';

type DebateQuestionGeneratorProps = {
  onGenerated?: (result: QuestionSet) => void;
  onLoadingChange?: (loading: boolean) => void;
  disabled?: boolean;
};

export default function DebateQuestionGenerator({ onGenerated, onLoadingChange, disabled = false }: DebateQuestionGeneratorProps = {}) {
  const t = content.questionGenerator;
  const id = useId();
  const [prompt, setPrompt] = useState(t.defaultPrompt);
  const [category, setCategory] = useState('mixed');
  const [result, setResult] = useState<QuestionSet | null>(null);
  const [questionsOpen, setQuestionsOpen] = useState(false);
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const activeRequest = useRef<AbortController | null>(null);

  useEffect(() => { onLoadingChange?.(loading); }, [loading, onLoadingChange]);
  useEffect(() => () => {
    activeRequest.current?.abort();
    activeRequest.current = null;
  }, []);

  async function generate() {
    if (activeRequest.current || disabled) return;
    setError('');
    const controller = new AbortController();
    activeRequest.current = controller;
    setLoading(true);
    let timedOut = false;
    const timer = window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, 250_000);
    try {
      const response = await fetch(`${apiUrl}/api/components/questions/generate`, {
        method: 'POST',
        signal: controller.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ count: 50, category, prompt }),
      });
      if (!response.ok) {
        let message = `${t.requestError} (HTTP ${response.status}).`;
        try {
          const body: unknown = await response.json();
          if (isRecord(body) && typeof body.detail === 'string') message = body.detail;
        } catch {
          // Proxies may return HTML instead of the API error object.
        }
        throw new Error(message);
      }
      const data: unknown = await response.json();
      if (!isQuestionSet(data)) throw new Error(t.invalidResponse);
      if (controller.signal.aborted) return;
      setResult(data);
      setQuestionsOpen(false);
      setExpanded(new Set());
      onGenerated?.(data);
    } catch (failure) {
      if (activeRequest.current !== controller) return;
      setError(timedOut ? t.timeoutError
        : failure instanceof TypeError ? t.networkError
        : failure instanceof SyntaxError ? t.invalidResponse
        : failure instanceof Error ? failure.message : t.requestError);
    } finally {
      window.clearTimeout(timer);
      if (activeRequest.current === controller) {
        activeRequest.current = null;
        setLoading(false);
      }
    }
  }

  function download(format: 'csv' | 'json') {
    if (!result) return;
    try {
      downloadQuestionSet(result, format);
    } catch {
      setError(t.downloadError);
    }
  }

  return (
    <section className="question-generator" aria-labelledby={`${id}-title`}>
      <header>
        <h1 id={`${id}-title`}>{t.title}</h1>
        <p>{t.description}</p>
      </header>
      <p className="page-notice">{t.researchNotice}</p>
      <form onSubmit={event => { event.preventDefault(); void generate(); }}>
        <label htmlFor={`${id}-category`}>{t.category}</label>
        <select id={`${id}-category`} className="page-input" value={category}
          disabled={loading || disabled} onChange={event => setCategory(event.target.value)}>
          <option value="mixed">{t.mixed}</option>
          {t.categories.map(value => <option key={value} value={value}>{value}</option>)}
        </select>
        <label className="page-section" htmlFor={`${id}-prompt`}>{t.prompt}</label>
        <textarea id={`${id}-prompt`} value={prompt} rows={4} maxLength={4000}
          aria-describedby={`${id}-prompt-help`} disabled={loading || disabled}
          onChange={event => setPrompt(event.target.value)} />
        <p id={`${id}-prompt-help`} className="page-muted">{t.promptHelp}</p>
        <button type="submit" disabled={loading || disabled}>{result ? t.regenerate : t.generate}</button>
      </form>
      {loading && <div className="status">
        <p id={`${id}-progress-status`} role="status">{result ? t.regenerating : t.loading}</p>
        <progress className="generation-progress"
          aria-label={result ? t.regeneratingProgress : t.generatingProgress}
          aria-describedby={`${id}-progress-status`} />
      </div>}
      {error && <p role="alert" className="error">{error}</p>}
      {result && <>
        <p className="status" role="status">
          {result.questions.length} {t.generated} <time dateTime={result.generated_at}>
            {new Date(result.generated_at).toLocaleString()}
          </time> &middot; {result.model}
        </p>
        <div className="page-actions">
          <button className="page-button page-button-secondary" type="button" onClick={() => download('csv')}>{t.csv}</button>
          <button className="page-button page-button-secondary" type="button" onClick={() => download('json')}>{t.json}</button>
        </div>
        <details className="question-list" open={questionsOpen}
          onToggle={event => setQuestionsOpen(event.currentTarget.open)}>
          <summary>{t.table} ({result.questions.length})</summary>
          <div className="question-table-scroll" role="region" aria-label={t.table} tabIndex={0}>
            <table className="question-table">
              <caption>{t.table}</caption>
              <thead><tr>
                <th scope="col">#</th><th scope="col">{t.category}</th>
                <th scope="col">{t.question}</th><th scope="col">{t.details}</th>
              </tr></thead>
              <tbody>{result.questions.map(question => {
                const open = expanded.has(question.id);
                return <Fragment key={question.id}>
                  <tr>
                    <th scope="row">{question.id}</th>
                    <td>{question.category}</td><td>{question.question}</td>
                    <td><button type="button" className="page-button page-button-secondary"
                      aria-expanded={open} aria-controls={`${id}-details-${question.id}`}
                      aria-label={`${open ? t.collapse : t.expand} ${question.id}`}
                      onClick={() => setExpanded(previous => {
                        const next = new Set(previous);
                        if (open) next.delete(question.id); else next.add(question.id);
                        return next;
                      })}>{open ? t.hide : t.show}</button></td>
                  </tr>
                  <tr id={`${id}-details-${question.id}`} hidden={!open}>
                    <td colSpan={4}><dl>
                      <dt>{t.positionA}</dt><dd>{question.position_a}</dd>
                      <dt>{t.positionB}</dt><dd>{question.position_b}</dd>
                      <dt>{t.rationale}</dt><dd>{question.balance_rationale}</dd>
                    </dl></td>
                  </tr>
                </Fragment>;
              })}</tbody>
            </table>
          </div>
        </details>
      </>}
    </section>
  );
}

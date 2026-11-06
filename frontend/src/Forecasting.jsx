/** Minimal single-agent forecasting pilot; shares MMLU's layout and styles. */
import React, { useEffect, useRef, useState } from 'react';

const apiUrl = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');
const number = (value, digits = 3) => value == null ? '—' : Number(value).toFixed(digits);
const percent = value => value == null ? '—' : `${(value * 100).toFixed(1)}%`;
const runStatus = run => run.status === 'completed' && run.summary.invalid_count > 0
  ? 'Finished with invalid forecasts' : run.status;
const attemptError = attempt => attempt.metadata?.finish_reason === 'length'
  ? `Token limit reached (${attempt.usage?.completion_tokens ?? 'unknown'} output tokens, including thinking). No valid final forecast.`
  : attempt.error || attempt.exception_type || attempt.status;

async function request(path, body) {
  const response = await fetch(`${apiUrl}/forecasting${path}`, body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the pilot settings.');
  return data;
}

export default function Forecasting() {
  const [dataset, setDataset] = useState(null);
  const [overview, setOverview] = useState({ runs: [], live_execution_enabled: false });
  const [model, setModel] = useState('openrouter/openai/gpt-oss-20b');
  const [count, setCount] = useState(20);
  const [seed, setSeed] = useState(42);
  const [temperature, setTemperature] = useState(0);
  const [tokens, setTokens] = useState(4096);
  const [reasoning, setReasoning] = useState('low');
  const [run, setRun] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const selected = useRef(null);
  const modelOption = dataset?.model_options?.[model];
  const supportsReasoning = modelOption?.reasoning !== false;

  function changeModel(value) {
    setModel(value);
    const option = dataset?.model_options?.[value];
    if (option) {
      setReasoning(option.default_effort || '');
      setTokens(option.default_max_tokens);
    }
  }

  async function refresh() {
    const [info, saved] = await Promise.all([request('/dataset'), request('')]);
    setDataset(info); setOverview(saved);
  }
  useEffect(() => { refresh().catch(err => setError(err.message)); }, []);
  useEffect(() => {
    if (run?.status !== 'running') return;
    let disposed = false;
    const timer = setInterval(async () => {
      try {
        const updated = await request(`/runs/${run.id}`);
        if (disposed || selected.current !== run.id) return;
        setRun(updated);
        if (updated.status !== 'running') await refresh();
      } catch (err) { if (!disposed) setError(err.message); }
    }, 1500);
    return () => { disposed = true; clearInterval(timer); };
  }, [run?.id, run?.status]);

  async function act(action) {
    setBusy(true); setError('');
    try { await action(); } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }
  function selectRun(saved) { selected.current = saved.id; setRun(saved); }
  async function openRun(id) {
    selected.current = id;
    if (!id) { setRun(null); return; }
    const saved = await request(`/runs/${id}`);
    if (selected.current === id) setRun(saved);
  }
  async function prepare(event) {
    event.preventDefault();
    await act(async () => {
      selectRun(await request('/pilot', { count: Number(count), seed: Number(seed), configuration: {
        model, engine: 'single', temperature: Number(temperature), max_tokens: Number(tokens),
        reasoning_effort: supportsReasoning ? reasoning || null : null,
      } }));
      await refresh();
    });
  }
  const runs = overview.runs.filter(r => r.dataset === 'futuresearch-ai/BTF-3');
  const canStart = overview.live_execution_enabled && dataset?.provider_configured;

  return <section aria-label="Forecasting evaluation">
    <h2 className="evaluation-title">Forecasting</h2>
    <p>BTF-3 · Single-agent pilot · Brier score (lower is better).</p>
    {error && <p role="alert" className="error">{error}</p>}
    <p>{dataset?.ready ? `${dataset.question_count.toLocaleString()} binary questions loaded. Uses the supplied historical background; no browsing.`
      : dataset ? 'BTF-3 is not loaded on this backend.' : 'Loading questions…'}</p>
    <form onSubmit={prepare}>
      <div className="evaluation-controls">
        <label>Model<select aria-label="Model" value={model} disabled={busy} onChange={e => changeModel(e.target.value)}>
          {(dataset?.models || [model]).map(m => <option key={m} value={m}>{m.replace('openrouter/', '')}</option>)}
        </select></label>
        <label>Questions<input type="number" min="1" max={dataset?.question_count || 1471} required value={count}
          disabled={busy} onChange={e => setCount(e.target.value)} /></label>
        <label>Sample seed<input type="number" min="0" max="2147483647" required value={seed}
          disabled={busy} onChange={e => setSeed(e.target.value)} /></label>
      </div>
      <p className="hint">The same count and seed reuse the same questions.</p>
      <details><summary>Model settings</summary><div className="evaluation-controls">
        <label>Temperature<input type="number" min="0" max="2" step="0.1" required value={temperature} disabled={busy} onChange={e => setTemperature(e.target.value)} /></label>
        <label>Maximum output tokens (includes thinking)<input type="number" min="1" max="32768" required value={tokens} disabled={busy} onChange={e => setTokens(e.target.value)} /></label>
        {supportsReasoning && <label>Reasoning effort<select value={reasoning} disabled={busy} onChange={e => setReasoning(e.target.value)}>
          <option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="">Provider default</option>
        </select></label>}
      </div>
        {!supportsReasoning && <p className="hint">This Instruct model has no thinking mode.</p>}
        {modelOption?.provider && <p className="hint">Provider: {modelOption.provider} · fallback disabled</p>}
      </details>
      <button disabled={busy || !dataset?.ready} type="submit">Prepare pilot</button>
      <p className="hint">Preview {count} questions before starting {count} paid model calls.</p>
    </form>
    <div className="saved-runs">
      <label>Saved runs<select value={run?.id || ''} disabled={busy} onChange={e => act(() => openRun(e.target.value))}>
        <option value="">Select a run</option>
        {runs.map(r => <option key={r.id} value={r.id}>{r.configuration.model.replace('openrouter/', '')} · {r.configuration.reasoning_effort || 'no effort setting'} · {r.question_count} questions · {runStatus(r)} · {r.id.slice(0, 8)}</option>)}
      </select></label>
      <button type="button" disabled={busy} onClick={() => act(refresh)}>Refresh</button>
    </div>
    {run && <article>
      <p className="status">{runStatus(run)} · {run.question_count} questions · {run.configuration.model.replace('openrouter/', '')}</p>
      <p className="hint">{run.configuration.reasoning_effort || 'No'} reasoning effort · {run.configuration.max_tokens} max output tokens{run.provider_routing && ` · ${run.provider_routing.order.join(', ')} · fallback disabled`}</p>
      <p><strong>Brier: {number(run.summary.mean_brier_completed)}</strong> · Completed: {percent(run.summary.completion_rate)} · Invalid: {run.summary.invalid_count} · Calls: {run.summary.model_call_attempts} · Known cost: ${number(run.summary.known_cost_usd, 4)}{run.summary.cost_missing_calls > 0 && ` (${run.summary.cost_missing_calls} calls missing cost)`}</p>
      <p className="hint">A constant 50% forecast scores 0.250. Scores above cover valid completed answers only.</p>
      <div className="evaluation-actions">
        {!['completed', 'cancelled'].includes(run.status) && <button type="button" disabled={busy || run.status === 'running' || !canStart}
          onClick={() => act(async () => {
            selectRun(await request(`/runs/${run.id}/resume`, { retry_errors: ['needs_explicit_retry', 'interrupted'].includes(run.status) }));
            await refresh();
          })}>{run.status === 'running' ? 'Running…' : run.status === 'pending' ? 'Start pilot' : 'Resume / retry failed calls'}</button>}
        <a href={`${apiUrl}/forecasting/runs/${run.id}/export`} target="_blank" rel="noreferrer">Export JSON</a>
      </div>
      {!canStart && <p className="hint">{dataset?.provider_configured ? 'Live execution is disabled on this backend.' : 'The backend needs an OpenRouter API key to run the pilot.'}</p>}
      <div className="table-scroll"><table><caption>Questions and results</caption><thead><tr><th>Question</th><th>Probability</th><th>Outcome</th><th>Brier</th><th>Status</th></tr></thead>
        <tbody>{run.results.map(item => <tr key={item.item_id}>
          <td><details><summary>{item.question}</summary>
            <p>Forecast date: {item.forecast_date}</p><p>{item.resolution_criteria}</p><p>{item.background}</p>
            {item.explanation?.map((text, i) => <p key={i}>{text}</p>)}
            {run.attempts.filter(a => a.item_id === item.item_id && a.status !== 'answered').map((a, i) => <p key={i}>{attemptError(a)}</p>)}
          </details></td><td>{percent(item.probability)}</td><td>{item.outcome == null ? '—' : item.outcome === 1 ? 'Yes' : 'No'}</td><td>{number(item.brier)}</td><td>{item.status === 'invalid' && run.attempts.some(a => a.item_id === item.item_id && a.metadata?.finish_reason === 'length') ? 'Token limit reached' : item.status}</td>
        </tr>)}</tbody></table></div>
    </article>}
    {dataset?.ready && <details><summary>Dataset details</summary>
      <p><a href={dataset.source_url} target="_blank" rel="noreferrer">BTF-3 by FutureSearch</a> · {dataset.license}</p>
      <p className="hint">Revision: <code>{dataset.revision}</code></p>
      <p className="hint">{dataset.limitations}</p>
    </details>}
  </section>;
}

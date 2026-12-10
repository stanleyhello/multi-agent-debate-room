/** Minimal forecasting experiments; shares MMLU's layout and styles. */
import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useSavedRunLink } from './useSavedRunLink';
import BenchmarkGuide from './BenchmarkGuide';
import { BenchmarkModeLabel, BenchmarkModeSelect } from './BenchmarkModeIcon';
import { forecastingToken, saveForecastingSession } from './forecastingSession';

const apiUrl = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');
const number = (value, digits = 3) => value == null ? '—' : Number(value).toFixed(digits);
const percent = value => value == null ? '—' : `${(value * 100).toFixed(1)}%`;
const forecastModes = [
  { value: 'single', label: 'Single agent', icon: 'forecast-single',
    description: 'One agent gives a probability and explains its forecast. That probability is scored directly.' },
  { value: 'average', label: 'Average', icon: 'average',
    description: 'Agents use the same model and settings to forecast independently. The final probability is the average of their forecasts.' },
  { value: 'revision_average', label: 'Revision + Average', icon: 'revision-average',
    description: 'Agents forecast independently, then review each other’s probabilities and explanations and revise once. The revised probabilities are averaged.' },
];
const archivedModeAliases = { ensemble: 'average', single_improved: 'single' };
const modeIcon = engine => forecastModes.find(mode => mode.value === (archivedModeAliases[engine] ?? engine))?.icon;
const archivedModeLabels = {
  single_improved: 'Single agent · revised prompt',
  independent_decomposition: 'Independent decomposition',
  sequential_decomposition: 'Sequential decomposition',
};
const modeLabel = config => config.engine === 'revision_average'
  ? `Revision + Average · ${config.agent_count} agents`
  : config.engine === 'average' || config.engine === 'ensemble'
    ? `Average · ${config.agent_count ?? 3} agents` : archivedModeLabels[config.engine] ?? 'Single agent';
const runStatus = run => run.status === 'completed' && run.summary.invalid_count > 0
  ? 'Finished with invalid forecasts' : run.status;
const attemptError = attempt => attempt.metadata?.finish_reason === 'length'
  ? `Token limit reached (${attempt.usage?.completion_tokens ?? 'unknown'} output tokens, including thinking). No valid final forecast.`
  : attempt.error || attempt.exception_type || attempt.status;

async function request(path, body, token) {
  const headers = { 'Content-Type': 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(`${apiUrl}/forecasting${path}`, body === undefined ? {} : {
    method: 'POST', headers, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (response.status === 401) saveForecastingSession();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the pilot settings.');
  return data;
}

export default function Forecasting() {
  const [dataset, setDataset] = useState(null);
  const [overview, setOverview] = useState({ runs: [], live_execution_enabled: false });
  const [model, setModel] = useState('openrouter/openai/gpt-oss-120b');
  const [engine, setEngine] = useState('single');
  const [agentCount, setAgentCount] = useState(3);
  const [sampleHash, setSampleHash] = useState('');
  const [count, setCount] = useState(20);
  const [seed, setSeed] = useState(42);
  const [temperature, setTemperature] = useState(0);
  const [tokens, setTokens] = useState(30000);
  const [reasoning, setReasoning] = useState('medium');
  const [run, setRun] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const selected = useRef(null);
  const { linkedRunId, updateRunLink } = useSavedRunLink(run?.id);
  const modelOption = dataset?.model_options?.[model];
  const supportsTemperature = modelOption?.supports_temperature !== false;
  const supportsReasoning = modelOption?.reasoning !== false;
  const samples = (overview.samples || []).filter(s => s.dataset === 'futuresearch-ai/BTF-3');
  const sample = samples.find(s => s.manifest_hash === sampleHash);
  const questionCount = sample?.question_count ?? Number(count);
  const multipleAgents = engine === 'average' || engine === 'revision_average';
  const callCount = questionCount * (multipleAgents ? Number(agentCount) : 1) * (engine === 'revision_average' ? 2 : 1);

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
    if (linkedRunId && selected.current !== linkedRunId) void act(() => openRun(linkedRunId));
  }, [linkedRunId]);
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
  function selectRun(saved) {
    selected.current = saved.id;
    setRun(saved);
    updateRunLink(saved.id);
  }
  async function openRun(id) {
    selected.current = id;
    if (!id) {
      setRun(null);
      updateRunLink(null);
      return;
    }
    const saved = await request(`/runs/${id}`);
    if (selected.current === id) selectRun(saved);
  }
  async function prepare(event) {
    event.preventDefault();
    await act(async () => {
      const configuration = {
        model, engine, temperature: supportsTemperature ? Number(temperature) : null, max_tokens: Number(tokens),
        reasoning_effort: supportsReasoning ? reasoning || null : null,
        ...(multipleAgents ? { agent_count: Number(agentCount) } : {}),
      };
      selectRun(await request(sampleHash ? '/runs' : '/pilot', sampleHash
        ? { manifest_hash: sampleHash, configuration }
        : { count: Number(count), seed: Number(seed), configuration }));
      await refresh();
    });
  }
  const runs = overview.runs.filter(r => r.dataset === 'futuresearch-ai/BTF-3');
  const runModeIcon = modeIcon(run?.configuration.engine);
  const requiresSignIn = overview.paid_sign_in_required && !forecastingToken();
  const paidAvailable = overview.live_execution_enabled && dataset?.provider_configured;
  const canStart = paidAvailable && !requiresSignIn;

  return <section aria-label="Forecasting evaluation">
    <h2 className="evaluation-title">Forecasting</h2>
    <p>Compare forecasts on BTF-3’s real-world yes/no questions. Agents use the supplied context to estimate the chance of Yes.
      The Brier score averages squared error against actual outcomes. Lower is better.</p>
    <BenchmarkGuide modes={forecastModes}>
      <p><strong>Fictional question</strong></p>
      <p>Will Riverton’s city council approve its transit budget by July 31?</p>
      <p>On June 30, estimate the chance that the council formally adopts the budget by July 31.
        If the vote passes, a 70% forecast earns a Brier score of <strong>0.09</strong>.</p>
    </BenchmarkGuide>
    {error && <p role="alert" className="error">{error}</p>}
    <p>{dataset?.ready ? `${dataset.question_count.toLocaleString()} binary questions loaded. Uses the supplied historical background; no browsing.`
      : dataset ? 'BTF-3 is not loaded on this backend.' : 'Loading questions…'}</p>
    <form onSubmit={prepare}>
      <div className="evaluation-controls">
        <label>Evaluation format
          <BenchmarkModeSelect icon={modeIcon(engine)}>
            <select value={engine} disabled={busy} onChange={e => {
              setEngine(e.target.value);
              if (e.target.value === 'revision_average' && Number(agentCount) < 2) setAgentCount(2);
            }}>
              {forecastModes.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
            </select>
          </BenchmarkModeSelect>
        </label>
        {multipleAgents && <label>Number of agents<input type="number" min={engine === 'revision_average' ? 2 : 1} max="20" step="1" required
          value={agentCount} disabled={busy} onChange={e => setAgentCount(e.target.value)} /></label>}
        <label>Model<select aria-label="Model" value={model} disabled={busy} onChange={e => changeModel(e.target.value)}>
          {(dataset?.models || [model]).map(m => <option key={m} value={m}>{m.replace('openrouter/', '')}</option>)}
        </select></label>
        {supportsReasoning && <label>Reasoning effort<select value={reasoning} disabled={busy} onChange={e => setReasoning(e.target.value)}>
          <option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="">Provider default</option>
        </select></label>}
        {samples.length > 0 && <label>Question set<select value={sampleHash} disabled={busy} onChange={e => setSampleHash(e.target.value)}>
          <option value="">New sample</option>
          {samples.map(s => <option key={s.manifest_hash} value={s.manifest_hash}>{s.question_count} questions · {s.split} · seed {s.seed} · {s.manifest_hash.slice(0, 8)}</option>)}
        </select></label>}
        {!sampleHash && <><label>Questions<input type="number" min="1" max={dataset?.question_count || 1471} required value={count}
          disabled={busy} onChange={e => setCount(e.target.value)} /></label>
        <label>Sample seed<input type="number" min="0" max="2147483647" required value={seed}
          disabled={busy} onChange={e => setSeed(e.target.value)} /></label></>}
      </div>
      <p className="hint">{sampleHash ? 'Reuses the exact saved questions.' : 'The same count and seed reuse the same questions.'}</p>
      {engine === 'average' && <p className="hint">Each agent’s forecast must be valid.</p>}
      {engine === 'revision_average' && <p className="hint">All initial and revised forecasts must be valid.</p>}
      <details><summary>Model settings</summary><div className="evaluation-controls">
        {supportsTemperature ? <label>Temperature<input type="number" min="0" max="2" step="0.1" required value={temperature} disabled={busy} onChange={e => setTemperature(e.target.value)} /></label>
          : <span className="eval-hint">Temperature: provider default (not configurable for this model).</span>}
        <label>Maximum output tokens (includes thinking)<input type="number" min="1" max="32768" required value={tokens} disabled={busy} onChange={e => setTokens(e.target.value)} /></label>
      </div>
        {!supportsReasoning && <p className="hint">This Instruct model has no thinking mode.</p>}
        {modelOption?.provider && <p className="hint">Provider: {modelOption.provider} · fallback disabled</p>}
      </details>
      <button disabled={busy || !dataset?.ready} type="submit">Prepare pilot</button>
      <p className="hint">Preview {questionCount} questions before starting {callCount} paid model calls.</p>
    </form>
    <div className="saved-runs">
      <label>Saved runs
        <BenchmarkModeSelect icon={runs.some(saved => saved.id === run?.id) ? runModeIcon : undefined}>
          <select value={run?.id || ''} disabled={busy} onChange={e => act(() => openRun(e.target.value))}>
            <option value="">Select a run</option>
            {runs.map(r => <option key={r.id} value={r.id}>{modeLabel(r.configuration)} · {r.configuration.model.replace('openrouter/', '')} · {r.configuration.reasoning_effort || 'no effort setting'} · {r.question_count} questions · {runStatus(r)} · {r.id.slice(0, 8)}</option>)}
          </select>
        </BenchmarkModeSelect>
      </label>
      <button type="button" disabled={busy} onClick={() => act(refresh)}>Refresh</button>
    </div>
    {run && <article id="saved-run">
      <p className="status">{runStatus(run)} · <BenchmarkModeLabel icon={runModeIcon}>{modeLabel(run.configuration)}</BenchmarkModeLabel> · {run.question_count} questions · {run.configuration.model.replace('openrouter/', '')}</p>
      <p className="hint">{run.configuration.reasoning_effort || 'No'} reasoning effort · {run.configuration.max_tokens} max output tokens{run.provider_routing && ` · ${run.provider_routing.order.join(', ')} · fallback disabled`}</p>
      <p><strong>Brier: {number(run.summary.mean_brier_completed)}</strong> · Completed: {percent(run.summary.completion_rate)} · Invalid: {run.summary.invalid_count} · Calls: {run.summary.model_call_attempts} · Known cost: ${number(run.summary.known_cost_usd, 4)}{run.summary.cost_missing_calls > 0 && ` (${run.summary.cost_missing_calls} calls missing cost)`}</p>
      <p className="hint">A constant 50% forecast scores 0.250. Scores above cover valid completed answers only.</p>
      <div className="evaluation-actions">
        {!['completed', 'cancelled'].includes(run.status) && <button type="button" disabled={busy || run.status === 'running' || !canStart}
          onClick={() => act(async () => {
            selectRun(await request(`/runs/${run.id}/resume`, { retry_errors: ['needs_explicit_retry', 'interrupted'].includes(run.status) }, forecastingToken()));
            await refresh();
          })}>{run.status === 'running' ? 'Running…' : run.status === 'pending' ? 'Start pilot'
            : run.status === 'paused' ? 'Resume pilot' : 'Resume / retry failed calls'}</button>}
        {run.storage === 'postgres' && run.status === 'running' &&
          <button type="button" disabled={busy || run.pause_requested} onClick={() => act(async () => {
            await request(`/runs/${run.id}/pause`, {});
            await openRun(run.id);
          })}>{run.pause_requested ? 'Pausing after active forecast…' : 'Pause after active forecast'}</button>}
        <a href={`${apiUrl}/forecasting/runs/${run.id}/export`} target="_blank" rel="noreferrer">Export JSON</a>
      </div>
      {paidAvailable && requiresSignIn && <p className="hint"><Link to="/login?return=forecasting">Sign in to launch paid forecasts</Link></p>}
      {!paidAvailable && <p className="hint">{dataset?.provider_configured ? 'Live execution is disabled on this backend.' : 'The backend needs an OpenRouter API key to run the pilot.'}</p>}
      <div className="table-scroll"><table><caption>Questions and results</caption><thead><tr><th>Question</th><th>Probability</th><th>Outcome</th><th>Brier</th><th>Status</th></tr></thead>
        <tbody>{run.results.map(item => <tr key={item.item_id}>
          <td><details><summary>{item.question}</summary>
            <p>Forecast date: {item.forecast_date}</p><p>{item.resolution_criteria}</p><p>{item.background}</p>
            {run.configuration.engine === 'revision_average' ? <>
              <p>Initial mean: {percent(item.initial_mean)} · Revised mean: {percent(item.probability)}</p>
              {item.initial_forecasts?.map((p, i) => <div key={i}>
                <p><strong>Agent {i + 1} initial: {percent(p)} · </strong>{item.initial_explanations?.[i] || 'No valid forecast.'}</p>
                <p><strong>Agent {i + 1} revised: {percent(item.revised_forecasts?.[i])} · </strong>{item.explanation?.[i] || (item.stop_reason === 'revision_skipped_invalid_initial' ? 'Revision skipped because an initial forecast was invalid.' : 'No valid forecast.')}</p>
              </div>)}
            </> : item.explanation?.map((text, i) => <p key={i}>{run.configuration.engine !== 'single' && <strong>Agent {i + 1}: {percent(item.initial_forecasts?.[i])} · </strong>}{text || 'No valid forecast.'}</p>)}
            {run.attempts.filter(a => a.item_id === item.item_id && a.status !== 'answered').map((a, i) => <p key={i}>{a.stage && `Agent ${a.agent + 1} · ${a.stage}: `}{attemptError(a)}</p>)}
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

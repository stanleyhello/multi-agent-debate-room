/** MMLU evaluation page mounted by App.tsx at /mmlu-evaluation.
 * Coordinates dataset import, frozen samples, resumable runs and result inspection.
 * The API owns inference, scoring and persistence; this component polls saved state.
 */
import React, { useEffect, useRef, useState } from 'react';
import DebateControls from './DebateControls';
import { TEMPERATURE_ONE_MODELS, getModelLabel } from './debate';
import { DEFAULT_QUESTION_COUNT, MAX_QUESTION_COUNT } from './questionSets';

const apiUrl = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');
const MAX_REPETITIONS = 500;
const percent = value => value == null ? '—' : `${(value * 100).toFixed(1)}%`;
const range = interval => interval ? `${percent(interval.lower)}–${percent(interval.upper)}` : '—';
const pValue = value => value == null ? '—' : value < 0.001 ? '< 0.001' : value.toFixed(3);
const isMultiAgent = mode => mode === 'debate' || mode === 'convergence' || mode === 'collaborative_convergence';
const hasComparison = mode => isMultiAgent(mode) || mode === 'voting';
// Repeated debates store one trial per repetition; the reusable sample is still one question.
const sampleSize = run => run.configuration.repetitions > 1 ? run.configuration.count : run.summary.total;
const trialWinner = result => result.selected_option === result.agent_a_answer ? result.agent_a_model
  : result.selected_option === result.agent_b_answer ? result.agent_b_model : null;

function RepeatedDebateStats({ run }) {
  const stats = run.summary.repetition;
  const { agent_a_model: first, agent_b_model: second, judge_model: judge } = run.configuration.debate;
  const question = run.results[0];
  return <section aria-label="Repeated debate statistics" className="comparison">
    <h2>Repeated debate statistics{run.status !== 'completed' && ' · provisional'}</h2>
    {question && <><p className="contribution">{question.question}</p>
      <ol type="A">{question.options.map((option, i) => <li key={i}>{option}</li>)}</ol></>}
    <p>{stats.decided} judge decisions · {stats.undecided} invalid debates · {stats.pending} unfinished
      {' '}· {stats.repetitions} repetitions · Judge: {judge}</p>
    {stats.models.length ? <div className="table-scroll"><table>
      <caption>Wins by model</caption>
      <thead><tr><th>Model</th><th>Wins</th><th>Losses</th><th>Win rate</th><th>95% interval</th>
        <th>As Agent A</th><th>As Agent B</th><th>p (vs 50%)</th></tr></thead>
      <tbody>{stats.models.map(m => <tr key={m.model}><td>{m.model}</td><td>{m.wins}</td><td>{m.losses}</td>
        <td>{percent(m.win_rate)}</td><td>{range(m.interval)}</td>
        <td>{m.as_agent_a.wins} / {m.as_agent_a.decided}</td><td>{m.as_agent_b.wins} / {m.as_agent_b.decided}</td>
        <td>{pValue(m.p_value)}</td></tr>)}</tbody>
    </table></div> : <p className="hint">Both debaters use {first}, so there is no model comparison.
      The role results below act as a same-model control.</p>}
    <div className="table-scroll"><table>
      <caption>Wins by debate role</caption>
      <thead><tr><th>Role</th><th>Wins</th><th>Win rate</th><th>95% interval</th><th>p (vs 50%)</th></tr></thead>
      <tbody>{[['Agent A', 'Agent A · chooses first'], ['Agent B', 'Agent B · assigned the other position']].map(([role, label]) =>
        <tr key={role}><td>{label}</td><td>{stats.roles[role].wins} / {stats.roles[role].decided}</td>
          <td>{percent(stats.roles[role].win_rate)}</td><td>{range(stats.roles[role].interval)}</td>
          <td>{pValue(stats.roles[role].p_value)}</td></tr>)}</tbody>
    </table></div>
    {stats.stability.length > 0 && <div className="table-scroll"><table>
      <caption>Win-rate stability · {stats.stability_basis === 'Agent A' ? 'Agent A role' : stats.stability_basis}</caption>
      <thead><tr><th>First decisions</th><th>Wins</th><th>Win rate</th><th>95% interval</th></tr></thead>
      <tbody>{stats.stability.map(s => <tr key={s.decided}><td>{s.decided}</td><td>{s.wins}</td>
        <td>{percent(s.win_rate)}</td><td>{range(s.interval)}</td></tr>)}</tbody>
    </table></div>}
    <p className="hint">A win means the judge selected the position that debater defended. Wins are this judge’s
      verdicts on this one question, not correctness or general model strength. {first !== second &&
      `${first} plays Agent A in odd repetitions and Agent B in even repetitions. `}Win rates and Wilson intervals
      use judge decisions only. The exact two-sided binomial test and intervals assume independent repetitions;
      identical prompts at low temperature can make repetitions near-identical.
      {(judge === first || judge === second) && ' The judge is also a debater, which can add self-preference bias.'}</p>
  </section>;
}

async function evaluationRequest(base, path, body) {
  const response = await fetch(`${apiUrl}${base}${path}`, body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the evaluation settings and try again.');
  return data;
}

export default function Evaluation({ models, unscored = false, questionSet = null, questionSource = null, generating = false }) {
  const base = unscored ? '/question-evaluations' : '/evaluations';
  const request = (path, body) => evaluationRequest(base, path, body);
  const [importedDataset, setDataset] = useState(null);
  const dataset = unscored ? (questionSet && {
    ready: true, revision: questionSet.question_set_id, test_count: questionSet.questions.length,
    subjects: [...new Set(questionSet.questions.map(q => q.category))],
  }) : importedDataset;
  const [runs, setRuns] = useState([]);
  const [run, setRun] = useState(null);
  const [model, setModel] = useState(models[0].id);
  const [count, setCount] = useState(unscored ? DEFAULT_QUESTION_COUNT : 500);
  const [seed, setSeed] = useState(42);
  const [subject, setSubject] = useState('');
  const [temperature, setTemperature] = useState(0);
  const [outputFormat, setOutputFormat] = useState('text');
  const [maxTokens, setMaxTokens] = useState(16384);
  const [concurrency, setConcurrency] = useState(5);
  const [repetitions, setRepetitions] = useState(1);
  const [sourceRun, setSourceRun] = useState('');
  const [sourceLimit, setSourceLimit] = useState('');
  const [evaluationMode, setEvaluationMode] = useState('single');
  const [agentCount, setAgentCount] = useState(3);
  const [debate, setDebate] = useState(null);
  const [settingsMode, setSettingsMode] = useState(null);
  const [comparison, setComparison] = useState(null);
  const [comparisonPage, setComparisonPage] = useState(0);
  const [resultPage, setResultPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const selected = useRef(null);
  const multiAgent = isMultiAgent(evaluationMode);
  const repeating = unscored && evaluationMode === 'debate' && Number(repetitions) > 1;
  const debateCount = repeating ? Number(repetitions) : Number(count);
  const settingsReady = debate && settingsMode === evaluationMode;
  const calledModels = !multiAgent ? [model] : !settingsReady ? [] : [debate.agent_a_model, debate.agent_b_model,
    ...(evaluationMode === 'collaborative_convergence' ? [] : [debate.judge_model])];
  const temperatureOneModels = [...new Set(calledModels.filter(id => TEMPERATURE_ONE_MODELS.has(id)))];
  const temperatureConflict = temperatureOneModels.length > 0 && Number(temperature) !== 1;
  const resultFormat = run?.mode === 'voting' ? 'Voting' : run?.mode === 'convergence' ? 'Convergence' : 'Debate';
  const subjects = unscored && sourceRun
    ? Object.keys(runs.find(saved => saved.id === sourceRun)?.summary.subjects || {})
    : dataset?.subjects || [];

  async function refresh() {
    const [info, saved] = await Promise.all([unscored ? Promise.resolve(null) : request('/dataset'), request('')]);
    setDataset(info);
    setRuns(saved);
  }

  useEffect(() => { refresh().catch(err => setError(err.message)); }, []);
  useEffect(() => {
    if (!unscored || !questionSet) return;
    setSourceRun(''); setSourceLimit(''); setSubject(''); setCount(questionSet.questions.length);
    setNotice('Generated questions are selected for the next sample. Existing saved runs are unchanged.');
  }, [questionSet]);
  useEffect(() => { setResultPage(0); setComparisonPage(0); }, [run?.id]);
  useEffect(() => {
    if (!isMultiAgent(evaluationMode)) return;
    let disposed = false;
    request(`/debate-config?mode=${evaluationMode}`).then(defaults => {
      if (disposed) return;
      setDebate(previous => previous ? { ...previous, custom_agent_b_prompt: defaults.custom_agent_b_prompt } : defaults);
      setSettingsMode(evaluationMode);
    }).catch(err => { if (!disposed) setError(err.message); });
    return () => { disposed = true; };
  }, [evaluationMode]);
  useEffect(() => {
    let disposed = false;
    setComparison(null);
    if (hasComparison(run?.mode) && run.baseline_run_id) {
      request(`/${run.id}/comparison`).then(data => { if (!disposed) setComparison(data); })
        .catch(err => { if (!disposed) setError(err.message); });
    }
    return () => { disposed = true; };
  }, [run?.id, run?.status, run?.summary.answered, run?.summary.errors]);
  useEffect(() => {
    if (!run || run.status !== 'running') return;
    let disposed = false;
    const timer = setInterval(async () => {
      try {
        const updated = await request(`/${run.id}`);
        if (disposed || selected.current !== run.id) return;
        setRun(updated);
        if (updated.status !== 'running') await refresh();
      } catch (err) { if (!disposed) setError(err.message); }
    }, 1500);
    return () => { disposed = true; clearInterval(timer); };
  }, [run?.id, run?.status]);

  async function act(action) {
    setBusy(true); setError(''); setNotice('');
    try { await action(); } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }

  async function openRun(id) {
    selected.current = id;
    const loaded = await request(`/${id}`);
    if (selected.current === id) setRun(loaded);
  }

  async function start(event) {
    event.preventDefault();
    const prepare = event.nativeEvent.submitter?.value === 'prepare';
    await act(async () => {
      const created = await request(prepare ? '/prepare' : '', {
        model, count: repeating && !sourceRun ? 1 : Number(count), seed: Number(seed),
        subjects: subject ? [subject] : [], temperature: Number(temperature), max_tokens: Number(maxTokens),
        concurrency: Number(concurrency), ...(sourceRun ? { source_run_id: sourceRun } : {}),
        ...(repeating ? { repetitions: Number(repetitions) } : {}),
        ...(unscored && !sourceRun ? { question_set: questionSet } : {}),
        ...(outputFormat === 'structured' ? { output_format: 'structured' } : {}),
        ...(sourceRun && sourceLimit ? { source_limit: Number(sourceLimit) } : {}),
        ...(evaluationMode === 'voting' ? { mode: 'voting', agent_count: Number(agentCount) } : {}),
        ...(multiAgent ? {
          mode: evaluationMode, debate: {
            ...debate, rounds: Number(debate.rounds), argument_word_limit: null,
          }
        } : {})
      });
      selected.current = created.id;
      setRun(created);
      await refresh();
      if (prepare) setNotice(created.configuration.repetitions > 1
        ? `Prepared ${created.summary.total} repetitions of 1 question. No model requests have started.`
        : `Prepared ${created.summary.total} unique questions. No model requests have started.`);
    });
  }

  return <section aria-label={unscored ? '50/50 evaluation' : 'MMLU evaluation'}>
    <h2 className="evaluation-title">{unscored ? '50/50 Evaluation' : 'MMLU Evaluation'}</h2>
    {unscored ? <p>Compare single-agent, debate, convergence, and independent voting on the same generated questions.
      Positions A and B are choices, not correct answers. Report selections and agreement, not accuracy.</p> :
    <p>Compare single-agent, debate, convergence, and independent voting on the same saved questions.
      Zero-shot, with no solved examples. Answer keys stay out of model prompts.</p>}
    <article>
      <h2>Question set</h2>
      {unscored ? questionSource?.(busy) : dataset?.ready ? <>
        <p>{dataset.test_count.toLocaleString()} test questions · Zero-shot</p>
        <p className="hint">Dataset revision: <code>{dataset.revision}</code></p>
      </> : <>
        <p>Import the official TIGER-Lab/MMLU-Pro dataset once. Questions are cached on this backend.</p>
        <button type="button" disabled={busy || !dataset} onClick={() => act(async () => {
          setDataset(await request('/dataset', {}));
          setNotice('Dataset imported. You can now start an evaluation.');
        })}>{busy ? 'Working…' : 'Import MMLU-Pro'}</button>
      </>}
    </article>
    <form onSubmit={start}>
      <label>Evaluation format<select aria-label="Evaluation format" value={evaluationMode} disabled={busy}
        onChange={e => setEvaluationMode(e.target.value)}>
        <option value="single">Single agent</option><option value="debate">Debate</option>
        <option value="convergence">Convergence</option>
        <option value="collaborative_convergence">Collaborative Convergence</option>
        <option value="voting">Voting</option>
      </select></label>
      <label>Question sample<select aria-label="Question sample" value={sourceRun} disabled={busy}
        onChange={e => {
          const id = e.target.value;
          setSourceRun(id);
          setSourceLimit('');
          const source = runs.find(r => r.id === id);
          setCount(source ? sampleSize(source) : (unscored ? questionSet?.questions.length ?? DEFAULT_QUESTION_COUNT : 500));
          setSeed(source?.configuration.seed ?? 42);
          setSubject(source?.configuration.subjects?.length === 1 ? source.configuration.subjects[0] : '');
        }}>
        <option value="">Create a new fixed sample</option>
        {runs.map(r => <option key={r.id} value={r.id}>
          Reuse {sampleSize(r)} questions · {new Date(r.created_at).toLocaleString()} · {r.id.slice(0, 8)}
        </option>)}
      </select></label>
      {sourceRun && <label>Sample scope<select aria-label="Sample scope" value={sourceLimit} disabled={busy}
        onChange={e => {
          setSourceLimit(e.target.value);
          setCount(e.target.value ? Number(e.target.value) : sampleSize(runs.find(r => r.id === sourceRun)));
        }}>
        <option value="">Full saved sample</option>
        {sampleSize(runs.find(r => r.id === sourceRun)) >= 10 && <option value="10">First 10 questions · pilot</option>}
        {(repeating || sourceLimit === '1') && sampleSize(runs.find(r => r.id === sourceRun)) > 1 &&
          <option value="1">First question only · repeated debate</option>}
      </select></label>}
      <p className="hint">{unscored ? 'New samples default to all generated questions. ' : 'The baseline defaults to 500 unique questions. '}
        Reusing a saved sample keeps the exact question IDs, order, options, and dataset version, regardless of later dataset updates.</p>
      <div className="evaluation-controls">
        <label>Answer format<select aria-label="Answer format" value={outputFormat}
          onChange={e => setOutputFormat(e.target.value)} disabled={busy}>
          <option value="text">Text · existing format</option>
          <option value="structured">Structured · answer and explanation</option>
        </select></label>
        {!multiAgent && <label>Evaluation model<select aria-label="Evaluation model" value={model} onChange={e => setModel(e.target.value)} disabled={busy}>
          {models.map(m => <option key={m.id} value={m.id}>{m.label}</option>)}
        </select></label>}
        {evaluationMode === 'voting' && <label>Number of voting agents<input aria-label="Number of voting agents"
          type="number" min="1" max="20" required value={agentCount}
          onChange={e => setAgentCount(e.target.value)} disabled={busy} /></label>}
        <label>Subject<select aria-label="Subject" value={subject} onChange={e => {
          const next = e.target.value;
          setSubject(next);
          if (unscored && questionSet) {
            const available = questionSet.questions.filter(q => !next || q.category === next).length;
            setCount(current => Math.min(current || available, available));
          }
        }} disabled={busy || Boolean(sourceRun)}>
          <option value="">All subjects</option>
          {subjects.map(s => <option key={s} value={s}>{s.replaceAll('_', ' ')}</option>)}
        </select></label>
        <label>Questions<input type="number" min="1" max={unscored
          ? (subject ? questionSet?.questions.filter(q => q.category === subject).length : dataset?.test_count) ?? MAX_QUESTION_COUNT
          : dataset?.test_count || 12032} required value={repeating && !sourceRun ? 1 : count}
          onChange={e => setCount(e.target.value)} disabled={busy || Boolean(sourceRun) || repeating} /></label>
        <label>Sample seed<input type="number" min="0" max="4294967295" required value={seed}
          onChange={e => setSeed(e.target.value)} disabled={busy || Boolean(sourceRun)} /></label>
        <label>Temperature<input type="number" min="0" max="2" step="0.1" required value={temperature}
          onChange={e => setTemperature(e.target.value)} disabled={busy} /></label>
        <label>Maximum output tokens<input type="number" min="128" max="32768" required value={maxTokens}
          onChange={e => setMaxTokens(e.target.value)} disabled={busy} /></label>
        <label>Batch size (concurrent questions)<input type="number" min="1" max="20" required value={concurrency}
          onChange={e => setConcurrency(e.target.value)} disabled={busy} /></label>
        {unscored && evaluationMode === 'debate' && <label>Repetitions (same question)<input type="number"
          min="1" max={MAX_REPETITIONS} required value={repetitions}
          onChange={e => setRepetitions(e.target.value)} disabled={busy} /></label>}
      </div>
      {temperatureConflict && <p className="error">
        {temperatureOneModels.map(getModelLabel).join(' and ')} only {temperatureOneModels.length > 1 ? 'support' : 'supports'} temperature 1.
        Set Temperature to 1; it applies to every model in this run.</p>}
      {repeating && <p className="hint">Runs one question {repetitions} times to measure how stable debate
        wins are. The Agent A model plays Agent A in odd repetitions and Agent B in even repetitions, so model
        strength is not confounded with Agent A’s free choice of position and opening turn. Batch size sets how
        many repetitions run at once. {sourceRun ? 'The saved sample scope must contain exactly 1 question. '
          : 'The sample seed picks which generated question is repeated. '}A temperature above 0 makes
        repetitions more independent; at 0 they may be near-identical.</p>}
      {outputFormat === 'structured' && <p className="hint">Each response must contain one valid answer
        and an explanation. Uses compatible provider endpoints; Llama is routed to CoreWeave.
        Incomplete responses still count as invalid.</p>}
      <p className="hint">The output budget includes reasoning and the visible answer. A larger budget can
        help genuine cutoffs, but does not fix repetitive looping or multiple-choice formatting errors.</p>
      {evaluationMode === 'voting' && <p>Each of the {agentCount} agents independently {unscored ? 'assesses the positions' : 'solves the question'} using the selected model,
        without seeing other responses. The option with the most valid votes wins. Ties are broken randomly
        using the saved sample seed and question ID. Invalid responses are excluded; no valid votes means an invalid result.
        {' '}{Number(count) * Number(agentCount)} model calls before retries. Agents run one at a time per question,
        with up to {concurrency} questions running at once. At temperature 0, agents may produce identical answers.</p>}
      {multiAgent && <>
        <p className="hint">Independent openings use the exact single-agent {unscored ? 'assessment' : 'solving'} instructions: debate A,
          and both convergence agents. Custom role prompts apply to the other turns. All roles share
          answer-format instructions and parsing; disagreement and locked-answer rules are additional protocol checks.</p>
        {evaluationMode === 'collaborative_convergence' && (
          <p className="hint">
            Agents deliver independent initial answers in Round 1. In subsequent rounds,
            they engage in interactive back-and-forth discussion until reaching a shared consensus solution.
          </p>
        )}
        {evaluationMode === 'convergence' ? <p>A and B choose independently from the same question and options.
          Neither sees the other’s initial answer. If they agree, that is the final answer and the judge is skipped.
          If they disagree, their openings become round 1 of the debate; the remaining rounds and judge work as usual.</p>
          : <p>A selects first. B sees only A’s letter and must select a different answer. Both defend their
            selections; the judge can choose any original option. Round 1 contains the opening selections.</p>}
        {settingsReady ? (
          <DebateControls
            value={debate}
            onChange={patch => setDebate(value => ({ ...value, ...patch }))}
            models={models}
            disabled={busy}
            idPrefix={unscored ? '50-50' : 'mmlu'}
            showWordLimit={false}
            showJudge={evaluationMode !== 'collaborative_convergence'}
          />
        ) : (
          <p>Loading debate settings...</p>
        )}

        {settingsReady && <p className="hint">{evaluationMode === 'convergence'
          ? `2 model calls when agents agree; ${2 * Number(debate.rounds) + 1} when they disagree, before retries. Up to ${count * (2 * Number(debate.rounds) + 1)} calls for this sample.`
          : `${2 * Number(debate.rounds) + 1} model calls per ${repeating ? 'repetition' : 'question'} before retries; ${debateCount * (2 * Number(debate.rounds) + 1)} calls for this ${repeating ? 'run' : 'sample'}.`} Output limit includes reasoning and
          applies to each call. There is no word limit. Transcript history counts as input, separately from
          the output limit. At most {concurrency} debates run at once.</p>}
      </>}
      <p className="hint">No solved examples are included. The seed selects test questions;
        it does not guarantee identical model responses. Batch size controls how many questions run at once.
        Starting a run uses your provider’s API credits.</p>
      <div className="evaluation-actions">
        <button disabled={busy || generating || (!dataset?.ready && !sourceRun) || (multiAgent && !settingsReady)} type="submit">
          {evaluationMode === 'voting'
            ? 'Start voting evaluation'
            : evaluationMode === 'convergence'
              ? 'Start convergence evaluation'
              : evaluationMode === 'collaborative_convergence'
                ? 'Start collaboration test'
                : evaluationMode === 'debate'
                  ? (repeating ? `Start ${repetitions} repeated debates` : 'Start debate evaluation')
                  : 'Start single-agent test'}
        </button>
        <button disabled={busy || generating || (!dataset?.ready && !sourceRun) || (multiAgent && !settingsReady)} type="submit" name="action" value="prepare">
          Prepare sample without running
        </button>
      </div>
    </form>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    <div className="saved-runs">
      <label>Saved evaluations<select aria-label="Saved evaluations" value={run?.id || ''} disabled={busy}
        onChange={e => e.target.value && act(() => openRun(e.target.value))}>
        <option value="">Choose a saved run</option>
        {runs.map(r => <option key={r.id} value={r.id}>
          {new Date(r.created_at).toLocaleString()} · {r.judge_prompt_variant ? `Judge trial: ${r.judge_prompt_variant}` : r.mode === 'voting' ? `Voting · ${r.configuration.agent_count} agents` : r.mode === 'convergence' ? 'Convergence' : r.mode === 'debate' ? (r.configuration.repetitions > 1 ? `Debate × ${r.configuration.repetitions} repetitions` : 'Debate') : r.configuration.model} · {sampleSize(r)} questions · {r.status}
        </option>)}
      </select></label>
      <button type="button" disabled={busy} onClick={() => act(refresh)}>Refresh saved runs</button>
    </div>
    {run && <article className="evaluation-results">
      <h2>Evaluation results</h2>
      {run.judge_prompt_variant && <p>Judge prompt trial: <strong>{run.judge_prompt_variant.replaceAll('_', ' ')}</strong></p>}
      {run.accounting_note && <p className="hint">{run.accounting_note}</p>}
      <p role="status" aria-live="polite">{run.status} · {run.summary.answered} / {run.summary.total} answered
        {run.status === 'running' && ` · ${run.active_question_ids?.length || 0} active`}
        {run.summary.errors > 0 && ` · ${run.summary.errors} request errors`}</p>
      <progress value={run.summary.answered} max={run.summary.total} aria-label="Evaluation progress" />
      {unscored ? <>
        <p><strong>Position A: {run.summary.selection_counts.A} ({percent(run.summary.selection_rates.A)})</strong>
          {' '}· Position B: {run.summary.selection_counts.B} ({percent(run.summary.selection_rates.B)})
          {' '}· {run.summary.invalid} invalid answers · Valid selections: {percent(run.summary.valid_rate)}
          {' '}· {run.summary.total_tokens.toLocaleString()} recorded tokens
          {' '}· {(run.summary.latency_ms / 1000).toFixed(1)} seconds of recorded requests</p>
        <p className="hint">Position percentages use valid selections only. Valid-selection rate uses all sampled questions.
          Neither position is scored as correct. Results do not establish question balance or model accuracy.
          Failed requests may have unreported token usage.</p>
      </> : <>
      <p><strong>Accuracy: {percent(run.summary.accuracy)}</strong> · {run.summary.correct} correct
        · {run.summary.invalid} invalid answers · {run.summary.total_tokens.toLocaleString()} recorded tokens
        · {(run.summary.latency_ms / 1000).toFixed(1)} seconds of recorded requests</p>
      <p className="hint">Accuracy includes invalid answers as wrong and excludes API errors and unfinished questions.
        Failed requests may have unreported token usage. Subject scores from small samples are preliminary.</p>
      {run.summary.accuracy_interval && <p>Approximate 95% accuracy interval: <strong>
        {percent(run.summary.accuracy_interval.lower)}–{percent(run.summary.accuracy_interval.upper)}</strong>
        {run.status !== 'completed' && ' (provisional while the run is incomplete)'}.</p>}
      </>}
      <p>{run.summary.truncated ?? 0} responses hit the output limit.</p>
      {run.mode === 'convergence' && <p>Initial agreement: {run.summary.agreement_count ?? 0}
        {' '}· Initial disagreement: {run.summary.disagreement_count ?? 0} · Judge completed: {run.summary.judge_completed ?? 0}</p>}
      {run.mode === 'voting' && <p>{run.configuration.agent_count} voting agents · Seeded random tie-breaker
        {' '}· Ties: {run.summary.tie_count ?? 0} · Invalid votes: {run.summary.invalid_votes ?? 0}</p>}
      {run.sample_id && <p className="hint">Fixed sample: <code>{run.sample_id}</code></p>}
      <p className="hint">{isMultiAgent(run.mode) ? `${resultFormat}: ${run.configuration.debate.rounds} rounds · A: ${run.configuration.debate.agent_a_model} · B: ${run.configuration.debate.agent_b_model} · Judge: ${run.configuration.debate.judge_model}` : `Model: ${run.configuration.model}`} · Seed: {run.configuration.seed}
        {run.configuration.repetitions > 1 && ` · ${run.configuration.repetitions} repetitions, alternating A/B models`}
        · Batch size: {run.configuration.concurrency ?? 1} · Answer format: {run.configuration.output_format ?? 'text'}
        {' '}· Prompt: {run.prompt_version} · {run.shots ?? 0}-shot</p>
      {run.shared_prompt_version && <p className="hint">Shared instructions: {run.shared_prompt_version}
        {' '}· Parser: {run.answer_parser_version}</p>}
      {run.error && <p className="error">{run.error}</p>}
      {run.summary.repetition && <RepeatedDebateStats run={run} />}
      {comparison && <section aria-label="Baseline comparison" className="comparison">
        <h2>Single agent vs {resultFormat.toLowerCase()} {comparison.provisional && '· provisional'}</h2>
        <p>Same {comparison.total} questions · baseline {comparison.baseline_run_id.slice(0, 8)}</p>
        {unscored ? <>
          <p><strong>Selection agreement: {percent(comparison.agreement_rate)}</strong>
            {' '}· {comparison.unchanged} unchanged · {comparison.changed} changed</p>
          <p>{comparison.paired_valid} valid pairs · {comparison.invalid} invalid pairs
            {' '}· {comparison.pending} unfinished or request errors</p>
        </> : <>
        <div className="comparison-stats">
          <p>Single agent<br /><strong>{percent(comparison.baseline_accuracy)}</strong></p>
          <p>{resultFormat}<br /><strong>{percent(comparison.debate_accuracy)}</strong></p>
          <p>Change<br /><strong>{comparison.accuracy_change >= 0 ? '+' : ''}{(comparison.accuracy_change * 100).toFixed(1)} points</strong></p>
        </div>
        <p>{comparison.improved} wrong → correct · {comparison.regressed} correct → wrong
          · {comparison.pending} unfinished or request errors</p>
        </>}
        <p>Valid final answers: {percent(comparison.baseline_valid_rate)} single agent
          vs {percent(comparison.debate_valid_rate)} {resultFormat.toLowerCase()}.</p>
        <p className="hint">{unscored
          ? 'Agreement uses pairs with valid selections in both runs. Changes are not improvements or regressions.'
          : 'These scores use all selected questions, including invalid answers as wrong.'}
          {' '}Incomplete comparisons are provisional. Tokens: {comparison.baseline_tokens.toLocaleString()} single
          vs {comparison.debate_tokens.toLocaleString()} {resultFormat.toLowerCase()}. Summed request time:
          {(comparison.baseline_latency_ms / 1000).toFixed(1)}s vs {(comparison.debate_latency_ms / 1000).toFixed(1)}s.</p>
        <div className="table-scroll"><table>
          <caption>Results on the same questions</caption>
          <thead><tr><th>Question</th><th>Single agent</th><th>{resultFormat}</th><th>Change</th></tr></thead>
          <tbody>{comparison.rows.slice(comparisonPage * 25, (comparisonPage + 1) * 25).map(row =>
            <tr key={row.question_id}><td>{row.question_id}</td>
              <td>{row.baseline_answer || '—'} {!unscored && (row.baseline_correct ? '✓' : '✗')}</td>
              <td>{row.debate_answer || '—'} {!unscored && (row.debate_status === 'pending' || row.debate_status === 'error' ? '' : row.debate_correct ? '✓' : '✗')}</td>
              <td>{row.outcome.replaceAll('_', ' ')}</td></tr>)}</tbody>
        </table></div>
        {comparison.rows.length > 25 && <div className="evaluation-actions">
          <button type="button" disabled={comparisonPage === 0} onClick={() => setComparisonPage(p => p - 1)}>Previous comparisons</button>
          <span>Page {comparisonPage + 1} of {Math.ceil(comparison.rows.length / 25)}</span>
          <button type="button" disabled={(comparisonPage + 1) * 25 >= comparison.rows.length} onClick={() => setComparisonPage(p => p + 1)}>Next comparisons</button>
        </div>}
      </section>}
      <div className="evaluation-actions">
        {run.status === 'running' ? <button disabled={busy} type="button" onClick={() => act(async () => {
          const response = await request(`/${run.id}/pause`, {}); setNotice(response.message);
        })}>Pause after active questions</button> : run.status !== 'completed' &&
          <button disabled={busy} type="button" onClick={() => act(async () => {
            setRun(await request(`/${run.id}/resume`, {}));
          })}>{run.status === 'pending' ? 'Start prepared evaluation' : 'Resume unfinished questions'}</button>}
        <a href={`${apiUrl}${base}/${run.id}/export`} download>Download results JSON</a>
        <a href={`${apiUrl}${base}/${run.id}/sample`} download>Download question sample</a>
        <button type="button" disabled={busy} onClick={() => {
          setSourceRun(run.id); setSourceLimit(''); setCount(sampleSize(run)); setSeed(run.configuration.seed);
          setSubject(run.configuration.subjects.length === 1 ? run.configuration.subjects[0] : '');
          setNotice('This exact sample is selected for your next evaluation. Choose settings above, then prepare or start a new run.');
        }}>Use these questions for another run</button>
      </div>
      {isMultiAgent(run.mode) && Object.entries(run.active_debates || {}).map(([qid, turns]) =>
        <details key={`active-${qid}`}><summary>Active {run.configuration.repetitions > 1 ? 'repetition' : 'question'} {qid} · {turns.length} saved turns</summary>
          {turns.map(turn => <div key={turn.stage_id}><h3>Round {turn.round} · {turn.speaker}</h3>
            <p className="contribution">{turn.content}</p></div>)}
        </details>)}
      {run.mode === 'voting' && Object.entries(run.active_votes || {}).map(([qid, votes]) =>
        <p key={`active-votes-${qid}`}>Active question {qid} · {votes.length} / {run.configuration.agent_count} saved votes</p>)}
      <div className="table-scroll"><table>
        <caption>{unscored ? 'Selections by subject' : 'Accuracy by subject'}</caption>
        <thead><tr><th>Subject</th><th>Answered / selected</th>
          {unscored ? <><th>Position A</th><th>Position B</th><th>Valid selections</th></> : <><th>Correct</th><th>Accuracy</th></>}
        </tr></thead>
        <tbody>{Object.entries(run.summary.subjects).map(([name, s]) =>
          <tr key={name}><td>{name.replaceAll('_', ' ')}</td><td>{s.answered} / {s.total}</td>
            {unscored ? <><td>{s.selection_counts.A}</td><td>{s.selection_counts.B}</td><td>{percent(s.valid_rate)}</td></>
              : <><td>{s.correct}</td><td>{percent(s.accuracy)}</td></>}</tr>)}</tbody>
      </table></div>
      {run.results.length > 25 && <div className="evaluation-actions">
        <button type="button" disabled={resultPage === 0} onClick={() => setResultPage(p => p - 1)}>Previous answers</button>
        <span>Answers {resultPage * 25 + 1}–{Math.min((resultPage + 1) * 25, run.results.length)} of {run.results.length}</span>
        <button type="button" disabled={(resultPage + 1) * 25 >= run.results.length} onClick={() => setResultPage(p => p + 1)}>Next answers</button>
      </div>}
      {run.results.slice(resultPage * 25, (resultPage + 1) * 25).map(result => <details key={result.question_id}>
        <summary>{result.repetition
          ? `Repetition ${result.repetition} · A: ${result.agent_a_model} · B: ${result.agent_b_model}`
          : `Question ${result.question_id} · ${result.category}`} · {result.status === 'error'
          ? 'Request error' : result.status === 'invalid' ? 'Invalid answer' : unscored
            ? `Selected ${result.selected_option}${result.repetition && trialWinner(result) ? ` · Winner: ${trialWinner(result)}` : ''}`
            : result.correct ? 'Correct' : 'Incorrect'}</summary>
        <p className="contribution">{result.question}</p>
        <ol type="A">{result.options.map((option, i) => <li key={i}>{option}</li>)}</ol>
        <p>Selected: {result.selected_option || '—'}{!unscored && <> · Correct answer: {result.answer}</>}</p>
        {run.mode === 'voting' && <>
          <p>Vote totals: {Object.entries(result.vote_counts || {}).map(([option, total]) => `${option}: ${total}`).join(' · ') || 'No valid votes'}
            {' '}· Valid voters: {result.valid_vote_count ?? 0} / {run.configuration.agent_count}
            {result.tie_broken && ` · Tie between ${result.tied_options.join(', ')} resolved by seeded random choice`}</p>
          {result.votes?.map(vote => <details key={vote.agent_index}>
            <summary>Agent {vote.agent_index} · {vote.selected_option || vote.status}</summary>
            <p className="contribution">{vote.response || '(No visible response)'}</p>
            {vote.error && <p className="error">{vote.error}</p>}
          </details>)}
        </>}
        {run.mode === 'convergence' && result.resolution && <p>{result.resolution === 'agreement'
          ? 'Resolved by independent agreement. No judge was called.' : 'Initial disagreement led to debate and a judge decision.'}</p>}
        {comparison && (() => {
          const row = comparison.rows.find(row => row.question_id === result.question_id);
          return row && <><p>Baseline: {row.baseline_answer || '—'} · {row.outcome.replaceAll('_', ' ')}</p>
            <details><summary>Single-agent response</summary><p className="contribution">{row.baseline_response || '(No visible response)'}</p></details></>;
        })()}
        {result.turns?.length ? <>
          <p>A selected {result.agent_a_answer || '—'} · B selected {result.agent_b_answer || '—'}</p>
          {result.turns.map(turn => <div key={turn.stage_id} className="debate-turn">
            <h3>{turn.speaker === 'Judge' ? 'Judge' : `Round ${turn.round} · ${turn.speaker}`} · {turn.model}</h3>
            <p className="contribution">{turn.content || '(No visible response)'}</p>
            {!turn.valid && <p className="error">Invalid or incomplete turn</p>}
          </div>)}
          {result.error && <p className="error">{result.error}</p>}
        </> : <><p className="contribution">{result.response}</p>
          {result.error && <p className="error">{result.error}</p>}</>}
      </details>)}
    </article>}
  </section>;
}

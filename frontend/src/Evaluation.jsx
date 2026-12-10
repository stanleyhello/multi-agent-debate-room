/** MMLU evaluation page mounted by App.tsx at /mmlu-evaluation.
 * Coordinates dataset import, frozen samples, resumable runs and result inspection.
 * The API owns inference, scoring and persistence; this component polls saved state.
 */
import React, { useEffect, useRef, useState } from 'react';
import { useSavedRunLink } from './useSavedRunLink';
import DebateControls from './DebateControls';
import BenchmarkGuide from './BenchmarkGuide';
import { BenchmarkModeLabel, BenchmarkModeSelect } from './BenchmarkModeIcon';

const apiUrl = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');
const percent = value => value == null ? '—' : `${(value * 100).toFixed(1)}%`;
const isMultiAgent = mode => mode === 'debate' || mode === 'convergence' || mode === 'collaborative_convergence';
const hasComparison = mode => isMultiAgent(mode) || mode === 'voting';

const evaluationModes = [
  {
    value: 'single',
    label: 'Single agent',
    icon: 'mmlu-single',
    startLabel: 'Start single-agent test',
    description: 'One agent works through each question on its own. Its chosen option is the final answer.',
  },
  {
    value: 'debate',
    label: 'Debate',
    icon: 'debate',
    startLabel: 'Start debate evaluation',
    description: 'Two agents defend different answers. A judge reviews their arguments and can pick any original option.',
  },
  {
    value: 'convergence',
    label: 'Convergence',
    icon: 'convergence',
    startLabel: 'Start convergence evaluation',
    description: 'Two agents answer independently. If they agree, that answer stands. If they disagree, they debate and a judge decides.',
  },
  {
    value: 'collaborative_convergence',
    label: 'Collaborative Convergence',
    icon: 'collaborative-convergence',
    startLabel: 'Start collaboration test',
    description: 'Two agents answer independently and can revise their choices during discussion. If the rounds end without agreement, Agent A’s final answer stands.',
  },
  {
    value: 'voting',
    label: 'Voting',
    icon: 'voting',
    startLabel: 'Start voting evaluation',
    description: 'Several agents using the same model answer independently. The option with the most valid votes wins, with a tiebreaker when needed.',
  },
];
const findEvaluationMode = value => evaluationModes.find(mode => mode.value === value);
const exampleChoices = ['1/36', '1/18', '1/12', '1/11', '1/9', '5/36', '1/6', '2/11', '1/4', '5/11'];

function savedRunFormat(run, unscored) {
  const { mode, configuration } = run;
  if (run.judge_prompt_variant) return `Judge trial: ${run.judge_prompt_variant}`;
  if (mode === 'voting') return `Voting · ${configuration.agent_count} agents`;
  if (unscored && (mode === 'collaborative_convergence' || !isMultiAgent(mode))) return configuration.model;

  const format = findEvaluationMode(mode ?? 'single');
  return format?.value === 'single' ? `${format.label} · ${configuration.model}` : format?.label ?? configuration.model;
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
  const [count, setCount] = useState(unscored ? 50 : 500);
  const [seed, setSeed] = useState(42);
  const [subject, setSubject] = useState('');
  const [temperature, setTemperature] = useState(0);
  const [outputFormat, setOutputFormat] = useState('text');
  const [maxTokens, setMaxTokens] = useState(16384);
  const [concurrency, setConcurrency] = useState(5);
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
  const { linkedRunId, updateRunLink } = useSavedRunLink(run?.id, !unscored);
  const multiAgent = isMultiAgent(evaluationMode);
  const settingsReady = debate && settingsMode === evaluationMode;
  const maxCallsPerQuestion = 2 * (debate?.rounds ?? 0) + (evaluationMode === 'collaborative_convergence' ? 0 : 1);
  const currentMode = findEvaluationMode(evaluationMode);
  const savedMode = run && findEvaluationMode(run.mode ?? 'single');
  const currentModeIcon = unscored ? undefined : currentMode.icon;
  const savedModeIcon = unscored || run?.judge_prompt_variant ? undefined : savedMode?.icon;
  const baselineIcon = unscored ? undefined : findEvaluationMode('single').icon;
  const resultFormat = unscored && run?.mode === 'collaborative_convergence' ? 'Debate' : savedMode?.label ?? 'Debate';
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
    if (linkedRunId && selected.current !== linkedRunId) void act(() => openRun(linkedRunId));
  }, [linkedRunId]);
  useEffect(() => {
    if (!unscored || !questionSet) return;
    setSourceRun(''); setSourceLimit(''); setSubject(''); setCount(50);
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
  const baselineAvailable = !run?.archive_only || runs.some(saved => saved.id === run.baseline_run_id);
  useEffect(() => {
    let disposed = false;
    setComparison(null);
    if (hasComparison(run?.mode) && run.baseline_run_id && baselineAvailable) {
      request(`/${run.id}/comparison`).then(data => { if (!disposed) setComparison(data); })
        .catch(err => { if (!disposed) setError(err.message); });
    }
    return () => { disposed = true; };
  }, [run?.id, run?.status, run?.summary.answered, run?.summary.errors, baselineAvailable]);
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
    if (selected.current === id) {
      setRun(loaded);
      updateRunLink(id);
    }
  }

  async function start(event) {
    event.preventDefault();
    const prepare = event.nativeEvent.submitter?.value === 'prepare';
    await act(async () => {
      const created = await request(prepare ? '/prepare' : '', {
        model, count: Number(count), seed: Number(seed),
        subjects: subject ? [subject] : [], temperature: Number(temperature), max_tokens: Number(maxTokens),
        concurrency: Number(concurrency), ...(sourceRun ? { source_run_id: sourceRun } : {}),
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
      updateRunLink(created.id);
      await refresh();
      if (prepare) setNotice(`Prepared ${created.summary.total} unique questions. No model requests have started.`);
    });
  }

  return <section aria-label={unscored ? '50/50 evaluation' : 'MMLU evaluation'}>
    <h2 className="evaluation-title">{unscored ? '50/50 Evaluation' : 'MMLU Evaluation'}</h2>
    {unscored ? <p>Compare single-agent, debate, convergence, and independent voting on the same generated questions.
      Positions A and B are choices, not correct answers. Report selections and agreement, not accuracy.</p> :
    <>
      <p>Compare how one agent and groups answer the same MMLU-Pro multiple-choice questions. Score by accuracy.</p>
      <BenchmarkGuide modes={evaluationModes}>
        <p><strong>Illustrative question</strong></p>
        <p>Two fair six-sided dice are rolled. Given that at least one die shows a 4, what is the probability that the sum is 8?</p>
        <ol className="benchmark-example-choices" type="A">
          {exampleChoices.map(choice => <li key={choice}>{choice}</li>)}
        </ol>
      </BenchmarkGuide>
    </>}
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
      <label>Evaluation format
        <BenchmarkModeSelect icon={currentModeIcon}>
          <select aria-label="Evaluation format" value={evaluationMode} disabled={busy}
            onChange={e => setEvaluationMode(e.target.value)}>
            {evaluationModes.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
          </select>
        </BenchmarkModeSelect>
      </label>
      <label>Question sample<select aria-label="Question sample" value={sourceRun} disabled={busy}
        onChange={e => {
          const id = e.target.value;
          setSourceRun(id);
          setSourceLimit('');
          const source = runs.find(r => r.id === id);
          setCount(source?.summary.total ?? (unscored ? 50 : 500));
          setSeed(source?.configuration.seed ?? 42);
          setSubject(source?.configuration.subjects?.length === 1 ? source.configuration.subjects[0] : '');
        }}>
        <option value="">Create a new fixed sample</option>
        {runs.filter(r => !r.archive_only).map(r => <option key={r.id} value={r.id}>
          Reuse {r.summary.total} questions · {new Date(r.created_at).toLocaleString()} · {r.id.slice(0, 8)}
        </option>)}
      </select></label>
      {sourceRun && <label>Sample scope<select aria-label="Sample scope" value={sourceLimit} disabled={busy}
        onChange={e => {
          setSourceLimit(e.target.value);
          setCount(e.target.value ? Number(e.target.value) : runs.find(r => r.id === sourceRun).summary.total);
        }}>
        <option value="">Full saved sample</option>
        {runs.find(r => r.id === sourceRun)?.summary.total >= 10 && <option value="10">First 10 questions · pilot</option>}
      </select></label>}
      <p className="hint">{unscored ? 'New samples default to all 50 generated questions. ' : 'The baseline defaults to 500 unique questions. '}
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
        <label>Subject<select aria-label="Subject" value={subject} onChange={e => setSubject(e.target.value)} disabled={busy || Boolean(sourceRun)}>
          <option value="">All subjects</option>
          {subjects.map(s => <option key={s} value={s}>{s.replaceAll('_', ' ')}</option>)}
        </select></label>
        <label>Questions<input type="number" min="1" max={unscored
          ? (subject ? questionSet?.questions.filter(q => q.category === subject).length : 50) || 50
          : dataset?.test_count || 12032} required value={count}
          onChange={e => setCount(e.target.value)} disabled={busy || Boolean(sourceRun)} /></label>
        <label>Sample seed<input type="number" min="0" max="4294967295" required value={seed}
          onChange={e => setSeed(e.target.value)} disabled={busy || Boolean(sourceRun)} /></label>
        <label>Temperature<input type="number" min="0" max="2" step="0.1" required value={temperature}
          onChange={e => setTemperature(e.target.value)} disabled={busy} /></label>
        <label>Maximum output tokens<input type="number" min="128" max="32768" required value={maxTokens}
          onChange={e => setMaxTokens(e.target.value)} disabled={busy} /></label>
        <label>Batch size (concurrent questions)<input type="number" min="1" max="20" required value={concurrency}
          onChange={e => setConcurrency(e.target.value)} disabled={busy} /></label>
      </div>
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
        {evaluationMode !== 'collaborative_convergence' && <p className="hint">
          Independent openings use the single-agent {unscored ? 'assessment' : 'solving'} instructions.
          Custom role prompts apply to the other turns. All roles share answer-format instructions and parsing.
        </p>}
        {evaluationMode === 'collaborative_convergence' && <p className="hint">
          Agents start independently and can revise their answers after discussion.
          If they reach the round limit without agreeing, Agent A’s final choice is used.
        </p>}
        {evaluationMode === 'convergence' && <p>A and B choose independently from the same question and options.
          Neither sees the other’s initial answer. If they agree, that is the final answer and the judge is skipped.
          If they disagree, their openings become round 1 of the debate; the remaining rounds and judge work as usual.</p>}
        {evaluationMode === 'debate' && <p>A selects first. B sees only A’s letter and must select a different answer. Both defend their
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
          ? `2 model calls when agents agree; ${maxCallsPerQuestion} when they disagree, before retries.`
          : `${evaluationMode === 'collaborative_convergence' ? 'Up to ' : ''}${maxCallsPerQuestion} model calls per question before retries.`}
          {' '}Up to {count * maxCallsPerQuestion} calls for this sample. Output limit includes reasoning and
          applies to each call. There is no word limit. Transcript history counts as input, separately from
          the output limit. At most {concurrency} debates run at once.</p>}
      </>}
      <p className="hint">No solved examples are included. The seed selects test questions;
        it does not guarantee identical model responses. Batch size controls how many questions run at once.
        Starting a run uses your provider’s API credits.</p>
      <div className="evaluation-actions">
        <button disabled={busy || generating || (!dataset?.ready && !sourceRun) || (multiAgent && !settingsReady)} type="submit">
          <BenchmarkModeLabel icon={currentModeIcon}>{currentMode.startLabel}</BenchmarkModeLabel>
        </button>
        <button disabled={busy || generating || (!dataset?.ready && !sourceRun) || (multiAgent && !settingsReady)} type="submit" name="action" value="prepare">
          Prepare sample without running
        </button>
      </div>
    </form>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    <div className="saved-runs">
      <label>Saved evaluations
        <BenchmarkModeSelect icon={runs.some(saved => saved.id === run?.id) ? savedModeIcon : undefined}>
          <select aria-label="Saved evaluations" value={run?.id || ''} disabled={busy}
            onChange={e => e.target.value && act(() => openRun(e.target.value))}>
            <option value="">Choose a saved run</option>
            {runs.map(r => <option key={r.id} value={r.id}>
              {new Date(r.created_at).toLocaleString()} · {savedRunFormat(r, unscored)} · {r.summary.total} questions · {r.status}
            </option>)}
          </select>
        </BenchmarkModeSelect>
      </label>
      <button type="button" disabled={busy} onClick={() => act(refresh)}>Refresh saved runs</button>
    </div>
    {run && <article id={unscored ? undefined : "saved-run"} className="evaluation-results">
      <h2>Evaluation results</h2>
      {run.archive_only && <p className="hint">Imported from PostgreSQL · read-only archive</p>}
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
      {run.status === 'completed' && run.summary.total > 0 && <p>
        <strong>Sample accuracy: {percent(run.summary.sample_accuracy ?? run.summary.correct / run.summary.total)}</strong>
        {' '}· {run.summary.correct} of {run.summary.total} sampled questions correct
      </p>}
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
      <p className="hint">{isMultiAgent(run.mode) ? <>
        <BenchmarkModeLabel icon={savedModeIcon}>{resultFormat}</BenchmarkModeLabel>
        {': '}{run.configuration.debate.rounds} rounds · A: {run.configuration.debate.agent_a_model}
        {' · '}B: {run.configuration.debate.agent_b_model}
        {(unscored || run.mode !== 'collaborative_convergence') && <> · Judge: {run.configuration.debate.judge_model}</>}
      </> : <>
        {savedModeIcon && <><BenchmarkModeLabel icon={savedModeIcon}>{savedMode.label}</BenchmarkModeLabel>{' · '}</>}
        Model: {run.configuration.model}
      </>} · Seed: {run.configuration.seed}
        · Batch size: {run.configuration.concurrency ?? 1} · Answer format: {run.configuration.output_format ?? 'text'}
        {' '}· Prompt: {run.prompt_version} · {run.shots ?? 0}-shot</p>
      {run.shared_prompt_version && <p className="hint">Shared instructions: {run.shared_prompt_version}
        {' '}· Parser: {run.answer_parser_version}</p>}
      {run.error && <p className="error">{run.error}</p>}
      {comparison && <section aria-label="Baseline comparison" className="comparison">
        <h2>
          <BenchmarkModeLabel icon={baselineIcon}>Single agent</BenchmarkModeLabel>
          {' vs '}
          <BenchmarkModeLabel icon={savedModeIcon}>{resultFormat.toLowerCase()}</BenchmarkModeLabel>
          {comparison.provisional && ' · provisional'}
        </h2>
        <p>Same {comparison.total} questions · baseline {comparison.baseline_run_id.slice(0, 8)}</p>
        {unscored ? <>
          <p><strong>Selection agreement: {percent(comparison.agreement_rate)}</strong>
            {' '}· {comparison.unchanged} unchanged · {comparison.changed} changed</p>
          <p>{comparison.paired_valid} valid pairs · {comparison.invalid} invalid pairs
            {' '}· {comparison.pending} unfinished or request errors</p>
        </> : <>
        <div className="comparison-stats">
          <p><BenchmarkModeLabel icon={baselineIcon}>Single agent</BenchmarkModeLabel><br />
            <strong>{percent(comparison.baseline_accuracy)}</strong></p>
          <p><BenchmarkModeLabel icon={savedModeIcon}>{resultFormat}</BenchmarkModeLabel><br />
            <strong>{percent(comparison.debate_accuracy)}</strong></p>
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
          <thead><tr><th>Question</th>
            <th><BenchmarkModeLabel icon={baselineIcon}>Single agent</BenchmarkModeLabel></th>
            <th><BenchmarkModeLabel icon={savedModeIcon}>{resultFormat}</BenchmarkModeLabel></th>
            <th>Change</th></tr></thead>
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
        })}>{run.storage === 'postgres' && run.mode === 'voting'
          ? 'Pause after active votes' : 'Pause after active questions'}</button> : run.status !== 'completed' &&
          <button disabled={busy} type="button" onClick={() => act(async () => {
            const retryUncertain = run.status === 'needs_explicit_retry';
            setRun(await request(`/${run.id}/resume`, retryUncertain ? { retry_uncertain: true } : {}));
          })}>{run.status === 'pending' ? 'Start prepared evaluation' : run.status === 'needs_explicit_retry'
            ? 'Retry unresolved model calls' : 'Resume unfinished questions'}</button>}
        <a href={`${apiUrl}${base}/${run.id}/export`} download>Download results JSON</a>
        <a href={`${apiUrl}${base}/${run.id}/sample`} download>Download question sample</a>
        {!run.archive_only && <button type="button" disabled={busy} onClick={() => {
          setSourceRun(run.id); setSourceLimit(''); setCount(run.summary.total); setSeed(run.configuration.seed);
          setSubject(run.configuration.subjects.length === 1 ? run.configuration.subjects[0] : '');
          setNotice('This exact sample is selected for your next evaluation. Choose settings above, then prepare or start a new run.');
        }}>Use these questions for another run</button>}
      </div>
      {isMultiAgent(run.mode) && Object.entries(run.active_debates || {}).map(([qid, turns]) =>
        <details key={`active-${qid}`}><summary>Active question {qid} · {turns.length} saved turns</summary>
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
        <summary>Question {result.question_id} · {result.category} · {result.status === 'error'
          ? 'Request error' : result.status === 'invalid' ? 'Invalid answer' : unscored
            ? `Selected ${result.selected_option}` : result.correct ? 'Correct' : 'Incorrect'}</summary>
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
            <details>
              <summary><BenchmarkModeLabel icon={baselineIcon}>Single-agent response</BenchmarkModeLabel></summary>
              <p className="contribution">{row.baseline_response || '(No visible response)'}</p>
            </details></>;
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

import { archiveRequest, forecastCard, mmluCard, type EvaluationCard, type EvaluationFormat, type ForecastRun, type MmluRun } from './archiveEvaluations';

type Fields = [string, string | number | null | undefined][];
type QuestionStatus = 'correct' | 'incorrect' | 'scored' | 'invalid' | 'error' | 'pending';

type SavedCall = {
  label: string;
  speaker?: string;
  model?: string;
  content?: string;
  error?: string;
  result?: string;
  tokens?: number;
  latency?: number;
};

export type ArchiveQuestion = {
  id: string;
  text: string;
  status: QuestionStatus;
  subject?: string;
  result: Fields;
  context?: Fields;
  options?: string[];
  notes?: string[];
  calls?: SavedCall[];
};

export type ArchiveBatch = {
  card: EvaluationCard;
  models: { label: string; model: string }[];
  keySettings: Fields;
  settings: Fields;
  metrics: Fields;
  questions: ArchiveQuestion[];
};

export const questionStatus = {
  correct: 'Correct', incorrect: 'Incorrect', scored: 'Scored', invalid: 'Invalid',
  error: 'Request error', pending: 'Pending',
};

type Usage = { total_tokens?: number };
type MmluQuestion = { question_id: number; question: string; category: string; options: string[] };
type Vote = {
  agent_index: number; model?: string; selected_option?: string; status: string;
  response?: string; error?: string; usage?: Usage; latency_ms?: number;
};
type Turn = {
  speaker: string; round?: number; model?: string; content?: string; selected_option?: string;
  valid?: boolean; usage?: Usage; latency_ms?: number;
};
type MmluResult = MmluQuestion & {
  status: 'error' | 'invalid' | 'answered'; selected_option?: string; answer?: string; correct?: boolean;
  error?: string; response?: string; usage?: Usage; latency_ms?: number; votes?: Vote[];
  turns?: Turn[]; agent_a_answer?: string; agent_b_answer?: string; resolution?: string;
  vote_counts?: Record<string, number>; tie_broken?: boolean; tied_options?: string[];
};
type MmluDetail = MmluRun & {
  dataset?: string; revision?: string; split?: string; sample_id?: string; sample_sha256?: string;
  prompt_version?: string; shared_prompt_version?: string; answer_parser_version?: string;
  configuration: MmluRun['configuration'] & { seed?: number; output_format?: string; concurrency?: number };
  summary: MmluRun['summary'] & { invalid?: number; total_tokens?: number; truncated?: number };
  results: MmluResult[];
  active_debates?: Record<string, Turn[]>;
  active_votes?: Record<string, Vote[]>;
};

type ForecastQuestion = {
  item_id: string; question: string; status: string; outcome?: number | null; brier?: number | null;
  probability?: number | null; background?: string; forecast_date?: string; resolution_criteria?: string;
  evidence_cutoff?: string; explanation?: (string | null)[]; initial_explanations?: (string | null)[];
  initial_forecasts?: (number | null)[]; revised_forecasts?: (number | null)[]; initial_mean?: number | null;
  stop_reason?: string;
};
type ForecastAttempt = {
  item_id: string; agent?: number; stage?: string; attempt_number?: number; status: string;
  probability?: number | null; explanation?: string; error?: string; exception_type?: string;
  metadata?: { finish_reason?: string }; usage?: Usage; latency_ms?: number;
};
type ForecastDetail = ForecastRun & {
  manifest_hash?: string; split?: string; protocol?: string;
  provider_routing?: { order?: string[] };
  configuration: ForecastRun['configuration'] & { reasoning_effort?: string | null };
  summary: ForecastRun['summary'] & {
    known_cost_usd?: number; cost_missing_calls?: number; model_call_attempts?: number; total_tokens?: number;
  };
  results: ForecastQuestion[];
  attempts?: ForecastAttempt[];
};

const percent = (value?: number | null) => value == null ? undefined : `${(value * 100).toFixed(1)}%`;
const words = (value: string) => value.replace(/_/g, ' ');
const finiteText = (value: number, digits: number) => value == null ? undefined : value.toFixed(digits);

function mmluQuestion(question: MmluQuestion, saved: MmluResult | undefined, run: MmluDetail): ArchiveQuestion {
  const id = String(question.question_id);
  const votes = saved?.votes ?? run.active_votes?.[id] ?? [];
  const turns = saved?.turns ?? run.active_debates?.[id] ?? [];
  const status = saved?.status === 'answered' ? (saved.correct ? 'correct' : 'incorrect') : saved?.status ?? 'pending';
  const calls: SavedCall[] = votes.map(vote => ({
    label: `Agent ${vote.agent_index}`, model: vote.model, result: vote.selected_option ?? words(vote.status),
    content: vote.response, error: vote.error, tokens: vote.usage?.total_tokens, latency: vote.latency_ms,
  }));
  for (const turn of turns) {
    calls.push({
      label: turn.speaker === 'Judge' || turn.round == null ? turn.speaker : `Round ${turn.round} · ${turn.speaker}`,
      speaker: turn.speaker, model: turn.model, content: turn.content, result: turn.selected_option, error: turn.valid === false ? 'Invalid or incomplete turn' : undefined,
      tokens: turn.usage?.total_tokens, latency: turn.latency_ms,
    });
  }
  if (!calls.length && saved?.response) {
    calls.push({ label: 'Model response', content: saved.response, tokens: saved.usage?.total_tokens, latency: saved.latency_ms });
  }
  const resolution = {
    agreement: 'Resolved by initial agreement.',
    judge: 'Resolved by the judge.',
    collaborative_consensus: 'Resolved by consensus after collaboration.',
    fallback_to_agent_a: 'Used Agent A’s choice after collaboration.',
  }[saved?.resolution];
  const notes = [
    resolution,
    saved?.vote_counts ? `Votes · ${Object.entries(saved.vote_counts).map(([choice, total]) => `${choice}: ${total}`).join(' · ') || 'No valid votes'}` : null,
    saved?.tie_broken ? `Seeded tie-break · ${saved.tied_options?.join(', ') || 'tied choices'}` : null,
    saved?.error,
  ].filter(Boolean);
  return {
    id, text: question.question, subject: question.category, status, options: question.options, notes, calls,
    result: [['Selected', saved?.selected_option], ['Correct answer', saved?.answer]],
    context: [['Agent A selected', saved?.agent_a_answer], ['Agent B selected', saved?.agent_b_answer]],
  };
}

async function loadMmluBatch(path: string, signal: AbortSignal): Promise<ArchiveBatch> {
  const run = await archiveRequest<MmluDetail>(path, signal);
  // The detail response omits pending questions. The sample supplies the complete question order.
  const sample = run.results.length < run.summary.total
    ? await archiveRequest<{ questions: MmluQuestion[] }>(`${path}/sample`, signal)
    : undefined;
  const results = new Map(run.results.map(result => [result.question_id, result]));
  const { configuration: config, summary } = run;
  const debate = config.debate;
  return {
    card: mmluCard(run),
    models: debate ? [
      { label: 'Agent A', model: debate.agent_a_model },
      { label: 'Agent B', model: debate.agent_b_model },
      { label: 'Judge', model: debate.judge_model },
    ] : [{ label: run.mode === 'voting' ? 'Voting model' : 'Model', model: config.model }],
    keySettings: [
      ['Sample seed', config.seed?.toString()], ['Max output tokens', config.max_tokens],
      ['Temperature', config.temperature], ['Answer format', config.output_format ?? 'text'],
    ],
    settings: [
      ['Agents', config.agent_count], ['Rounds', debate?.rounds], ['Concurrency', config.concurrency],
      ['Dataset', run.dataset], ['Split', run.split], ['Dataset revision', run.revision],
      ['Sample ID', run.sample_id ?? run.sample_sha256], ['Prompt version', run.prompt_version],
      ['Shared prompt version', run.shared_prompt_version], ['Parser version', run.answer_parser_version],
      ['Recorded tokens', summary.total_tokens], ['Output limits hit', summary.truncated],
    ],
    metrics: [
      ['Sample accuracy', run.status === 'completed' ? percent(summary.sample_accuracy ?? (summary.total ? summary.correct / summary.total : null)) : null],
      ['Correct', `${summary.correct} of ${summary.total}`], ['Invalid answers', summary.invalid],
      ['Request errors', summary.errors],
    ],
    questions: (sample?.questions ?? run.results).map(question => mmluQuestion(question, results.get(question.question_id), run)),
  };
}

function forecastQuestion(question: ForecastQuestion, attempts: ForecastAttempt[]): ArchiveQuestion {
  const status = question.status === 'answered' ? 'scored' :
    question.status === 'invalid' ? 'invalid' :
      question.status === 'error' || attempts.some(attempt => attempt.status === 'error') ? 'error' : 'pending';
  const calls: SavedCall[] = attempts.map(attempt => ({
    label: [
      attempt.agent == null ? 'Model call' : `Agent ${attempt.agent + 1}`,
      attempt.stage && words(attempt.stage), attempt.attempt_number && `Attempt ${attempt.attempt_number}`,
    ].filter(Boolean).join(' · '),
    content: attempt.explanation, result: percent(attempt.probability) ?? words(attempt.status),
    error: attempt.metadata?.finish_reason === 'length'
      ? 'Output token limit reached'
      : attempt.error ?? attempt.exception_type,
    tokens: attempt.usage?.total_tokens, latency: attempt.latency_ms,
  }));
  if (!calls.length) {
    // Some older exports have explanations only on the aggregate result.
    for (const [i, explanation] of (question.initial_explanations ?? []).entries()) {
      calls.push({ label: `Agent ${i + 1} · initial`, content: explanation, result: percent(question.initial_forecasts?.[i]) });
    }
    for (const [i, explanation] of (question.explanation ?? []).entries()) {
      calls.push({
        label: `Agent ${i + 1}${question.revised_forecasts ? ' · revised' : ''}`, content: explanation,
        result: percent((question.revised_forecasts ?? question.initial_forecasts)?.[i]),
      });
    }
  }
  return {
    id: question.item_id, text: question.question, status, calls,
    result: [
      ['Probability', percent(question.probability)], ['Outcome', question.outcome == null ? null : question.outcome === 1 ? 'Yes' : 'No'],
      ['Brier', finiteText(question.brier, 4)],
    ],
    context: [
      ['Forecast date', question.forecast_date], ['Evidence cutoff', question.evidence_cutoff],
      ['Background', question.background], ['Resolution criteria', question.resolution_criteria],
      ['Initial mean', percent(question.initial_mean)], ['Stop reason', question.stop_reason && words(question.stop_reason)],
    ],
  };
}

async function loadForecastBatch(path: string, signal: AbortSignal): Promise<ArchiveBatch> {
  const run = await archiveRequest<ForecastDetail>(path, signal);
  const attempts = new Map<string, ForecastAttempt[]>();
  for (const attempt of run.attempts ?? []) {
    if (!attempts.has(attempt.item_id)) attempts.set(attempt.item_id, []);
    attempts.get(attempt.item_id).push(attempt);
  }
  const { configuration: config, summary } = run;
  const scored = Math.round(summary.completion_rate * run.question_count);
  return {
    card: forecastCard(run),
    models: [{ label: 'Model', model: config.model }],
    keySettings: [
      ['Reasoning effort', config.reasoning_effort], ['Max output tokens', config.max_tokens],
      ['Temperature', config.temperature], ['Providers', run.provider_routing?.order?.join(', ')],
    ],
    settings: [
      ['Agents', config.agent_count ?? (config.engine === 'ensemble' ? 3 : 1)],
      ['Dataset', run.dataset], ['Split', run.split], ['Sample ID', run.manifest_hash], ['Protocol', run.protocol],
      ['Calls missing cost', summary.cost_missing_calls], ['Model calls', summary.model_call_attempts],
      ['Recorded tokens', summary.total_tokens],
    ],
    metrics: [
      ['Mean Brier', run.status === 'completed' ? finiteText(summary.mean_brier_completed, 4) : null],
      ['Scored', `${scored} of ${run.question_count}`], ['Invalid forecasts', summary.invalid_count],
      ['Recorded cost', summary.known_cost_usd == null ? null : `$${summary.known_cost_usd.toFixed(4)}`],
    ],
    questions: run.results.map(question => forecastQuestion(question, attempts.get(question.item_id) ?? [])),
  };
}

export function batchPath(format: EvaluationFormat, runId: string) {
  const endpoint = format === 'mmlu' ? '/evaluations' : '/forecasting/runs';
  return `${endpoint}/${encodeURIComponent(runId)}`;
}

export function loadBatch(format: EvaluationFormat, runId: string, signal: AbortSignal) {
  const path = batchPath(format, runId);
  return format === 'mmlu' ? loadMmluBatch(path, signal) : loadForecastBatch(path, signal);
}

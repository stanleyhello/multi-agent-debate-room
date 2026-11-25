import { getModelLabel } from '../debate';
import { apiUrl } from '../useDebate';

export type EvaluationFormat = 'mmlu' | 'forecasting';

type RunHeader = {
  id: string;
  created_at: string;
  status: string;
  configuration: { model: string; agent_count?: number; max_tokens?: number; temperature?: number | null };
};

export type MmluRun = RunHeader & {
  mode?: string;
  judge_prompt_variant?: string;
  configuration: RunHeader['configuration'] & {
    debate?: { rounds: number; agent_a_model: string; agent_b_model: string; judge_model: string };
  };
  summary: { total: number; answered: number; errors?: number; correct: number; sample_accuracy?: number | null };
};

export type ForecastRun = RunHeader & {
  dataset: string;
  question_count: number;
  configuration: RunHeader['configuration'] & { engine: string };
  summary: { mean_brier_completed: number | null; completion_rate: number; invalid_count: number };
};

export type EvaluationCard = {
  format: EvaluationFormat;
  id: string;
  date: string;
  mode: string;
  model: string;
  status: string;
  total: number;
  score: string | null;
  metric: string;
  coverage: string;
  evaluationHref: string;
};

const count = (value: number, name: string) => `${value} ${name}${value === 1 ? '' : 's'}`;
const modelLabel = (model: string) => getModelLabel(model)?.replace(/^openrouter\//, '');

function mmluMode(run: MmluRun) {
  if (run.judge_prompt_variant) return `Judge trial · ${run.judge_prompt_variant.replace(/_/g, ' ')}`;
  const { agent_count, debate } = run.configuration;
  if (run.mode === 'voting') return agent_count ? `Voting · ${count(agent_count, 'agent')}` : 'Voting';
  if (run.mode === 'debate' || run.mode === 'convergence' || run.mode === 'collaborative_convergence') {
    const label = { debate: 'Debate', convergence: 'Convergence', collaborative_convergence: 'Collaborative convergence' }[run.mode];
    return debate?.rounds == null ? label : `${label} · ${count(debate.rounds, 'round')}`;
  }
  return 'Single agent';
}

export function mmluCard(run: MmluRun): EvaluationCard {
  const { summary, configuration } = run;
  const { total, correct } = summary;
  const accuracy = summary.sample_accuracy ?? (total ? correct / total : null);
  const debate = configuration.debate;
  const models = debate
    ? [...new Set([debate.agent_a_model, debate.agent_b_model, debate.judge_model].filter(Boolean))]
    : [configuration.model];
  const processed = Math.min(total, summary.answered + (summary.errors ?? 0));
  return {
    format: 'mmlu', id: run.id, date: run.created_at, status: run.status, total,
    mode: mmluMode(run), model: models.map(modelLabel).filter(Boolean).join(' · '),
    score: run.status === 'completed' && accuracy != null ? `${(accuracy * 100).toFixed(1)}%` : null,
    metric: 'Sample accuracy',
    coverage: run.status === 'completed' ? `${correct} of ${total} correct` : `${processed} of ${total} processed`,
    evaluationHref: `/mmlu-evaluation?run=${encodeURIComponent(run.id)}#saved-run`,
  };
}

export function forecastCard(run: ForecastRun): EvaluationCard {
  const { engine, agent_count, model } = run.configuration;
  const total = run.question_count;
  const scored = Math.round(run.summary.completion_rate * total);
  const brier = run.summary.mean_brier_completed;
  const mode = {
    single: 'Single agent', average: 'Average', ensemble: 'Average', revision_average: 'Revision + Average',
    single_improved: 'Single agent (improved)', independent_decomposition: 'Independent decomposition',
    sequential_decomposition: 'Sequential decomposition',
  }[engine] ?? engine.replace(/_/g, ' ');
  return {
    format: 'forecasting', id: run.id, date: run.created_at, status: run.status, total,
    mode: agent_count > 1 ? `${mode} · ${count(agent_count, 'agent')}` : mode, model: modelLabel(model) ?? '',
    score: run.status === 'completed' && brier != null ? brier.toFixed(4) : null,
    metric: 'Mean Brier',
    coverage: run.status === 'completed'
      ? `${scored} of ${total} scored`
      : `${scored + run.summary.invalid_count} of ${total} processed`,
    evaluationHref: `/forecasting-evaluation?run=${encodeURIComponent(run.id)}#saved-run`,
  };
}

export function evaluationStatusLabel(status: string) {
  return { pending: 'Prepared', needs_explicit_retry: 'Retry needed' }[status] ?? status.replace(/_/g, ' ');
}

export class ArchiveRequestError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`);
  }
}

export async function archiveRequest<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(`${apiUrl}${path}`, { signal });
  if (!response.ok) throw new ArchiveRequestError(response.status);
  return response.json();
}

export async function loadEvaluationCards(format: EvaluationFormat, signal: AbortSignal) {
  if (format === 'mmlu') return (await archiveRequest<MmluRun[]>('/evaluations', signal)).map(mmluCard);
  const { runs } = await archiveRequest<{ runs: ForecastRun[] }>('/forecasting', signal);
  return runs.filter(run => run.dataset === 'futuresearch-ai/BTF-3').map(forecastCard);
}

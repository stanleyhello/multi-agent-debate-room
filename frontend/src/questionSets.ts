/*
File Name:   questionSets.ts
Feature:  Type definitions and utility functions for debate question sets

Created On:   11/10/2026
Created By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Generate services to generate and handle question sets for 50-50qs.tsx component.

Last Modified On: 11/20/2026
Last Modified By: Thane Thompson
AI Assistance Tool: Github Copilot using GPT-6 Astra.
Change volumne of questions able to be generated.
*/



import { isRecord } from './debate';

export const DEFAULT_QUESTION_COUNT = 8;
export const MAX_QUESTION_COUNT = 12_000;
export const GENERATION_BATCH_SIZE = 24;

export type DebateQuestion = {
  id: number;
  category: string;
  question: string;
  position_a: string;
  position_b: string;
  balance_rationale: string;
};

export type QuestionSet = {
  question_set_id: string;
  generated_at: string;
  model: string;
  questions: DebateQuestion[];
};

const fields = ['category', 'question', 'position_a', 'position_b', 'balance_rationale'] as const;

export function isQuestionSet(value: unknown, seen = new Set<string>()): value is QuestionSet {
  if (!isRecord(value)
    || typeof value.question_set_id !== 'string'
    || !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(value.question_set_id)
    || typeof value.generated_at !== 'string' || !Number.isFinite(Date.parse(value.generated_at))
    || typeof value.model !== 'string' || !value.model.trim()
    || !Array.isArray(value.questions) || value.questions.length < 1 || value.questions.length > MAX_QUESTION_COUNT) return false;
  for (const [index, question] of value.questions.entries()) {
    if (!isRecord(question) || question.id !== index + 1
      || !fields.every(field => typeof question[field] === 'string'
        && question[field].trim().length > 0 && question[field].length <= 1500)) return false;
    const text = String(question.question).normalize('NFKC').toLowerCase()
      .replace(/[^\p{L}\p{N}_]+/gu, ' ').trim();
    if (!text || seen.has(text) || question.position_a === question.position_b) return false;
    seen.add(text);
  }
  return true;
}

function csvCell(value: string | number): string {
  let text = String(value);
  if (/^(?:[\t\r\n]|[\s\x00-\x1f]*[=+\-@])/.test(text)) text = `'${text}`;
  return `"${text.replace(/"/g, '""')}"`;
}

export function questionSetCsv(set: QuestionSet): string {
  const columns = ['question_set_id', 'generated_at', 'model', 'id', ...fields];
  const rows = set.questions.map(question => [
    set.question_set_id, set.generated_at, set.model, question.id,
    ...fields.map(field => question[field]),
  ].map(csvCell).join(','));
  return [columns.join(','), ...rows].join('\r\n') + '\r\n';
}

export function downloadQuestionSet(set: QuestionSet, format: 'csv' | 'json'): void {
  const data = format === 'csv' ? '\uFEFF' + questionSetCsv(set) : JSON.stringify(set, null, 2);
  const blob = new Blob([data], { type: format === 'csv' ? 'text/csv;charset=utf-8' : 'application/json;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  const timestamp = new Date(set.generated_at).toISOString().replace(/[-:]/g, '').replace('T', '_').slice(0, 15);
  link.href = url;
  link.download = `debate_questions_${timestamp}.${format}`;
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

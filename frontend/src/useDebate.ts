/**
 * Generative AI Code Citation
 * This code was generated with the help of Claude Code.  
 * This transcript (availabile in docs/genai_prompts/task_101_claude_prompts.md) 
 * documents the GenAI interaction that led to my code. * 
 */

import { useEffect, useRef, useState } from 'react';
import { DebateConfiguration, DebateMessage, isRecord, parseUsage } from './debate';

export const apiUrl = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');
type DebatePhase = 'idle' | 'running' | 'completed' | 'error';
export type SaveStatus = 'saved' | 'failed' | null;

export function useDebate() {
  const [configuration, setConfiguration] = useState<DebateConfiguration | null>(null);
  const [messages, setMessages] = useState<DebateMessage[]>([]);
  const [phase, setPhase] = useState<DebatePhase>('idle');
  const [status, setStatus] = useState('Enter a question to begin.');
  const [error, setError] = useState('');
  const [saveStatus, setSaveStatus] = useState<SaveStatus>(null);
  const activeRequest = useRef<AbortController | null>(null);

  useEffect(() => () => {
    activeRequest.current?.abort();
    activeRequest.current = null;
  }, []);

  async function start(settings: DebateConfiguration) {
    if (activeRequest.current) return;
    const controller = new AbortController();
    activeRequest.current = controller;
    const snapshot = { ...settings };
    setConfiguration(snapshot);
    setPhase('running');
    setMessages([]);
    setError('');
    setSaveStatus(null);
    setStatus('Starting debate…');
    let finished = false;
    try {
      const response = await fetch(`${apiUrl}/debate`, {
        method: 'POST',
        signal: controller.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question: snapshot.question.trim(),
          rounds: Number(snapshot.rounds),
          agent_a_model: snapshot.agentAModel,
          agent_b_model: snapshot.agentBModel,
          judge_model: snapshot.judgeModel,
          argument_word_limit: Number(snapshot.argumentWordLimit),
          first_speaker: snapshot.firstSpeaker,
          custom_agent_a_prompt: snapshot.customAgentAPrompt.trim(),
          custom_agent_b_prompt: snapshot.customAgentBPrompt.trim(),
          custom_judge_prompt: snapshot.customJudgePrompt.trim(),
        }),
      });
      if (!response.ok) {
        const text = await response.text();
        let detail = `Could not start debate (HTTP ${response.status}).`;
        try {
          const body: unknown = JSON.parse(text);
          if (isRecord(body) && typeof body.detail === 'string') detail = body.detail;
        } catch {
          // Non-JSON server errors still surface the HTTP status.
        }
        throw new Error(detail);
      }
      if (!response.body) throw new Error('The backend returned no debate stream.');
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let pending = '';

      function receive(line: string) {
        if (!line.trim() || controller.signal.aborted) return;
        const item: unknown = JSON.parse(line);
        if (!isRecord(item)) throw new Error('The backend returned an invalid debate event.');
        if (item.type === 'message') {
          const { speaker, round, model, content } = item;
          if (typeof speaker !== 'string' || typeof content !== 'string'
            || (round != null && typeof round !== 'number')
            || (model !== undefined && typeof model !== 'string')) {
            throw new Error('The backend returned an invalid debate message.');
          }
          const message: DebateMessage = { speaker, content, usage: parseUsage(item.usage) };
          if (typeof round === 'number') message.round = round;
          if (typeof model === 'string') message.model = model;
          setMessages(previous => [...previous, message]);
        } else if (item.type === 'status') {
          if (typeof item.speaker !== 'string') throw new Error('The backend returned an invalid debate status.');
          setStatus(item.speaker === 'Judge'
            ? 'The judge is reviewing the debate…'
            : `Round ${item.round} of ${snapshot.rounds}: ${item.speaker} responding…`);
        } else if (item.type === 'waiting' || item.type === 'error') {
          if (typeof item.message !== 'string') throw new Error('The backend returned an invalid debate notification.');
          if (item.type === 'error') throw new Error(item.message);
          setStatus(item.message);
        } else if (item.type === 'saved') {
          if (typeof item.ok !== 'boolean') throw new Error('The backend returned an invalid save status.');
          setSaveStatus(item.ok ? 'saved' : 'failed');
        } else if (item.type === 'done') {
          finished = true;
        } else {
          throw new Error('The backend returned an unknown debate event.');
        }
      }

      try {
        while (true) {
          const { value, done } = await reader.read();
          pending += decoder.decode(value, { stream: !done });
          const lines = pending.split('\n');
          pending = lines.pop() ?? '';
          lines.forEach(receive);
          if (done) break;
        }
        if (pending.trim()) receive(pending);
        if (!finished) throw new Error('The connection ended before the debate finished. You can start a new debate.');
      } finally {
        await reader.cancel().catch(error => {
          if (!controller.signal.aborted) console.warn('Unable to cancel the debate stream:', error);
        });
        reader.releaseLock();
      }
      if (!controller.signal.aborted) {
        setPhase('completed');
        setStatus('Debate complete.');
      }
    } catch (err) {
      if (controller.signal.aborted) return;
      setError(err instanceof Error ? err.message : 'Unable to connect to the backend.');
      setStatus('Debate stopped. Completed responses remain below.');
      setPhase('error');
    } finally {
      if (activeRequest.current === controller) activeRequest.current = null;
    }
  }

  return { configuration, messages, phase, running: phase === 'running', status, error, saveStatus, start };
}

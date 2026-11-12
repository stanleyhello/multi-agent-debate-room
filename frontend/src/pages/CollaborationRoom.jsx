import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import DebateControls from '../DebateControls';
import { AVAILABLE_MODELS } from '../debate';

const apiUrl = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');

export default function CollaborativeRoom() {
    const [question, setQuestion] = useState('');
    const [messages, setMessages] = useState([]);
    const [status, setStatus] = useState('idle'); // idle, running, completed, error
    const [resolution, setResolution] = useState(null);
    const [error, setError] = useState('');

    const [debateConfig, setDebateConfig] = useState({
        rounds: 3,
        first_speaker: 'Agent A',
        agent_a_model: AVAILABLE_MODELS[0].id,
        agent_b_model: AVAILABLE_MODELS[0].id,
        custom_agent_a_prompt: '',
        custom_agent_b_prompt: ''
    });

    async function startCollaboration(e) {
        e.preventDefault();
        if (!question.trim()) return;

        const defaultAgentAPrompt =
            "You are Agent A in a collaborative convergence session. " +
            "Your task is to reach a unified, shared prose conclusion with Agent B. " +
            "In each round, review Agent B's reasoning, explicitly state whether you agree or disagree with their points, " +
            "and synthesize a shared solution. Converge your answers to form the most accurate, realistic, and well-supported conclusion possible.";

        const defaultAgentBPrompt =
            "You are Agent B in a collaborative convergence session. " +
            "Your task is to reach a unified, shared prose conclusion with Agent A. " +
            "In each round, review Agent A's reasoning, explicitly state whether you agree or disagree with their points, " +
            "and synthesize a shared solution. Converge your answers to form the most accurate, realistic, and well-supported conclusion possible.";

        setMessages([]);
        setResolution(null);
        setStatus('running');
        setError('');

        try {
            const response = await fetch(`${apiUrl}/debate`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    question: question.trim(),
                    mode: 'collaborative_open',
                    rounds: Number(debateConfig.rounds),
                    first_speaker: debateConfig.first_speaker,
                    agent_a_model: debateConfig.agent_a_model,
                    agent_b_model: debateConfig.agent_b_model,
                    custom_agent_a_prompt: debateConfig.custom_agent_a_prompt || defaultAgentAPrompt,
                    custom_agent_b_prompt: debateConfig.custom_agent_b_prompt || defaultAgentBPrompt,
                    argument_word_limit: 300
                })
            });

            if (!response.ok) {
                throw new Error('Failed to start collaborative convergence session.');
            }

            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';

            while (true) {
                const { value, done } = await reader.read();
                if (done) break;

                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split('\n');
                buffer = lines.pop();

                for (const line of lines) {
                    if (!line.trim()) continue;
                    const event = JSON.parse(line);

                    if (event.type === 'message') {
                        setMessages(prev => [...prev, event]);
                    } else if (event.type === 'done') {
                        setResolution(event.resolution || 'completed');
                        setStatus('completed');
                    } else if (event.type === 'error' || event.type === 'invalid') {
                        setError(event.message);
                        setStatus('error');
                    }
                }
            }
        } catch (err) {
            setError(err.message);
            setStatus('error');
        }
    }

    return (
        <div className="app-page">
            <header>
                <p className="eyebrow">Collaborative Workspace</p>
                <h1>Collaborative Convergence Room</h1>
                <p>Ask any open question. Agents propose independent initial answers and discuss iteratively until reaching a shared consensus.</p>
            </header>

            <form onSubmit={startCollaboration}>
                <div className="page-fields">
                    <label>
                        Question / Proposition
                        <textarea
                            rows={4}
                            value={question}
                            onChange={e => setQuestion(e.target.value)}
                            placeholder="e.g., Should remote work be legally protected as a standard right?"
                            disabled={status === 'running'}
                            required
                        />
                    </label>
                </div>

                {/* Model and Round Selection Controls (Using DebateControls with showJudge={false}) */}
                <DebateControls
                    value={debateConfig}
                    onChange={patch => setDebateConfig(val => ({ ...val, ...patch }))}
                    models={AVAILABLE_MODELS}
                    disabled={status === 'running'}
                    idPrefix="collaborative"
                    showWordLimit={false}
                    showJudge={false}
                />

                <div className="page-actions" style={{ marginTop: '1.5rem' }}>
                    <button type="submit" disabled={status === 'running' || !question.trim()} className="page-button">
                        {status === 'running' ? 'Agents Collaborating…' : 'Start Collaboration'}
                    </button>
                </div>
            </form>

            {error && <p role="alert" className="error" style={{ marginTop: '1rem' }}>{error}</p>}
            <p role="status" aria-live="polite" className="status">
                {status === 'running'
                    ? 'Session in progress…'
                    : status === 'completed'
                        ? resolution === 'collaborative_consensus'
                            ? 'Consensus reached!'
                            : 'Max rounds completed without full consensus.'
                        : 'Ready to start.'}
            </p>

            {/* Live Transcript Output */}
            <div className="transcript" style={{ marginTop: '2rem' }}>
                {messages.map((msg, idx) => (
                    <article key={idx}>
                        <h2>Round {msg.round} · {msg.speaker} <span className="page-muted" style={{ fontWeight: 'normal' }}>({msg.model})</span></h2>
                        <p className="contribution">{msg.content}</p>
                    </article>
                ))}
            </div>

            <div className="page-actions" style={{ marginTop: '2rem' }}>
                <Link className="page-button page-button-secondary" to="/">Back to Home</Link>
            </div>
        </div>
    );
}
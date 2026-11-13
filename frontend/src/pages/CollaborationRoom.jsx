import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import DebateControls from '../DebateControls';
import { AVAILABLE_MODELS } from '../debate';
import content from '../content.json';

const apiUrl = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');

export default function CollaborativeRoom() {
    const [question, setQuestion] = useState('');
    const [messages, setMessages] = useState([]);
    const [status, setStatus] = useState('idle'); // idle, running, completed, error
    const [error, setError] = useState('');

    // Default debate configuration options matching enhanced debate rooms
    const [debateConfig, setDebateConfig] = useState({
        rounds: 3,
        firstSpeaker: 'Agent A',
        agentAModel: AVAILABLE_MODELS[0].id,
        agentBModel: AVAILABLE_MODELS[0].id,
        judgeModel: AVAILABLE_MODELS[0].id,
        customAgentAPrompt: '',
        customAgentBPrompt: '',
        customJudgePrompt: ''
    });

    async function startCollaboration(e) {
        e.preventDefault();
        if (!question.trim()) return;

        setMessages([]);
        setStatus('running');
        setError('');

        try {
            const response = await fetch(`${apiUrl}/debate`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    question: question.trim(),
                    mode: 'collaborative_convergence',
                    debate: {
                        rounds: Number(debateConfig.rounds),
                        first_speaker: debateConfig.firstSpeaker,
                        agent_a_model: debateConfig.agentAModel,
                        agent_b_model: debateConfig.agentBModel,
                        judge_model: debateConfig.judgeModel,
                        custom_agent_a_prompt: debateConfig.customAgentAPrompt || null,
                        custom_agent_b_prompt: debateConfig.customAgentBPrompt || null,
                        custom_judge_prompt: debateConfig.customJudgePrompt || null,
                        argument_word_limit: null
                    }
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
                buffer = lines.pop(); // Retain incomplete chunks in the buffer

                for (const line of lines) {
                    if (!line.trim()) continue;
                    const event = JSON.parse(line);

                    if (event.type === 'message') {
                        setMessages(prev => [...prev, event]);
                    } else if (event.type === 'done') {
                        setStatus('completed');
                    } else if (event.type === 'error') {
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

                {/* Model and Round Selection Controls */}
                <DebateControls
                    value={debateConfig}
                    onChange={patch => setDebateConfig(val => ({ ...val, ...patch }))}
                    models={AVAILABLE_MODELS}
                    disabled={status === 'running'}
                    idPrefix="collaborative"
                    showWordLimit={false}
                />

                <div className="page-actions" style={{ marginTop: '1.5rem' }}>
                    <button type="submit" disabled={status === 'running' || !question.trim()} className="page-button">
                        {status === 'running' ? 'Agents Collaborating…' : 'Start Collaboration'}
                    </button>
                </div>
            </form>

            {error && <p role="alert" className="error" style={{ marginTop: '1rem' }}>{error}</p>}
            <p role="status" aria-live="polite" className="status">
                {status === 'running' ? 'Session in progress…' : status === 'completed' ? 'Consensus reached / Session completed.' : 'Ready to start.'}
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
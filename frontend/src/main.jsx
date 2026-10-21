import React, { useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

const apiUrl = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');

function App() {
  const [question, setQuestion] = useState('');
  const [rounds, setRounds] = useState(3);
  const [messages, setMessages] = useState([]);
  const [running, setRunning] = useState(false);
  const [status, setStatus] = useState('Enter a question to begin.');
  const [error, setError] = useState('');
  const active = useRef(false);

  async function startDebate(e) {
    e.preventDefault();
    if (active.current || !question.trim()) return;
    active.current = true;
    setRunning(true);
    setMessages([]);
    setError('');
    setStatus('Starting debate…');
    let finished = false;
    try {
      const response = await fetch(`${apiUrl}/debate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: question.trim(), rounds: Number(rounds) }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(typeof body.detail === 'string' ? body.detail : `Could not start debate (HTTP ${response.status}).`);
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let pending = '';
      function receive(line) {
        if (!line.trim()) return;
        const item = JSON.parse(line);
        if (item.type === 'message') setMessages(previous => [...previous, item]);
        if (item.type === 'status') setStatus(item.speaker === 'Judge'
          ? 'The judge is reviewing the debate…'
          : `Round ${item.round} of ${rounds}: ${item.speaker} responding…`);
        if (item.type === 'waiting') setStatus(item.message);
        if (item.type === 'error') throw new Error(item.message);
        if (item.type === 'done') { finished = true; setStatus('Debate complete.'); }
      }
      try {
        while (true) {
          const { value, done } = await reader.read();
          pending += decoder.decode(value, { stream: !done });
          const lines = pending.split('\n');
          pending = lines.pop();
          lines.forEach(receive);
          if (done) break;
        }
        if (pending.trim()) receive(pending);
        if (!finished) throw new Error('The connection ended before the debate finished. You can start a new debate.');
      } finally {
        await reader.cancel().catch(() => {});
        reader.releaseLock();
      }
    } catch (err) {
      setError(err.message || 'Unable to connect to the backend.');
      setStatus('Debate stopped. Completed responses remain below.');
    } finally {
      active.current = false;
      setRunning(false);
    }
  }

  return <main>
    <header>
      <p className="eyebrow">GPT-6 LUNA · OPENAI</p>
      <h1>Debate Room</h1>
      <p>Two opposing advocates. One independent judge.</p>
    </header>
    <form onSubmit={startDebate}>
      <label htmlFor="question">Question or proposition</label>
      <textarea id="question" value={question} onChange={e => setQuestion(e.target.value)}
        placeholder="Should cities make public transport free?" rows={4} maxLength={10000}
        required disabled={running} />
      <div className="controls">
        <label htmlFor="rounds">Rounds
          <input id="rounds" type="number" min="1" max="20" step="1" required
            value={rounds} onChange={e => setRounds(e.target.value)} disabled={running} />
        </label>
        <button type="submit" disabled={running || !question.trim()}>
          {running ? 'Debating…' : 'Start debate'}
        </button>
      </div>
      <p className="hint">Each round: Agent A argues for, then Agent B argues against. Arguments use the word limit set in the backend.</p>
    </form>
    <p role="status" aria-live="polite" className="status">{status}</p>
    {error && <p role="alert" className="error">{error}</p>}
    <section aria-label="Debate transcript" className="transcript">
      {messages.map((message, index) => <article key={index} className={message.speaker === 'Judge' ? 'verdict' : ''}>
        <h2>{message.speaker === 'Judge' ? 'Judge’s verdict' : `Round ${message.round} · ${message.speaker}`}</h2>
        <p className="contribution">{message.content}</p>
      </article>)}
    </section>
  </main>;
}

createRoot(document.getElementById('root')).render(<App />);

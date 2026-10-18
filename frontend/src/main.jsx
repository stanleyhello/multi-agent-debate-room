import React, { useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

const apiUrl = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');
const llamaApiUrl = (import.meta.env.VITE_LLAMA_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');

function App() {
  const [status, setStatus] = useState('idle');
  const [message, setMessage] = useState('Ready to test the API connection.');
  const [chatMessages, setChatMessages] = useState([]);
  const [chatInput, setChatInput] = useState('');
  const [chatStatus, setChatStatus] = useState('idle');
  const [chatError, setChatError] = useState('');

  async function testConnection() {
    setStatus('loading');
    setMessage('Connecting…');
    try {
      const response = await fetch(`${apiUrl}/health`, { signal: AbortSignal.timeout(10000) });
      if (!response.ok) throw new Error(`API returned HTTP ${response.status}`);
      const body = await response.json();
      if (body.status !== 'ok') throw new Error('Unexpected health response');
      setStatus('success');
      setMessage('Success: API is healthy and connected.');
    } catch (error) {
      setStatus('error');
      setMessage(`Connection failed: ${error.message}. Try again.`);
    }
  }

  async function sendChatMessage(event) {
    event.preventDefault();
    const content = chatInput.trim();
    if (!content || chatStatus === 'loading') return;

    const nextMessages = [...chatMessages, { role: 'user', content }];
    setChatMessages(nextMessages);
    setChatInput('');
    setChatStatus('loading');
    setChatError('');

    try {
      const response = await fetch(`${llamaApiUrl}/chat/completions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ messages: nextMessages, max_tokens: 512, temperature: 0.7 }),
        signal: AbortSignal.timeout(70000),
      });
      const body = await response.json();
      if (!response.ok) {
        const detail = typeof body.detail === 'string' ? `: ${body.detail}` : '';
        throw new Error(`API returned HTTP ${response.status}${detail}`);
      }

      const assistantMessage = body.choices?.[0]?.message?.content;
      if (typeof assistantMessage !== 'string' || !assistantMessage.trim()) {
        throw new Error('The API returned an unexpected chat response');
      }
      setChatMessages([...nextMessages, { role: 'assistant', content: assistantMessage }]);
      setChatStatus('success');
    } catch (error) {
      setChatStatus('error');
      setChatError(`Chat request failed: ${error.message}. Try again.`);
    }
  }

  return <main>
    <h1>Multi-Agent Debate Room — Deployment Test</h1>
    <p>Test the connection from this frontend to the FastAPI service.</p>
    <button onClick={testConnection} disabled={status === 'loading'}>
      {status === 'loading' ? 'Connecting…' : 'Test API connection'}
    </button>
    <p role="status" aria-live="polite" className={status}>{message}</p>

    <section className="chat-section" aria-labelledby="llama-heading">
      <h2 id="llama-heading">GCP Llama API Test</h2>
      <p>Send a message to the Llama model through the debate orchestrator.</p>
      <ol className="chat-messages" aria-label="Conversation" aria-live="polite">
        {chatMessages.map((chatMessage, index) => <li
          className={`chat-message ${chatMessage.role}`}
          key={`${index}-${chatMessage.role}`}
        >
          <strong>{chatMessage.role === 'assistant' ? 'Llama' : 'You'}</strong>
          <p>{chatMessage.content}</p>
        </li>)}
        {chatMessages.length === 0 && <li className="chat-empty">Your conversation will appear here.</li>}
      </ol>
      <form className="chat-form" onSubmit={sendChatMessage}>
        <label htmlFor="llama-message">Message</label>
        <textarea
          id="llama-message"
          value={chatInput}
          onChange={event => setChatInput(event.target.value)}
          placeholder="Ask Llama something…"
          rows="3"
          disabled={chatStatus === 'loading'}
        />
        <button type="submit" disabled={chatStatus === 'loading' || !chatInput.trim()}>
          {chatStatus === 'loading' ? 'Sending…' : 'Send message'}
        </button>
      </form>
      {chatError && <p role="alert" className="error">{chatError}</p>}
      {chatStatus === 'success' && <p role="status" className="success">Reply received from Llama.</p>}
    </section>
  </main>;
}

createRoot(document.getElementById('root')).render(<App />);

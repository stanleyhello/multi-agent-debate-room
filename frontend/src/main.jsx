import React, { useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

const apiUrl = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8080').replace(/\/$/, '');

function App() {
  const [status, setStatus] = useState('idle');
  const [message, setMessage] = useState('Ready to test the API connection.');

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

  return <main>
    <h1>Multi-Agent Debate Room — Deployment Test</h1>
    <p>Test the connection from this frontend to the FastAPI service.</p>
    <button onClick={testConnection} disabled={status === 'loading'}>
      {status === 'loading' ? 'Connecting…' : 'Test API connection'}
    </button>
    <p role="status" aria-live="polite" className={status}>{message}</p>
  </main>;
}

createRoot(document.getElementById('root')).render(<App />);

// Generative AI Code Citation
// This code was generated with the help of Claude Code.  
// These transcripts (availabile in docs/genai_prompts/task_83_claude_prompts.md) 
// documents the GenAI interaction that led to my code.
import { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { apiUrl } from '../useDebate';
import { saveForecastingSession } from '../forecastingSession';

function Login() {
  const [pin, setPin] = useState('');
  const [error, setError] = useState('');
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError('');
    try {
      const response = await fetch(`${apiUrl}/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pin }),
      });
      if (!response.ok) {
        if (response.status === 429) {
          setError('Too many incorrect PIN attempts. Try again in a few minutes.');
        } else {
          setError(response.status === 401 ? 'Incorrect PIN.' : 'Login failed. Please try again.');
        }
        return;
      }
      const { forecasting_token, forecasting_expires_at } = await response.json();
      localStorage.setItem('authed', '1');
      saveForecastingSession(forecasting_token, forecasting_expires_at);
      navigate(searchParams.get('return') === 'forecasting' ? '/forecasting-evaluation' : '/', { replace: true });
    } catch {
      setError('Could not reach the server.');
    }
  };

  return (
    <div className="app-page">
      <header>
        <h1>Enter Pin</h1>
      </header>
      <article>
        <form onSubmit={handleSubmit}>
          <fieldset className="page-fields">
            <label htmlFor="login-pin">6-digit PIN
              <input className="page-input" id="login-pin" type="password" inputMode="numeric"
                pattern="[0-9]{6}" maxLength={6} autoComplete="off" value={pin}
                onChange={(e) => setPin(e.target.value)} required />
            </label>
            {error && <p role="alert" className="error">{error}</p>}
            <button type="submit">Continue</button>
          </fieldset>
        </form>
      </article>
    </div>
  );
}

export default Login;

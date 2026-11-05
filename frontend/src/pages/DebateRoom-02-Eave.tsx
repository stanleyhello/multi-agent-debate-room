import React, { useState } from 'react';
import DebateForm from '../components/DebateForm';
import DebateTranscript from '../components/DebateTranscript';
import SaveStatusBanner from '../components/SaveStatusBanner';
import { DEFAULT_CONFIGURATION } from '../debate';
import { useDebate } from '../useDebate';

export default function DebateRoom() {
  const [configuration, setConfiguration] = useState(DEFAULT_CONFIGURATION);
  const debate = useDebate();

  return (
    <div className="app-page debate-room">
      <header>
        <p className="eyebrow">CONFIGURABLE MULTI-AGENT ENGINE</p>
        <h1>Debate Room</h1>
        <p>Two opposing advocates. One independent judge.</p>
      </header>
      <DebateForm configuration={configuration} onChange={setConfiguration}
        onStart={() => { void debate.start(configuration); }} running={debate.running} />
      <p role="status" aria-live="polite" className="status">{debate.status}</p>
      {debate.error && <p role="alert" className="error">{debate.error}</p>}
      <DebateTranscript messages={debate.messages} />
      {debate.phase === 'completed' && <SaveStatusBanner status={debate.saveStatus} />}
    </div>
  );
}

import React, { createContext, useContext, useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import { DebateConfiguration, DEFAULT_CONFIGURATION } from '../debate';
import { useDebate } from '../useDebate';

type EnhancedDebateState = {
  configuration: DebateConfiguration;
  setConfiguration: (configuration: DebateConfiguration) => void;
  debate: ReturnType<typeof useDebate>;
  canAnalyze: boolean;
};

const EnhancedDebateContext = createContext<EnhancedDebateState | null>(null);

export function useEnhancedDebate() {
  const value = useContext(EnhancedDebateContext);
  if (!value) throw new Error('Enhanced debate pages must be rendered inside their workflow.');
  return value;
}

export default function EnhancedDebateLayout() {
  const [configuration, setConfiguration] = useState(DEFAULT_CONFIGURATION);
  const debate = useDebate();
  const canAnalyze = debate.phase === 'completed'
    && debate.messages.some(message => message.speaker === 'Judge' && message.content.trim());

  return (
    <EnhancedDebateContext.Provider value={{ configuration, setConfiguration, debate, canAnalyze }}>
      <div className="app-page debate-room">
        <nav aria-label="Enhanced debate steps">
          <ol className="workflow-steps">
            <li><NavLink to="/enhanced-debate/configuration">Configuration</NavLink></li>
            <li>{debate.configuration
              ? <NavLink to="/enhanced-debate/room">Debate Room</NavLink>
              : <span aria-disabled="true">Debate Room</span>}</li>
            <li>{canAnalyze
              ? <NavLink to="/enhanced-debate/analysis">Analysis</NavLink>
              : <span aria-disabled="true">Analysis</span>}</li>
          </ol>
        </nav>
        <Outlet />
      </div>
    </EnhancedDebateContext.Provider>
  );
}

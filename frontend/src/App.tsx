/*
File Name:   App.tsx
Feature:  Main application component with routing configuration

Created On:  Around 25 OCT 2026
Created By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Convert from one page HTML to React SPA struction.

Last Modified On: 11/10/2026
Last Modified By:  Thane Thompson
Change:  Change routing for 50-50 Question Test page.
*/


import React from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate, Outlet, useLocation } from 'react-router-dom';
import Layout from './components/Layout';
import Home from './pages/Home';
import About from './pages/About';
import EnhancedDebateLayout from './components/EnhancedDebateLayout';
import DebateConfiguration from './pages/EnhancedDebateRoom/DebateConfiguration';
import DebateRoomEnhanced from './pages/EnhancedDebateRoom/DebateRoomEnhanced';
import DebateAnalysis from './pages/EnhancedDebateRoom/DebateAnalysis';
import Findings from './pages/Findings';
import DebateArchive, { DebateArchiveDetail } from './pages/DebateArchive';
import ArchiveBatchDetails from './pages/ArchiveBatchDetails';
import FAQ from './pages/FAQ';
import Contact from './pages/Contact';
import DebateRoom from './pages/DebateRoom-02-Eave';
import Login from './pages/Login';
import FiftyFiftyQuestionTest from './pages/50-50QuestionTest';
import Evaluation from './Evaluation';
import Forecasting from './Forecasting';
import { AVAILABLE_MODELS } from './debate';
import './mmlu.css';
import CollaborationRoom from './pages/CollaborationRoom';

function LegacyRouteRedirect() {
  const { pathname, search, hash } = useLocation();
  const segments = pathname.split('/').filter(Boolean);
  if (segments[0] === 'en' || segments[0] === 'es') segments.shift();
  const path = `/${segments.join('/')}`;
  const destination = path === '/' || path === '/services' ? '/enhanced-debate/configuration'
    : path === '/testimonials' ? '/findings' : path;
  return <Navigate to={{ pathname: destination, search, hash }} replace />;
}

function RequireAuth() {
  return localStorage.getItem('authed') ? <Outlet /> : <Navigate to="/login" replace />;
}

function App() {
  return (
    <Router>
      <Routes>
        <Route path="/en/*" element={<LegacyRouteRedirect />} />
        <Route path="/es/*" element={<LegacyRouteRedirect />} />
        <Route path="/" element={<Layout />}>
          <Route path="login" element={<Login />} />
          <Route element={<RequireAuth />}>
          <Route index element={<LegacyRouteRedirect />} />
          <Route path="mmlu-evaluation" element={<div className="app-page mmlu-page"><Evaluation models={AVAILABLE_MODELS} /></div>} />
          <Route path="forecasting-evaluation" element={<div className="app-page mmlu-page forecasting-page"><Forecasting /></div>} />
          <Route path="debate-room" element={<DebateRoom />} />
          <Route path="about" element={<About />} />
          <Route path="50-50" element={<FiftyFiftyQuestionTest />} />
          <Route path="components" element={<FiftyFiftyQuestionTest />} />
          <Route path="services" element={<LegacyRouteRedirect />} />
          <Route path="enhanced-debate" element={<EnhancedDebateLayout />}>
            <Route index element={<Navigate to="configuration" replace />} />
            <Route path="configuration" element={<DebateConfiguration />} />
            <Route path="room" element={<DebateRoomEnhanced />} />
            <Route path="analysis" element={<DebateAnalysis />} />
            <Route path="*" element={<Navigate to="/enhanced-debate/configuration" replace />} />
          </Route>
          <Route path="collaboration-room" element={<CollaborationRoom />} />
          <Route path="findings" element={<Findings />} />
          <Route path="debate-archive" element={<DebateArchive />} />
          <Route path="debate-archive/:runId" element={<DebateArchiveDetail />} />
          <Route path="debate-archive/:format/:runId" element={<ArchiveBatchDetails />} />
          <Route path="testimonials" element={<LegacyRouteRedirect />} />
          <Route path="faq" element={<FAQ />} />
          <Route path="contact" element={<Contact />} />
          <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Route>
      </Routes>
    </Router>
  );
}

export default App;

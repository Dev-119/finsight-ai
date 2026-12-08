import React from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import './style.css';

const queryClient = new QueryClient();

function App() {
  return <main><p className="eyebrow">FINSIGHT AI · RESEARCH WORKSPACE</p><h1>Financial research,<br />grounded in evidence.</h1><p className="intro">Your research workspace is ready to connect to the FinSight API.</p><div className="status"><span /> API integration pending</div></main>;
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><QueryClientProvider client={queryClient}><App /></QueryClientProvider></React.StrictMode>);

import { lazy, Suspense, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import './style.css';

const PriceHistoryChart = lazy(() => import('./MarketChart'));

const API = import.meta.env.VITE_API_URL ?? '/api/v1';

type Job = {
  id: string;
  company: string;
  prompt: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  error_message: string | null;
  created_at: string;
  updated_at: string;
};

type PricePoint = { date: string; close: number; open?: number; high?: number; low?: number; volume?: number };
type Citation = { id: string; title: string; url: string; publisher: string; as_of_date?: string | null; data?: { symbol?: string; region?: string; currency?: string; adjusted?: boolean; price_series?: PricePoint[] } };
type Report = { id: string; job_id: string; title: string; executive_summary: string; body_markdown: string; citations: Citation[]; generated_at: string };
type SourceDocument = { id: string; company: string; filename: string; page_count: number; chunk_count: number; embedding_tokens: number; created_at: string };
type Session = { authenticated: boolean; auth_required: boolean };

class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, {
    ...init,
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { detail?: string } | null;
    throw new ApiError(payload?.detail ?? `Request failed (${response.status})`, response.status);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

function dateLabel(value: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
}

function Status({ status }: { status: Job['status'] }) {
  return <span className={`status status-${status}`}><i />{status}</span>;
}

function ReportBody({ markdown }: { markdown: string }) {
  const blocks = useMemo(() => markdown.split('\n').reduce<string[][]>((all, line) => {
    if (line.startsWith('|')) {
      if (line.replace(/[|\-:\s]/g, '') === '') return all;
      const cells = line.split('|').slice(1, -1).map((cell) => cell.trim());
      all.push(['table', ...cells]);
    } else if (line.startsWith('#')) all.push(['heading', line.replace(/^#+\s*/, '')]);
    else if (line.startsWith('- ')) all.push(['bullet', line.slice(2)]);
    else if (line.trim()) all.push(['text', line]);
    return all;
  }, []), [markdown]);
  let tableRows: string[][] = [];
  const output: React.ReactNode[] = [];
  blocks.forEach((block, index) => {
    if (block[0] === 'table') tableRows.push(block.slice(1));
    else {
      if (tableRows.length) {
        const [head, ...rows] = tableRows;
        output.push(<div className="table-wrap" key={`table-${index}`}><table><thead><tr>{head.map((cell, i) => <th key={i}>{cell}</th>)}</tr></thead><tbody>{rows.map((row, ri) => <tr key={ri}>{row.map((cell, ci) => <td key={ci}>{cell}</td>)}</tr>)}</tbody></table></div>);
        tableRows = [];
      }
      if (block[0] === 'heading') output.push(<h3 key={index}>{block[1]}</h3>);
      else if (block[0] === 'bullet') output.push(<p className="report-bullet" key={index}><span>↳</span>{block[1]}</p>);
      else output.push(<p key={index}>{block[1]}</p>);
    }
  });
  if (tableRows.length) {
    const [head, ...rows] = tableRows;
    output.push(<div className="table-wrap" key="last-table"><table><thead><tr>{head.map((cell, i) => <th key={i}>{cell}</th>)}</tr></thead><tbody>{rows.map((row, ri) => <tr key={ri}>{row.map((cell, ci) => <td key={ci}>{cell}</td>)}</tr>)}</tbody></table></div>);
  }
  return <div className="report-body">{output}</div>;
}

function App() {
  const client = useQueryClient();
  const [company, setCompany] = useState('');
  const [prompt, setPrompt] = useState('Analyze the latest annual and quarterly financial performance, key metrics, and major risks.');
  const [documentCompany, setDocumentCompany] = useState('');
  const [documentFile, setDocumentFile] = useState<File | null>(null);
  const [fileInputKey, setFileInputKey] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(() => localStorage.getItem('finsight:last-job'));
  const [accessKey, setAccessKey] = useState('');
  const sessionQuery = useQuery({
    queryKey: ['session'],
    queryFn: () => request<Session>('/session'),
    retry: false,
  });
  const authenticate = useMutation({
    mutationFn: (apiKey: string) => request<void>('/session', { method: 'POST', body: JSON.stringify({ api_key: apiKey }) }),
    onSuccess: async () => {
      setAccessKey('');
      await Promise.all([
        client.invalidateQueries({ queryKey: ['session'] }),
        client.invalidateQueries({ queryKey: ['jobs'] }),
        client.invalidateQueries({ queryKey: ['documents'] }),
      ]);
    },
  });
  const logout = useMutation({
    mutationFn: () => request<void>('/session', { method: 'DELETE' }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['session'] }),
  });
  const jobsQuery = useQuery({
    queryKey: ['jobs'],
    queryFn: () => request<Job[]>('/research-jobs?limit=30'),
    refetchInterval: (query) => query.state.data?.some((job) => ['queued', 'running'].includes(job.status)) ? 4000 : 15000,
  });
  const jobs = jobsQuery.data ?? [];
  const selected = jobs.find((job) => job.id === selectedId) ?? jobs[0] ?? null;
  const createJob = useMutation({
    mutationFn: (payload: { company: string; prompt: string }) => request<Job>('/research-jobs', { method: 'POST', body: JSON.stringify(payload) }),
    onSuccess: async (job) => {
      setSelectedId(job.id);
      localStorage.setItem('finsight:last-job', job.id);
      setCompany('');
      await client.invalidateQueries({ queryKey: ['jobs'] });
    },
  });
  const detailQuery = useQuery({
    queryKey: ['job', selected?.id],
    queryFn: () => request<Job>(`/research-jobs/${selected!.id}`),
    enabled: Boolean(selected?.id),
    refetchInterval: (query) => query.state.data && ['queued', 'running'].includes(query.state.data.status) ? 2500 : false,
  });
  const activeJob = detailQuery.data ?? selected;
  const reportQuery = useQuery({
    queryKey: ['report', activeJob?.id],
    queryFn: () => request<Report>(`/research-jobs/${activeJob!.id}/report`),
    enabled: activeJob?.status === 'succeeded',
    retry: false,
  });
  const documentsQuery = useQuery({
    queryKey: ['documents'],
    queryFn: () => request<SourceDocument[]>('/documents'),
  });
  const uploadDocument = useMutation({
    mutationFn: async () => {
      if (!documentFile || !documentCompany.trim()) throw new Error('Enter a company and select a PDF.');
      const form = new FormData();
      form.append('company', documentCompany.trim());
      form.append('file', documentFile);
      const response = await fetch(`${API}/documents`, { method: 'POST', body: form, credentials: 'include' });
      if (!response.ok) {
        const payload = await response.json().catch(() => null) as { detail?: string } | null;
        throw new Error(payload?.detail ?? `Upload failed (${response.status})`);
      }
      return response.json() as Promise<SourceDocument>;
    },
    onSuccess: async () => {
      setDocumentFile(null);
      setFileInputKey((key) => key + 1);
      await client.invalidateQueries({ queryKey: ['documents'] });
    },
  });
  const deleteDocument = useMutation({
    mutationFn: (id: string) => request<void>(`/documents/${id}`, { method: 'DELETE' }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['documents'] }),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!company.trim() || !prompt.trim()) return;
    createJob.mutate({ company: company.trim(), prompt: prompt.trim() });
  }

  return <div className="app-shell">
    <aside className="sidebar">
      <a className="brand" href="#home"><span className="brand-mark">F</span><span>finsight<span className="brand-ai"> AI</span><small>RESEARCH TERMINAL</small></span></a>
      <div className="side-label">WORKSPACE</div>
      <button className="nav-item active"><span className="nav-icon">◫</span>Research desk</button>
      <div className="side-heading"><span>RECENT RESEARCH</span><span>{jobs.length.toString().padStart(2, '0')}</span></div>
      <div className="job-list">
        {jobsQuery.isLoading && <p className="side-empty">Loading your workspace…</p>}
        {jobs.map((job) => <button className={`job-link ${selected?.id === job.id ? 'selected' : ''}`} key={job.id} onClick={() => { setSelectedId(job.id); localStorage.setItem('finsight:last-job', job.id); }}>
          <span className="job-initial">{job.company.slice(0, 1).toUpperCase()}</span><span className="job-link-copy"><strong>{job.company}</strong><small>{new Date(job.created_at).toLocaleDateString()}</small></span><i className={`dot dot-${job.status}`} />
        </button>)}
        {!jobs.length && !jobsQuery.isLoading && <p className="side-empty">Your research history will appear here.</p>}
      </div>
      <div className="sidebar-bottom"><div className="connection-dot"/><span>Connected to FinSight API</span></div>
    </aside>
    <main className="main-area">
      <header className="topbar"><div className="breadcrumb">Workspace <span>/</span> Research desk</div><div className="topbar-right"><span className="data-label"><i/> EVIDENCE FIRST</span>{sessionQuery.data?.auth_required && sessionQuery.data.authenticated && <button className="logout-button" onClick={() => logout.mutate()}>Sign out</button>}<div className="avatar">FS</div></div></header>
      {sessionQuery.data?.auth_required && !sessionQuery.data.authenticated && <div className="auth-overlay"><form className="auth-card" onSubmit={(event) => { event.preventDefault(); authenticate.mutate(accessKey); }}><span className="brand-mark">F</span><p className="eyebrow">SECURE WORKSPACE</p><h2>Enter your access key</h2><p>Use the API access key configured for this FinSight deployment.</p><label htmlFor="access-key">API ACCESS KEY</label><input id="access-key" type="password" value={accessKey} onChange={(event) => setAccessKey(event.target.value)} autoComplete="current-password" required/><button className="primary-button" disabled={authenticate.isPending}>{authenticate.isPending ? 'Connecting…' : 'Connect to workspace'}</button>{authenticate.isError && <p className="error-message">{authenticate.error.message}</p>}</form></div>}
      <div className="content">
        <section className="welcome-row"><div><p className="eyebrow">MULTI-AGENT EQUITY RESEARCH</p><h1>Research desk<span className="period">.</span></h1><p className="subhead">Company intelligence, grounded in filings and traceable sources.</p></div><div className="date-chip"><span>LOCAL DATE</span><strong>{new Intl.DateTimeFormat(undefined, { dateStyle: 'full' }).format(new Date())}</strong></div></section>
        <section className="workspace-grid">
          <div className="panel request-panel"><div className="panel-heading"><div><span className="step-number">01</span><div><h2>Start a research run</h2><p>Define a company and the questions you want answered.</p></div></div><span className="sparkle">✳</span></div>
            <form onSubmit={submit}>
              <label htmlFor="company">COMPANY OR TICKER</label><div className="input-wrap"><span>⌕</span><input id="company" value={company} onChange={(e) => setCompany(e.target.value)} placeholder="e.g. Apple Inc. or AAPL" required maxLength={200}/></div>
              <label htmlFor="prompt">RESEARCH BRIEF</label><textarea id="prompt" value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={4} maxLength={20000}/>
              <div className="form-footer"><span><i/> Five specialists ready</span><button className="primary-button" disabled={createJob.isPending}>{createJob.isPending ? 'Starting…' : <>Generate research <span>↗</span></>}</button></div>
              {createJob.isError && <p className="error-message">{createJob.error.message}</p>}
            </form>
          </div>
          <div className="panel process-panel"><div className="panel-heading"><div><span className="step-number">02</span><div><h2>Research workflow</h2><p>Independent specialists investigate in parallel.</p></div></div></div>
            <div className="specialist-list">{[
              ['01', 'Financial analysis', 'Filings & ratios', '◒'], ['02', 'Market research', 'Price performance', '↗'], ['03', 'News research', 'Company & industry', '▤'], ['04', 'Competitor research', 'Peer landscape', '⌘'], ['05', 'Risk analysis', 'Risk factors', '△'],
            ].map(([n, title, desc, icon]) => <div className="specialist" key={n}><span className="specialist-icon">{icon}</span><span className="specialist-name"><strong>{title}</strong><small>{desc}</small></span><span className="parallel-mark">{n}</span></div>)}</div>
          </div>
        </section>
        <section className="panel library-panel"><div className="panel-heading"><div><span className="step-number">03</span><div><h2>Reference library</h2><p>Upload company PDFs to ground specialist findings in your documents.</p></div></div><span className="library-count">{documentsQuery.data?.length ?? 0} FILES</span></div>
          <div className="library-layout"><form className="document-form" onSubmit={(event) => { event.preventDefault(); uploadDocument.mutate(); }}>
            <label htmlFor="document-company">MATCH THIS COMPANY</label><div className="input-wrap"><span>⌕</span><input id="document-company" value={documentCompany} onChange={(event) => setDocumentCompany(event.target.value)} placeholder="Use the same company name as your research run" required maxLength={200}/></div>
            <label htmlFor="document-file">PDF DOCUMENT</label><input className="file-input" key={fileInputKey} id="document-file" type="file" accept="application/pdf,.pdf" onChange={(event) => setDocumentFile(event.target.files?.[0] ?? null)}/>
            <div className="form-footer"><span>Selectable text · up to 10 MB</span><button className="primary-button" disabled={uploadDocument.isPending || !documentFile}>{uploadDocument.isPending ? 'Indexing…' : <>Upload and index <span>↗</span></>}</button></div>
            <p className="library-hint">Text is extracted by page, embedded, and stored for semantic retrieval. Scanned PDFs need OCR. Embeddings use your OpenAI API key.</p>
            {uploadDocument.isError && <p className="error-message">{uploadDocument.error.message}</p>}
            {deleteDocument.isError && <p className="error-message">{deleteDocument.error.message}</p>}
          </form><div className="document-list">
            {documentsQuery.isLoading && <p className="side-empty">Loading source library…</p>}
            {documentsQuery.isError && <p className="error-message">Unable to load documents: {documentsQuery.error.message}</p>}
            {documentsQuery.data?.map((document) => <div className="document-row" key={document.id}><span className="pdf-icon">PDF</span><span className="document-copy"><strong>{document.filename}</strong><small>{document.company} · {document.page_count} pages · {document.chunk_count} passages · {document.embedding_tokens.toLocaleString()} indexing tokens</small></span><a href={`${API}/documents/${document.id}/file`} target="_blank" rel="noreferrer" aria-label={`Open ${document.filename}`}>↗</a><button type="button" onClick={() => deleteDocument.mutate(document.id)} disabled={deleteDocument.isPending} aria-label={`Remove ${document.filename}`}>×</button></div>)}
            {!documentsQuery.isLoading && !documentsQuery.isError && !documentsQuery.data?.length && <p className="library-empty">Uploaded source PDFs will appear here.</p>}
          </div></div>
        </section>
        {activeJob && <section className="panel result-panel">
          <div className="result-heading"><div><p className="eyebrow">RESEARCH RUN · {activeJob.id.slice(0, 8).toUpperCase()}</p><h2>{activeJob.company}</h2><span className="result-date">Requested {dateLabel(activeJob.created_at)}</span></div><Status status={activeJob.status}/></div>
          {activeJob.status === 'queued' || activeJob.status === 'running' ? <div className="running-state"><div className="loader"/><div><strong>{activeJob.status === 'queued' ? 'Queued for analysis' : 'Your specialists are researching'}</strong><p>Results and citations will appear here when the run completes.</p></div></div> : null}
          {activeJob.status === 'failed' && <div className="error-box"><strong>This research run could not finish.</strong><p>{activeJob.error_message ?? 'Check that the API, Redis, and research worker are running.'}</p></div>}
          {activeJob.status === 'succeeded' && reportQuery.isLoading && <div className="running-state"><div className="loader"/><div><strong>Preparing your report</strong><p>Loading the saved report and citations…</p></div></div>}
          {reportQuery.isError && <div className="error-box">Could not load the report: {reportQuery.error.message}</div>}
          {reportQuery.data && <div className="report-content"><div className="executive-summary"><span>EXECUTIVE SUMMARY</span><p>{reportQuery.data.executive_summary}</p></div>{reportQuery.data.citations.filter((source) => source.data?.price_series?.length).map((source) => <Suspense key={source.id} fallback={<div className="market-chart">Loading price history…</div>}><PriceHistoryChart source={source}/></Suspense>)}<ReportBody markdown={reportQuery.data.body_markdown}/><div className="sources"><div className="sources-head"><h3>Sources</h3><span>{reportQuery.data.citations.length} records</span></div>{reportQuery.data.citations.map((source) => <a className="source-card" key={source.id} href={source.url} target="_blank" rel="noreferrer"><span className="source-badge">↗</span><span><strong>{source.title}</strong><small>{source.publisher}{source.as_of_date ? ` · As of ${source.as_of_date}` : ''}</small></span><span className="external">↗</span></a>)}</div></div>}
        </section>}
        {!activeJob && <section className="empty-state"><div className="empty-graphic"><span>F</span><i/><i/><i/></div><p className="eyebrow">YOUR WORKSPACE IS READY</p><h2>What would you like to research?</h2><p>Start with a company name or ticker. Your previous reports will stay here for easy access.</p></section>}
        {jobsQuery.isError && <div className="toast-error">Unable to load research history: {jobsQuery.error.message}</div>}
        <footer className="page-footer"><span>FINSIGHT AI</span><span>Research is informational and source-linked. Historical data is not real-time.</span></footer>
      </div>
    </main>
  </div>;
}

const queryClient = new QueryClient();
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={queryClient}><App/></QueryClientProvider>);

'use client'

import { useEffect, useState, useRef } from 'react'
import { Plus } from 'lucide-react'

import Image from 'next/image'

import './console.css'
import { Sun, Moon } from 'react-feather'
import { useRequireAuth, logout, apiBase } from '../lib/auth'

interface Doc {
  id: string;
  title: string;
  topic: string;
  style: string;
  words: number;
  pages: number;
  updated_at: string;
}

const STYLE_LABEL: Record<string, string> = { ieee: 'IEEE-style paper', report: 'Report', article: 'Article' }

function ago(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

const ACCEPT = '.pdf,.docx,.xlsx,.csv,.txt,.md,.json'
const MAX_FILES = 5
const MAX_MB = 5

const emptyForm = {
  name: '', topic: '', data: '', urls: '', from: '', to: '',
  style: 'ieee', pages: '', mode: 'fast', research: 'auto',
}

export default function ProjectPage() {
  const [showDialog, setShowDialog] = useState(false)
  const [docs, setDocs] = useState<Doc[] | null>(null)      // null = still loading
  const [isDark, setIsDark] = useState(false)
  const { ready, username } = useRequireAuth()      // the console is only shown to a logged-in user

  // "Create Project" dialog: everything typed or dropped here is handed to the editor, which generates the document live
  const [form, setForm] = useState(emptyForm)
  const [files, setFiles] = useState<File[]>([])
  const [dragging, setDragging] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const fileInputRef = useRef<HTMLInputElement>(null)
  const set = (patch: Partial<typeof emptyForm>) => { setForm((f) => ({ ...f, ...patch })); setError('') }

  useEffect(() => {
    if (!ready) return
    const savedTheme = localStorage.getItem('theme') || 'light'
    const isDarkMode = savedTheme === 'dark'
    setIsDark(isDarkMode)
    document.documentElement.classList.toggle('dark', isDarkMode)

    // the documents this user has created (stored on the server, visible only to their owner)
    fetch(`${apiBase()}/api/ai/documents/`, { credentials: 'include' })
      .then((r) => { if (r.status === 401 || r.status === 403) { window.location.replace('/auth'); return [] } return r.ok ? r.json() : [] })
      .then(setDocs)
      .catch(() => setDocs([]))
  }, [ready])

  const removeDoc = async (d: Doc) => {
    if (!window.confirm(`Delete "${d.title}"? This cannot be undone.`)) return
    const r = await fetch(`${apiBase()}/api/ai/documents/${d.id}/`, { method: 'DELETE', credentials: 'include' })
    if (r.ok || r.status === 404) setDocs((cur) => (cur || []).filter((x) => x.id !== d.id))
  }

  const addFiles = (incoming: FileList | File[]) => {
    const list = Array.from(incoming)
    const problems: string[] = []
    setFiles((cur) => {
      const next = [...cur]
      for (const f of list) {
        if (next.length >= MAX_FILES) { problems.push(`Only ${MAX_FILES} files can be used.`); break }
        if (f.size > MAX_MB * 1024 * 1024) { problems.push(`${f.name} is larger than ${MAX_MB} MB.`); continue }
        if (!next.some((x) => x.name === f.name && x.size === f.size)) next.push(f)
      }
      return next
    })
    setError(problems[0] || '')
  }

  const closeDialog = () => { if (!busy) { setShowDialog(false); setError('') } }

  const handleCreate = async () => {
    if (!form.topic.trim()) { setError('Please enter the topic of the document.'); return }
    if (form.from && form.to && form.to < form.from) { setError('"To" date must not be before "From" date.'); return }
    setBusy(true)
    setError('')
    try {
      let data = form.data.trim()
      if (files.length) {                              // the server reads the dropped files (CSV, XLSX, DOCX, PDF, TXT, MD, JSON)
        const body = new FormData()
        files.forEach((f) => body.append('files', f))
        const r = await fetch(`${apiBase()}/api/ai/extract/`, { method: 'POST', body, credentials: 'include' })
        if (r.status === 401 || r.status === 403) { window.location.replace('/auth'); return }
        if (!r.ok) throw new Error('The files could not be read. Please try again.')
        const out = await r.json()
        const failed = (out.files || []).filter((x: { ok: boolean }) => !x.ok)
        if (failed.length) {
          setError(failed.map((x: { name: string; error: string }) => `${x.name}: ${x.error}`).join('  ·  ') + '. Remove those files and press Create again.')
          return
        }
        data = [data, out.text].filter(Boolean).join('\n\n')
      }
      sessionStorage.setItem('ad_autogen', JSON.stringify({
        topic: form.topic.trim(), data, urls: form.urls, style: form.style, pages: form.pages, mode: form.mode,
        research: form.research, date_from: form.from, date_to: form.to, name: form.name.trim(),
      }))
      window.location.href = '/editor'
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  function toggleTheme(event: React.MouseEvent<HTMLButtonElement, MouseEvent>): void {
    event.preventDefault();
    const newTheme = isDark ? 'light' : 'dark';
    setIsDark(!isDark);
    document.documentElement.classList.toggle('dark', !isDark);
    localStorage.setItem('theme', newTheme);
  }

  if (!ready) return <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', color: '#6b7280' }}>Checking your session…</div>

  return (
    <div className="min-h-screen bg-white text-gray-900 px-10 py-6 main-body">
      {/* Navbar */}
      <header>
        <a href="#" className="logo">
          <Image
            src={isDark ? '/assets/logo-dark.svg' : '/assets/logo-light.svg'}
            id="logo"
            alt="ReportLoom AI logo"
            width={77}
            height={45}
          />
        </a>
        <nav>
          <button
            className="create-project-btn"
            onClick={() => setShowDialog(true)}
            title="Create New Project"
          >
            <Plus size={16} />
            Create Project
          </button>

          <button className="dark-toggle" onClick={toggleTheme} title="Toggle Theme">
            {isDark ? <Sun /> : <Moon />}
          </button>
          <span className="signed-in" title={`Signed in as ${username}`}>
            <span className="avatar-dot">{username.charAt(0).toUpperCase()}</span>
            <button className="logout-btn" onClick={() => logout()}>Log out</button>
          </span>
        </nav>
      </header>

      {docs && docs.length > 0 && <h2 className="docs-heading">Your documents <span>{docs.length}</span></h2>}
      <div className="docs-grid">
        {docs === null ? (
          <p className="docs-empty">Loading your documents…</p>
        ) : docs.length === 0 ? (
          <div className="w-full text-center text-gray-500 relative no-project-div">
            <p className="text-lg">You have no documents yet. Create one!</p>
            <div className="arrow">
              <svg
                className="text-blue-500"
                xmlns="http://www.w3.org/2000/svg"
                width="50"
                height="50"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="M17 13l-5 5-5-5" />
              </svg>
            </div>
          </div>
        ) : (
          docs.map((d) => (
            <article key={d.id} className="doc-card" role="link" tabIndex={0}
              onClick={() => { window.location.href = `/editor?doc=${d.id}` }}
              onKeyDown={(e) => { if (e.key === 'Enter') window.location.href = `/editor?doc=${d.id}` }}>
              <div className="doc-thumb" aria-hidden>📄</div>
              <h3 className="doc-title">{d.title}</h3>
              {d.topic && <p className="doc-topic">{d.topic}</p>}
              <p className="doc-meta">
                {STYLE_LABEL[d.style] || 'Document'} · {d.pages} {d.pages === 1 ? 'page' : 'pages'} · {d.words.toLocaleString()} words
              </p>
              <p className="doc-time">Edited {ago(d.updated_at)}</p>
              <button className="doc-del" title="Delete" aria-label={`Delete ${d.title}`}
                onClick={(e) => { e.stopPropagation(); removeDoc(d) }}>🗑</button>
            </article>
          ))
        )}
      </div>

      {/* Create Project dialog */}
      {showDialog && (
        <div className="cp-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) closeDialog() }}>
          <div className="cp-dialog" role="dialog" aria-label="Create New Project">
            <button className="cp-x" onClick={closeDialog} aria-label="Close">×</button>
            <h2 className="cp-title">Create New Project</h2>
            <p className="cp-sub">Describe the document. The editor opens and writes it live: structure, sources, charts and references.</p>

            <form className="cp-form" onSubmit={(e) => { e.preventDefault(); handleCreate() }}>
              <div className="cp-row">
                <label className="cp-field">Project name
                  <input className="cp-input" placeholder="e.g. Market Analysis Q2" value={form.name} onChange={(e) => set({ name: e.target.value })} />
                </label>
                <label className="cp-field"><span>Topic <span className="cp-req">*</span></span>
                  <input className="cp-input" placeholder="e.g. INR versus USD, or Growth of solar power in India" value={form.topic}
                    onChange={(e) => set({ topic: e.target.value })} autoFocus />
                </label>
              </div>

              <label className="cp-field">Data context
                <textarea className="cp-input" rows={4} value={form.data} onChange={(e) => set({ data: e.target.value })}
                  placeholder={'Describe what the data represents or add anything the document should use.\nTip: lines like "2022: 63" and "2023: 73" give you a chart and a projection.'} />
              </label>

              <div
                className={`cp-drop ${dragging ? 'is-over' : ''}`}
                onClick={() => fileInputRef.current?.click()}
                onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); setDragging(true) }}
                onDragLeave={(e) => { e.preventDefault(); setDragging(false) }}
                onDrop={(e) => { e.preventDefault(); e.stopPropagation(); setDragging(false); if (e.dataTransfer.files?.length) addFiles(e.dataTransfer.files) }}
                role="button" tabIndex={0}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInputRef.current?.click() } }}
              >
                <p><strong>Drag &amp; drop your data files here</strong>, or click to choose</p>
                <p className="cp-hint">CSV, Excel (.xlsx), Word (.docx), PDF, TXT, MD or JSON · up to {MAX_FILES} files, {MAX_MB} MB each</p>
                <input ref={fileInputRef} type="file" id="data-file" multiple hidden accept={ACCEPT}
                  onChange={(e) => { if (e.target.files) addFiles(e.target.files); e.target.value = '' }} />
              </div>
              {files.length > 0 && (
                <ul className="cp-files">
                  {files.map((f) => (
                    <li key={f.name + f.size}>
                      <span className="cp-fname">📄 {f.name}</span>
                      <span className="cp-fsize">{(f.size / 1024).toFixed(f.size > 102400 ? 0 : 1)} KB</span>
                      <button type="button" className="cp-fx" title="Remove" onClick={() => setFiles((cur) => cur.filter((x) => x !== f))}>×</button>
                    </li>
                  ))}
                </ul>
              )}

              <label className="cp-field"><span>Article URLs <span className="cp-opt">(optional, one per line)</span></span>
                <textarea className="cp-input" rows={2} value={form.urls} onChange={(e) => set({ urls: e.target.value })} placeholder="https://…" />
              </label>

              <div className="cp-row">
                <label className="cp-field">From
                  <input type="date" className="cp-input" value={form.from} onChange={(e) => set({ from: e.target.value })} />
                </label>
                <label className="cp-field">To
                  <input type="date" className="cp-input" value={form.to} onChange={(e) => set({ to: e.target.value })} />
                </label>
              </div>

              <div className="cp-grid">
                <label className="cp-field">Document type
                  <select className="cp-input" value={form.style} onChange={(e) => set({ style: e.target.value })}>
                    <option value="ieee">IEEE-style paper</option><option value="report">Report</option><option value="article">Article</option>
                  </select>
                </label>
                <label className="cp-field">Length
                  <select className="cp-input" value={form.pages} onChange={(e) => set({ pages: e.target.value })}>
                    <option value="">Auto (decided for you)</option>
                    {[1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={String(n)}>{n} {n === 1 ? 'page' : 'pages'}</option>)}
                  </select>
                </label>
                <label className="cp-field">Quality
                  <select className="cp-input" value={form.mode} onChange={(e) => set({ mode: e.target.value })}>
                    <option value="fast">Fast</option><option value="balanced" disabled>Balanced (coming soon)</option><option value="quality" disabled>Thorough (coming soon)</option>
                  </select>
                </label>
                <label className="cp-field">Web research
                  <select className="cp-input" value={form.research} onChange={(e) => set({ research: e.target.value })}>
                    <option value="auto">Auto</option><option value="on">Always search</option><option value="off">Off</option>
                  </select>
                </label>
              </div>

              {error && <p className="cp-error" role="alert">{error}</p>}

              <div className="cp-actions">
                <button type="button" className="cp-cancel" onClick={closeDialog} disabled={busy}>Cancel</button>
                <button type="submit" className="cp-create" disabled={busy}>{busy ? 'Reading your files…' : 'Create'}</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}

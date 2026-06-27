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

  return (
    <div className="min-h-screen bg-white text-gray-900 px-10 py-6 main-body">
      {/* Navbar */}
      <header>
        <a href="#" className="logo">
          <Image
            src={isDark ? '/assets/logo-dark.svg' : '/assets/logo-light.svg'}
            id="logo"
            alt="AnalyDocs Logo"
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
        </nav>
      </header>

      <div className="flex flex-wrap gap-6 mx-10 my-10">
        {projects.length === 0 ? (
          <div className="w-full text-center text-gray-500 relative no-project-div">
            <p className="text-lg">You have no projects yet. Create one!</p>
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
          projects.map((proj, i) => (
            <div
              key={i}
              className="project-card border rounded-lg p-4 shadow hover:shadow-md transition w-[250px] bg-gray-50"
              onClick={() => window.handleProjectClick(proj.project_id)}
            >
              <h2 className="font-semibold text-lg">{proj.name}</h2>
              <p className="text-sm text-gray-500 mb-2">{proj.data_context}</p>
              <p className="text-xs text-gray-400">
                {proj.date_from} → {proj.date_to}
              </p>
            </div>
          ))
        )}
      </div>

      {/* Dialog */}
      {showDialog && (
        <div className="fixed inset-0 bg-black/40 backdrop-blur-sm flex justify-center items-center z-50">
          <div className="bg-white w-[90%] max-w-xl rounded-lg shadow-lg p-6 relative">
            <h2 className="text-2xl font-semibold mb-4">Create New Project</h2>
            <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); handleCreateProject(); }}>
              <div className="space-y-4">
                {/* Project Name */}
                <div>
                  <label htmlFor="project-name" className="block font-medium mb-1">Project Name</label>
                  <input
                    type="text"
                    className="w-full border px-3 py-2 rounded"
                    placeholder="e.g. Market Analysis Q2"
                    id="project-name"
                    name='project-name'
                  />
                </div>

                {/* Data Context */}
                <div>
                  <label htmlFor="data-context" className="block font-medium mb-1">Data Context</label>
                  <textarea
                    className="w-full border px-3 py-2 rounded"
                    placeholder="Describe what the data represents..."
                    id="data-context"
                    name='data_context'
                  />
                </div>

                {/* File Upload (Drag + Drop area) */}
                <div
                  className="border-2 border-dashed border-gray-300 rounded-md p-6 text-center hover:bg-gray-50 cursor-pointer transition"
                  onClick={handleDragDropAreaClick} // Click handler for the div
                  onDragOver={handleDragOver} // NEW: Add drag over handler
                  onDrop={handleDrop} // NEW: Add drop handler
                >
                  <p className="text-sm text-gray-600">Drag & drop your files here, or click to upload.</p>
                  <input
                    type="file"
                    id="data-file"
                    multiple
                    className="hidden"
                    ref={fileInputRef} // Assign ref to the input
                    onChange={handleFileInputChange} // Changed function name
                    name='files' // Add name for FormData
                    accept=".pdf,.doc,.docx,.xls,.xlsx,.csv" // Optional: specify accepted file types
                  />
                  {selectedFiles.length > 0 && (
                    <div className="mt-2 text-sm text-gray-700">
                      <p>Selected Files:</p>
                      <ul className="list-disc list-inside">
                        {selectedFiles.map((file, index) => (
                          <li key={index}>{file.name}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>

                {/* Time Frame */}
                <div className="flex gap-4">
                  <div className="flex-1">
                    <label htmlFor="start-date" className="block font-medium mb-1">From</label>
                    <input type="date" className="w-full border px-3 py-2 rounded" id="start-date" name='date_from' />
                  </div>
                  <div className="flex-1">
                    <label htmlFor="end-date" className="block font-medium mb-1">To</label>
                    <input type="date" className="w-full border px-3 py-2 rounded" id="end-date" name='date_to' />
                  </div>
                </div>
              </div>

              {/* Footer Buttons */}
              <div className="flex justify-end gap-3 mt-6">
                <button
                  type="button" // Change to type="button" to prevent form submission
                  onClick={() => setShowDialog(false)}
                  className="px-4 py-2 border rounded text-gray-600 hover:bg-gray-100"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700"
                >
                  Create
                </button>
              </div>
            </form>

            {/* Close X */}
            <button
              className="absolute top-3 right-4 text-xl font-bold text-gray-500 hover:text-gray-700"
              onClick={() => setShowDialog(false)}
            >
              ×
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
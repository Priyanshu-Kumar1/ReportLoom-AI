'use client'

import { useEffect, useState } from 'react'

/** Where the backend lives: next to the frontend when developing locally, the hosted API otherwise. */
export function apiBase(): string {
  if (typeof window === 'undefined') return ''
  const w = window as unknown as { ANALYDOCS_API?: string }
  let stored: string | null = null
  try { stored = localStorage.getItem('ANALYDOCS_API') } catch { /* storage blocked */ }
  const explicit = w.ANALYDOCS_API || stored
  if (explicit) return explicit.replace(/\/$/, '')
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)
  return local ? `${window.location.protocol}//${window.location.hostname}:8000` : window.location.origin    // hosted: the API is served from the same address as the pages
}

export async function currentUser(): Promise<{ id: string; username: string } | null> {
  try {
    const r = await fetch(`${apiBase()}/api/auth/me/`, { credentials: 'include' })
    return r.ok ? await r.json() : null
  } catch {
    return null
  }
}

export async function logout(): Promise<void> {
  try { await fetch(`${apiBase()}/api/auth/logout/`, { method: 'POST', credentials: 'include' }) } catch { /* ignore */ }
  window.location.replace('/auth')
}

/**
 * Every page except the login page must call this. Nothing is shown until the server has confirmed the session;
 * without one the visitor is sent to /auth. (The cookie is HttpOnly, so only the server can say who is logged in.)
 */
export function useRequireAuth(): { ready: boolean; username: string } {
  const [state, setState] = useState({ ready: false, username: '' })
  useEffect(() => {
    let alive = true
    currentUser().then((u) => {
      if (!alive) return
      if (!u) window.location.replace('/auth')
      else setState({ ready: true, username: u.username })
    })
    return () => { alive = false }
  }, [])
  return state
}

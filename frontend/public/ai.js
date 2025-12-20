// AnalyDocs AI: autocomplete + "Generate document" panel.
// API base: set window.ANALYDOCS_API before this script loads (e.g. http://localhost:8000).
(() => {
  const API = (window.ANALYDOCS_API || 'https://analydocs.onrender.com').replace(/\/$/, '');
  const page = document.getElementById('page');
  if (!page) return;

  async function post(path, body) {
    const r = await fetch(`${API}/api/ai/${path}/`, {
      method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || data.detail || `HTTP ${r.status}`);
    return data;
  }

  // ---------- Autocomplete (ghost suggestion near the caret; Tab accepts, Esc dismisses) ----------
  const tip = document.createElement('div');
  tip.id = 'ai-ghost';
  tip.style.cssText = 'position:fixed;display:none;z-index:9999;max-width:420px;padding:4px 8px;border-radius:6px;' +
    'background:#1f2937;color:#e5e7eb;font:13px/1.4 system-ui,sans-serif;box-shadow:0 2px 8px rgba(0,0,0,.25);pointer-events:none';
  document.body.appendChild(tip);

  let timer = null, seq = 0, current = '';
  const hide = () => { tip.style.display = 'none'; current = ''; };

  function editableAtCaret() {
    const sel = window.getSelection();
    if (!sel || !sel.rangeCount || !sel.isCollapsed) return null;
    let n = sel.anchorNode;
    n = n && n.nodeType === 3 ? n.parentElement : n;
    const host = n && n.closest ? n.closest('[contenteditable="true"]') : null;
    return host && page.contains(host) ? { host, sel } : null;
  }

  function textBeforeCaret(host, sel) {
    const r = document.createRange();
    r.selectNodeContents(host);
    r.setEnd(sel.anchorNode, sel.anchorOffset);
    return r.toString();
  }

  document.addEventListener('input', () => {
    hide();
    clearTimeout(timer);
    const ctx = editableAtCaret();
    if (!ctx) return;
    const my = ++seq;
    timer = setTimeout(async () => {          // debounce: only ask once the user pauses
      const before = textBeforeCaret(ctx.host, ctx.sel);
      if (before.trim().length < 12) return;
      try {
        const { suggestion } = await post('autocomplete', { before });
        if (my !== seq || !suggestion.trim()) return; // a newer keystroke made this stale
        const rect = ctx.sel.getRangeAt(0).getBoundingClientRect();
        tip.textContent = suggestion + '   ⇥ Tab';
        tip.style.left = Math.min(rect.left, window.innerWidth - 440) + 'px';
        tip.style.top = rect.bottom + 6 + 'px';
        tip.style.display = 'block';
        current = suggestion;
      } catch (e) { /* autocomplete is best-effort: stay silent */ }
    }, 700);
  });


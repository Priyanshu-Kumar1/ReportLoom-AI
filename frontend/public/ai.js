// AnalyDocs AI: autocomplete + "Generate document" panel.
// API base: set window.ANALYDOCS_API before this script loads (e.g. http://localhost:8000).
(() => {
  let stored = null;
  try { stored = localStorage.getItem('ANALYDOCS_API'); } catch (e) { /* storage blocked */ }
  const API = (window.ANALYDOCS_API || stored || 'https://analydocs.onrender.com').replace(/\/$/, '');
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

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Tab' && current && editableAtCaret()) {
      e.preventDefault();
      document.execCommand('insertText', false, current);
      hide();
    } else if (e.key === 'Escape') hide();
  }, true);
  document.addEventListener('mousedown', hide);

  // ---------- Generate panel ----------
  function el(tag, props = {}, children = []) {
    const n = Object.assign(document.createElement(tag), props);
    children.forEach((c) => n.append(c));
    return n;
  }

  function openGenerate() {
    if (document.getElementById('ai-gen')) return;
    const topic = el('input', { placeholder: 'Topic (e.g. Impact of solar power in India)' });
    const data = el('textarea', { placeholder: 'Your data / notes (optional)', rows: 4 });
    const urls = el('textarea', { placeholder: 'News/article URLs, one per line (optional, max 5)', rows: 3 });
    const mode = el('select', {}, [
      el('option', { value: 'fast', textContent: 'Fast: small models only' }),
      el('option', { value: 'balanced', textContent: 'Balanced: + Gemma polish on intro/conclusion', selected: true }),
      el('option', { value: 'quality', textContent: 'Quality: Gemma polishes every section (slow)' }),
    ]);
    const status = el('div', { style: 'font-size:12px;color:#6b7280;min-height:16px' });
    const go = el('button', { textContent: 'Generate', style: 'padding:8px 14px;background:#2563eb;color:#fff;border:0;border-radius:6px;cursor:pointer' });
    const close = el('button', { textContent: 'Close', style: 'padding:8px 14px;border:1px solid #d1d5db;background:#fff;border-radius:6px;cursor:pointer' });
    const box = el('div', {
      style: 'display:grid;gap:10px;width:min(520px,92vw);padding:18px;background:#fff;color:#111;border-radius:10px;font:14px system-ui,sans-serif',
    }, [el('b', { textContent: '✨ Generate a document' }), topic, data, urls, mode, status, el('div', { style: 'display:flex;gap:8px' }, [go, close])]);
    [topic, data, urls, mode].forEach((n) => (n.style.cssText = 'padding:8px;border:1px solid #d1d5db;border-radius:6px;font:inherit;width:100%;box-sizing:border-box'));
    const wrap = el('div', { id: 'ai-gen', style: 'position:fixed;inset:0;background:rgba(0,0,0,.45);display:grid;place-items:center;z-index:10000' }, [box]);
    document.body.appendChild(wrap);
    close.onclick = () => wrap.remove();

    go.onclick = async () => {
      if (!topic.value.trim()) { status.textContent = 'Please enter a topic.'; return; }
      go.disabled = true;
      status.textContent = 'Planning, reading sources and writing sections in parallel…';
      try {
        const out = await post('generate', {
          topic: topic.value, data: data.value, mode: mode.value,
          urls: urls.value.split('\n').map((s) => s.trim()).filter(Boolean),
        });
        insertDocument(out);
        wrap.remove();
      } catch (e) {
        status.textContent = '⚠ ' + e.message;
        go.disabled = false;
      }
    };
  }

  function insertDocument(doc) {
    // The app's CSS reset flattens headings, so style them explicitly.
    const H1 = 'font-size:28px;font-weight:700;margin:0 0 14px;line-height:1.25';
    const H2 = 'font-size:20px;font-weight:700;margin:20px 0 8px;line-height:1.3';
    const P = 'margin:0 0 10px;line-height:1.55;overflow-wrap:anywhere';
    const body = el('div', { contentEditable: 'true', style: 'padding:24px 32px;outline:none;box-sizing:border-box;width:100%;max-width:100%' });
    body.append(el('h1', { textContent: doc.title, style: H1 }));
    doc.sections.forEach((s) => {
      body.append(el('h2', { textContent: s.heading, style: H2 }));
      s.text.split(/\n{2,}/).forEach((p) => p.trim() && body.append(el('p', { textContent: p.trim(), style: P })));
    });
    const used = (doc.sources || []).filter((s) => s.ok);
    if (used.length) {
      body.append(el('h2', { textContent: 'Sources', style: H2 }));
      const ul = el('ul');
      used.forEach((s) => ul.append(el('li', { textContent: s.title || s.url })));
      body.append(ul);
    }
    page.appendChild(body);
    body.scrollIntoView({ behavior: 'smooth' });
  }

  window.openAIGenerate = openGenerate;
})();

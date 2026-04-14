// AnalyDocs AI: autocomplete + "Generate document" dialog with a live step-by-step breakdown.
// API base: window.ANALYDOCS_API, or localStorage "ANALYDOCS_API", or the hosted default.
(() => {
  'use strict';
  const page = document.getElementById('page');
  if (!page) return;
  const AD = (window.AD = window.AD || {});
  let stored = null;
  try { stored = localStorage.getItem('ANALYDOCS_API'); } catch (e) { /* storage blocked */ }
  const API = (window.ANALYDOCS_API || stored || 'https://analydocs.onrender.com').replace(/\/$/, '');
  const $ = (s, r = document) => r.querySelector(s);

  async function post(path, body, signal) {
    const r = await fetch(`${API}/api/ai/${path}/`, {
      method: 'POST', credentials: 'include', signal,
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    if (!r.ok) {
      const data = await r.json().catch(() => ({}));
      const err = new Error(data.error || data.detail || (r.status === 401 || r.status === 403 ? 'Please log in first.' : `HTTP ${r.status}`));
      err.code = data.code;
      throw err;
    }
    return r;
  }

  // ====================================================================== autocomplete (Tab accepts, Esc dismisses)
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
    return host && page.parentElement.contains(host) ? { host, sel } : null;
  }
  const textBeforeCaret = (host, sel) => {
    const r = document.createRange();
    r.selectNodeContents(host);
    r.setEnd(sel.anchorNode, sel.anchorOffset);
    return r.toString();
  };
  document.addEventListener('input', () => {
    hide();
    clearTimeout(timer);
    const ctx = editableAtCaret();
    if (!ctx) return;
    const my = ++seq;
    timer = setTimeout(async () => {          // debounce: only ask once the user pauses
      const before = textBeforeCaret(ctx.host, ctx.sel).slice(-1500);
      if (before.trim().length < 12) return;
      try {
        const { suggestion } = await (await post('autocomplete', { before })).json();
        if (my !== seq || !suggestion.trim()) return;           // stale: the user kept typing
        const rect = ctx.sel.getRangeAt(0).getBoundingClientRect();
        tip.textContent = suggestion + '   ⇥ Tab';
        tip.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - 440)) + 'px';
        tip.style.top = rect.bottom + 6 + 'px';
        tip.style.display = 'block';
        current = suggestion;
      } catch (e) { /* autocomplete is best-effort: stay silent */ }
    }, 700);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Tab' && current && editableAtCaret()) { e.preventDefault(); document.execCommand('insertText', false, current); hide(); }
    else if (e.key === 'Escape') hide();
  }, true);
  document.addEventListener('mousedown', hide);
  document.addEventListener('scroll', hide, true);

  // ====================================================================== document builder
  const el = (tag, props = {}, kids = []) => { const n = Object.assign(document.createElement(tag), props); kids.forEach((k) => n.append(k)); return n; };
  const port = (u) => { try { return new URL(u).port; } catch (e) { return ''; } };
  const tierLabel = (tier, url) => (tier === 'quality' ? '🐢 Gemma' : `⚡ small model${port(url) ? ' :' + port(url) : ''}`);

  // text block(s) -> DOM blocks: paragraphs, lists and display equations; flagged numbers are highlighted
  function blocksFromText(text, flag, seenEq = new Set()) {
    const out = [];
    const para = (t) => { const p = el('p', { className: 'doc-p' }); p.append(AD.makeInline(t, flag)); return p; };
    String(text || '').split(/\n\s*\n/).forEach((chunk) => {
      chunk.split(/(\$\$[^$]+\$\$)/).forEach((seg) => {
        const m = seg.trim().match(/^\$\$([^$]+)\$\$$/);
        if (m) {
          const key = m[1].replace(/\\(?:tag|label)\*?\{[^}]*\}/g, '').replace(/\s+/g, '');
          if (!seenEq.has(key)) { seenEq.add(key); out.push(AD.mathEl(m[1].trim(), true, true)); }   // small models repeat equations
          return;
        }
        let buf = [], list = null;
        const flush = () => { if (buf.length) { out.push(para(buf.join(' '))); buf = []; } };
        const endList = () => { if (list) { out.push(list); list = null; } };
        seg.split('\n').map((l) => l.trim()).filter(Boolean).forEach((line) => {
          const ol = line.match(/^\d+[.)]\s+(.*)/), ul = line.match(/^[-•*]\s+(.*)/);
          if (ol || ul) {
            flush();
            const tag = ol ? 'ol' : 'ul';
            if (!list || list.tagName.toLowerCase() !== tag) { endList(); list = el(tag); }
            const li = el('li');
            li.append(AD.makeInline((ol || ul)[1], flag));
            list.append(li);
          } else { endList(); buf.push(line); }
        });
        endList(); flush();
      });
    });
    return out;
  }

  async function figureNode(fig) {
    const wait = async (ms) => { const t0 = Date.now(); while (!window.Chart && Date.now() - t0 < ms) await new Promise((r) => setTimeout(r, 100)); return !!window.Chart; };
    const fc = el('figcaption', { textContent: fig.caption });
    const figure = el('figure', { className: 'doc-fig' });
    if (!(await wait(4000))) { figure.append(el('p', { className: 'muted', textContent: '[Chart could not be drawn: Chart.js did not load]' }), fc); return figure; }
    const c = document.createElement('canvas');
    c.width = 1000; c.height = 520;
    const labels = fig.labels.concat(fig.forecast ? fig.forecast.labels : []);
    const pad = (n) => new Array(n).fill(null);
    const datasets = [{ label: fig.series_name, data: fig.values.concat(fig.forecast ? pad(fig.forecast.labels.length) : []),
      borderColor: '#1d4ed8', backgroundColor: fig.type === 'bar' ? '#3b82f6' : 'rgba(59,130,246,.15)', tension: 0.25, pointRadius: 4 }];
    if (fig.forecast) datasets.push({ label: 'Linear-trend projection', borderDash: [8, 6], borderColor: '#dc2626', backgroundColor: '#dc2626', pointRadius: 4,
      data: pad(fig.values.length - 1).concat([fig.values[fig.values.length - 1]], fig.forecast.values) });
    const chart = new window.Chart(c, {
      type: fig.type === 'bar' ? 'bar' : 'line', data: { labels, datasets },
      options: { animation: false, responsive: false, devicePixelRatio: 1, spanGaps: false,
        plugins: { legend: { display: !!fig.forecast, labels: { font: { size: 16 } } } },
        scales: { x: { ticks: { font: { size: 16 } } }, y: { beginAtZero: fig.type === 'bar', title: { display: true, text: fig.series_name, font: { size: 16 } }, ticks: { font: { size: 16 } } } } },
      plugins: [{ id: 'bg', beforeDraw(ch) { const x = ch.ctx; x.save(); x.fillStyle = '#fff'; x.fillRect(0, 0, ch.width, ch.height); x.restore(); } }],
    });
    await new Promise((r) => setTimeout(r, 60));
    const img = el('img', { src: c.toDataURL('image/png'), alt: fig.title });
    img.width = 470; img.height = 244;
    chart.destroy();
    figure.append(img, fc);
    return figure;
  }

  async function buildDocument(res) {
    const nodes = [];
    const ieee = res.numbering === 'roman';
    nodes.push(el('h1', { className: 'doc-title', textContent: res.title }));
    nodes.push(el('p', { className: 'doc-sub', textContent: `${res.style_label} · ${new Date().toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })}` }));
    const ab = el('p', { className: 'doc-abstract' });
    ab.append(el('b', { textContent: res.abstract_label + '—' }), AD.makeInline(res.abstract, res.abstract_unverified || []));
    nodes.push(ab);
    if (res.keywords && res.keywords.length) {
      const kw = el('p', { className: 'doc-keywords' });
      kw.append(el('b', { textContent: 'Index Terms—' }), res.keywords.join(', '));
      nodes.push(kw);
    }
    const seenEq = new Set();
    const figHost = res.sections.findIndex((s) => s.role === 'results' || s.role === 'findings');
    const hostIdx = figHost >= 0 ? figHost : Math.min(1, res.sections.length - 1);
    for (let i = 0; i < res.sections.length; i++) {
      const s = res.sections[i];
      const label = res.numbering === 'none' || !s.number ? s.heading : `${s.number}. ${s.heading}`;
      nodes.push(el('h2', { className: 'doc-h' + (ieee ? ' ieee' : ''), textContent: label }));
      const body = blocksFromText(s.text, s.unverified || [], seenEq);
      nodes.push(...body.slice(0, 1));
      if (i === hostIdx) for (const f of res.figures || []) nodes.push(await figureNode(f));
      nodes.push(...body.slice(1));
      if (s.failed) nodes.push(el('p', { className: 'doc-p muted', textContent: '[This section could not be generated. Use Generate again or write it manually.]' }));
    }
    if (res.references && res.references.length) {
      nodes.push(el('h2', { className: 'doc-h ieee', textContent: 'References' }));
      res.references.forEach((r) => nodes.push(el('p', { className: 'doc-refs', textContent: `[${r.n}] ${r.title}. [Online]. Available: ${r.url}. Accessed: ${r.accessed}.` })));
    }
    return nodes;
  }

  // ====================================================================== dialog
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

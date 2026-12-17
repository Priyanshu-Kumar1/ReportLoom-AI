// ReportLoom AI: autocomplete + "Generate document" dialog with a live step-by-step breakdown.
// API base: window.ANALYDOCS_API, or localStorage "ANALYDOCS_API", or the hosted default.
(() => {
  'use strict';
  const page = document.getElementById('page');
  if (!page) return;
  const AD = (window.AD = window.AD || {});
  let stored = null;
  try { stored = localStorage.getItem('ANALYDOCS_API'); } catch (e) { /* storage blocked */ }
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
  const API = (window.ANALYDOCS_API || stored || (local ? `${location.protocol}//${location.hostname}:8000` : location.origin)).replace(/\/$/, '');
  const $ = (s, r = document) => r.querySelector(s);

  async function post(path, body, signal) {
    const r = await fetch(`${API}/api/ai/${path}/`, {
      method: 'POST', credentials: 'include', signal,
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    if (r.status === 401 || r.status === 403) { window.location.replace('/auth'); throw new Error('Please log in first.'); }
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
  const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
  // Nothing in the UI says which model or machine does the work.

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
    // ISO dates (market data) become short month labels; years and categories stay as they are
    const fmt = (l) => (/^\d{4}-\d{2}-\d{2}$/.test(l) ? new Date(l + 'T00:00:00').toLocaleDateString(undefined, { month: 'short', year: '2-digit' }) : l);
    const labels = fig.labels.concat(fig.forecast ? fig.forecast.labels : []).map(fmt);
    const pad = (n) => new Array(n).fill(null);
    const last = fig.values[fig.values.length - 1];
    const datasets = [{ label: fig.series_name, data: fig.values.concat(fig.forecast ? pad(fig.forecast.labels.length) : []),
      borderColor: '#1d4ed8', backgroundColor: fig.type === 'bar' ? '#3b82f6' : 'rgba(59,130,246,.15)', tension: 0.25, pointRadius: fig.values.length > 30 ? 0 : 4 }];
    if (fig.forecast) {
      const lead = pad(fig.values.length - 1);
      datasets.push({ label: 'Linear-trend projection (statistical estimate)', borderDash: [8, 6], borderColor: '#dc2626', backgroundColor: '#dc2626', pointRadius: 3,
        data: lead.concat([last], fig.forecast.values) });
      if (fig.forecast.lo) {                          // 80% band as two fine dotted lines, hidden from the legend
        const band = (arr) => lead.concat([last], arr);
        datasets.push({ label: 'band-lo', borderDash: [2, 4], borderColor: 'rgba(220,38,38,.55)', pointRadius: 0, borderWidth: 1.5, data: band(fig.forecast.lo) },
          { label: 'band-hi', borderDash: [2, 4], borderColor: 'rgba(220,38,38,.55)', pointRadius: 0, borderWidth: 1.5, data: band(fig.forecast.hi) });
      }
    }
    const chart = new window.Chart(c, {
      type: fig.type === 'bar' ? 'bar' : 'line', data: { labels, datasets },
      options: { animation: false, responsive: false, devicePixelRatio: 1, spanGaps: false,
        plugins: { legend: { display: !!fig.forecast, labels: { font: { size: 15 }, filter: (it) => !String(it.text).startsWith('band-') } } },
        scales: { x: { ticks: { font: { size: 16 }, maxTicksLimit: 9, maxRotation: 0 } }, y: { beginAtZero: fig.type === 'bar', title: { display: true, text: fig.series_name, font: { size: 16 } }, ticks: { font: { size: 16 } } } } },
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
    const dis = res.disclaimer || {};
    if (dis.level === 'financial' || dis.level === 'research') {        // a short notice on top, the full disclaimer at the end
      const when = res.research && res.research.retrieved ? res.research.retrieved : '';
      nodes.push(el('p', { className: 'doc-note', textContent: `⚠ AI-generated from internet sources retrieved on ${when}. ` +
        (dis.level === 'financial' ? 'Prices, trends and projections are estimates and can be wrong; this is not financial advice. ' : 'It may be incomplete or wrong. ') +
        'See the disclaimer and References at the end.' }));
    }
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
    if (dis.text) {
      const body = cap(dis.text.replace(/^Disclaimer:\s*/i, ''));
      const d = el('p', { className: 'doc-disclaimer' });
      d.append(el('b', { textContent: dis.level === 'standard' ? 'Note. ' : 'Disclaimer. ' }), body);
      nodes.push(d);
    }
    if (res.references && res.references.length) {
      const pb = el('div', { className: 'page-break', contentEditable: 'false' });   // the references get a page of their own
      nodes.push(pb, el('h2', { className: 'doc-h ieee', textContent: 'References' }));
      res.references.forEach((r) => nodes.push(el('p', { className: 'doc-refs',
        textContent: r.text || `[${r.n}] ${r.title}. [Online]. Available: ${r.url}. Accessed: ${r.accessed}.` })));
    }
    return nodes;
  }

  // ====================================================================== dialog
  function openGenerate(opts) {
    if (document.getElementById('ai-gen')) return;
    let abort = null, timerId = null;
    const wrap = el('div', { id: 'ai-gen' });
    const card = el('div', { className: 'gen-card', role: 'dialog', 'aria-label': 'Generate a document' });
    wrap.append(card);
    document.body.appendChild(wrap);
    const close = () => { if (abort) abort.abort(); clearInterval(timerId); wrap.remove(); };
    wrap.addEventListener('mousedown', (e) => { if (e.target === wrap && !abort) close(); });

    function showForm(prefill = {}) {
      card.innerHTML = '';
      const topic = el('input', { placeholder: 'Topic, e.g. Growth of solar power capacity in India', value: prefill.topic || '' });
      const data = el('textarea', { rows: 4, placeholder: 'Your data or notes (optional). To get a chart + forecast, paste numbers like:\nInstalled capacity in GW\n2019: 30\n2020: 36\n2021: 49', value: prefill.data || '' });
      const urls = el('textarea', { rows: 2, placeholder: 'News / article URLs, one per line (optional, max 5). Only pages that are really read are cited.', value: prefill.urls || '' });
      const opt = (v, t, sel) => el('option', { value: v, textContent: t, selected: !!sel });
      const style = el('select', {}, [opt('ieee', 'IEEE-style paper', 1), opt('report', 'Report'), opt('article', 'Article')]);
      const pages = el('select', {}, [opt('', 'Auto (model decides)', 1), ...[1, 2, 3, 4, 5, 6].map((n) => opt(String(n), n + (n === 1 ? ' page' : ' pages')))]);
      const mode = el('select', {}, [opt('fast', 'Fast', 1), Object.assign(opt('balanced', 'Balanced (coming soon)'), { disabled: true }), Object.assign(opt('quality', 'Thorough (coming soon)'), { disabled: true })]);
      if (prefill.style) style.value = prefill.style;
      if (prefill.pages != null) pages.value = prefill.pages;
      if (prefill.mode === 'fast') mode.value = 'fast';   // the other modes are not available yet
      const dFrom = el('input', { type: 'date', value: prefill.date_from || '' }), dTo = el('input', { type: 'date', value: prefill.date_to || '' });
      const research = el('select', {}, [opt('auto', 'Auto · the model decides', 1), opt('on', 'Always search the internet'), opt('off', 'Off · use only what I give')]);
      if (prefill.research) research.value = prefill.research;
      const lab = (t, n) => el('label', { textContent: t }, [n]);
      const err = el('div', { className: 'gen-err', hidden: true });
      const go = el('button', { className: 'primary', textContent: 'Generate' });
      const cancel = el('button', { className: 'ghost', textContent: 'Close' });
      card.append(el('h3', { textContent: '✨ Generate a complete document' }), topic, data, urls,
        el('div', { className: 'gen-grid' }, [lab('Document type', style), lab('Length', pages), lab('Quality', mode), lab('Web research', research), lab('From', dFrom), lab('To', dTo)]),
        el('div', { className: 'gen-hint', textContent: 'Structure follows the chosen template (abstract, numbered sections, conclusion, references). With web research on, the model decides whether your topic needs current news, papers or market data and searches for them (only your topic is sent to search engines, never your pasted data). Charts and projections are computed from real data, not invented.' }),
        err, el('div', { className: 'gen-row' }, [go, cancel]));
      cancel.onclick = close;
      topic.focus();
      go.onclick = () => {
        if (!topic.value.trim()) { err.hidden = false; err.textContent = 'Please enter a topic.'; return; }
        run({ topic: topic.value.trim(), data: data.value, urls: urls.value, style: style.value, pages: pages.value, mode: mode.value, research: research.value, date_from: dFrom.value, date_to: dTo.value });
      };
    }

    // ---------- live breakdown
    const STEP_W = { resources: 2, research_plan: 4, research: 10, sources: 4, sizing: 6, outline: 8, figures: 2, sections: 44, abstract: 8, polish: 8, references: 2, assemble: 6 };
    const KIND = { news: '📰 news', web: '🌐 web', wiki: '📖 wiki', paper: '📄 paper', data: '📊 data' };
    const TITLES = { resources: 'Preparing', research_plan: 'Does this topic need the internet?', research: 'Searching the internet', sources: 'Reading sources', sizing: 'Title, length and keywords', outline: 'Document structure',
      figures: 'Figures and data', sections: 'Writing sections (in parallel)', abstract: 'Abstract', polish: 'Polishing',
      references: 'References', assemble: 'Building the document' };

    async function run(form) {
      abort = new AbortController();
      const t0 = Date.now();
      card.innerHTML = '';
      const head = el('div', { className: 'prog-head' }, [el('h3', { textContent: 'Generating: ' + form.topic.slice(0, 80) })]);
      const clock = el('span', { className: 'stp-ms', textContent: '0.0 s' });
      head.append(clock);
      const bar = el('i'); const barWrap = el('div', { className: 'prog-bar' }, [bar]);
      const list = el('div', { className: 'prog' });
      const cancel = el('button', { className: 'ghost', textContent: 'Cancel' });
      card.append(head, barWrap, list, el('div', { className: 'gen-row' }, [cancel]));
      timerId = setInterval(() => (clock.textContent = ((Date.now() - t0) / 1000).toFixed(1) + ' s'), 100);
      cancel.onclick = () => { abort.abort(); };

      const steps = {}, done = new Set();
      let secTotal = 0, secDone = 0;
      const pct = () => {
        const tot = Object.values(STEP_W).reduce((a, b) => a + b, 0);
        let v = [...done].reduce((a, id) => a + (STEP_W[id] || 0), 0);
        if (!done.has('sections') && secTotal) v += STEP_W.sections * (secDone / secTotal);
        bar.style.width = Math.min(100, (v / tot) * 100) + '%';
      };
      function step(id, label) {
        if (steps[id]) return steps[id];
        const ic = el('span', { className: 'stp-ic' }), ms = el('span', { className: 'stp-ms' });
        const d = el('div', { className: 'stp-d' });
        const box = el('div', { className: 'stp' }, [el('div', { className: 'stp-top' }, [ic, el('span', { className: 'stp-t', textContent: label || TITLES[id] || id }), ms]), d]);
        list.append(box);
        return (steps[id] = { box, ic, ms, d, t0: Date.now() });
      }
      const setRun = (s) => { s.box.classList.add('run'); s.box.classList.remove('err'); s.ic.innerHTML = '<span class="spin"></span>'; };
      const setDone = (id, ok = true) => {
        const s = step(id);
        s.box.classList.remove('run'); s.box.classList.toggle('err', !ok);
        s.ic.textContent = ok ? '✓' : '✗';
        s.ms.textContent = ((Date.now() - s.t0) / 1000).toFixed(1) + ' s';
        done.add(id); pct();
      };
      const line = (s, html, cls) => { const d = el('div', cls ? { className: cls } : {}); d.innerHTML = html; s.d.append(d); return d; };
      const E = (t) => String(t == null ? '' : t).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
      
      const secRows = {}, polRows = {};

      function onEvent(ev) {
        if (ev.type === 'step') {
          const s = step(ev.id, ev.label);
          if (ev.status === 'start') { if (ev.label) s.box.querySelector('.stp-t').textContent = ev.label; s.t0 = Date.now(); setRun(s); }
          else {
            const d = ev.detail || {};
            if (ev.id === 'resources') line(s, 'Ready to start');
            if (ev.id === 'sources') line(s, `${E(d.ok)} page(s) read · ${E(d.chunks)} text chunks`);
            if (ev.id === 'research_plan') {
              line(s, d.needs_web ? '🌐 <b>Yes</b>: ' + E(d.reason || 'live information is needed') : '✓ <b>No</b>: ' + E(d.reason || 'a timeless topic; no search needed'));
              if (d.needs_web) {
                const want = [d.news && '📰 news', d.papers && '📄 research papers', d.fx && `📊 ${d.fx[0]}/${d.fx[1]} market data`].filter(Boolean);
                if (want.length) line(s, 'Looking for: ' + want.join(' · '));
                (d.queries || []).forEach((q) => line(s, `🔎 <span class="muted">“${E(q)}”</span>`));
              }
              
            }
            if (ev.id === 'research') line(s, `Found <b>${E(d.total)}</b> usable source(s): ` + Object.entries(d.counts || {}).map(([k, v]) => `${v}× ${KIND[k] || k}`).join(' · '));
            if (ev.id === 'sizing') {
              line(s, `<b>${E(d.title)}</b>`); line(s, `Length: <b>${E(d.pages)} page(s)</b> · keywords: ${E((d.keywords || []).join(', ') || '-')}`);
              
            }
            if (ev.id === 'outline') {
              (d.sections || []).forEach((x, i) => line(s, `${i + 1}. <b>${E(x.heading)}</b> <span class="stp-ms">~${E(x.target_words)} words</span>`));
              
              secTotal = (d.sections || []).length;
            }
            if (ev.id === 'figures') { s.box.querySelector('.stp-t').textContent = ev.label || TITLES.figures; line(s, E(d.note), 'muted'); }
            if (ev.id === 'references') line(s, E(d.note), 'muted');
            if (ev.id === 'abstract') line(s, `${E(d.words)} words`);
            setDone(ev.id);
          }
        } else if (ev.type === 'search') {
          line(step('research'), `🔎 ${E(KIND[ev.kind] || ev.kind)} · “${E(ev.query)}” <span class="stp-ms">${E(ev.count)} result(s)</span>`);
        } else if (ev.type === 'source' && ev.kind) {         // found by the internet search
          const when = ev.date ? ` · ${E(ev.date)}` : '';
          line(step('research'), `<span class="badge">${E(KIND[ev.kind] || ev.kind)}</span> ${E((ev.title || '').slice(0, 90))} <span class="stp-ms">${E(ev.publisher || '')}${when}${ev.read ? ' · full text' : ''}</span>`);
        } else if (ev.type === 'source') {
          const s = step('sources');
          line(s, ev.ok ? `✓ ${E(ev.title)} <span class="stp-ms">${E(ev.chunks)} chunks · ${E(ev.ms)} ms</span>` : `✗ ${E(ev.url)} <span class="badge err">${E(ev.error)}</span>`);
        } else if (ev.type === 'section') {
          const s = step('sections');
          let r = secRows[ev.index];
          if (!r) {
            r = secRows[ev.index] = { ic: el('span', { className: 'stp-ic' }), t: el('span'), w: el('span', { className: 'stp-ms' }), b: el('span') };
            s.d.append(el('div', { className: 'row-s' }, [r.ic, r.t, r.w, r.b]));
          }
          if (ev.status === 'start') { r.ic.innerHTML = '<span class="spin"></span>'; r.t.textContent = `${ev.index + 1}. ${ev.heading}`; r.w.textContent = `~${ev.target_words} w`; }
          else if (ev.status === 'done') {
            secDone++; pct();
            r.ic.textContent = '✓'; r.t.textContent = `${ev.index + 1}. ${ev.heading}`; r.t.title = ev.preview || '';
            r.w.textContent = `${ev.words}/${ev.target_words} w · ${(ev.ms / 1000).toFixed(1)} s`;
            r.b.innerHTML = ''  +
              (ev.unverified && ev.unverified.length ? ` <span class="badge warn" title="${E(ev.unverified.join(', '))}">⚠ ${ev.unverified.length} to verify</span>` : '');
          } else { secDone++; pct(); r.ic.textContent = '✗'; r.t.textContent = `${ev.index + 1}. ${ev.heading}`; r.b.innerHTML = `<span class="badge err">${E(ev.error)}</span>`; }
        } else if (ev.type === 'polish') {
          const s = step('polish');
          let r = polRows[ev.name];
          if (!r) { r = polRows[ev.name] = { ic: el('span', { className: 'stp-ic' }), t: el('span', { textContent: ev.name }), w: el('span', { className: 'stp-ms' }), b: el('span') }; s.d.append(el('div', { className: 'row-s' }, [r.ic, r.t, r.w, r.b])); }
          if (ev.status === 'start') r.ic.innerHTML = '<span class="spin"></span>';
          else if (ev.status === 'done') { r.ic.textContent = '✓'; r.w.textContent = (ev.ms / 1000).toFixed(1) + ' s'; r.b.innerHTML = ''; }
          else { r.ic.textContent = '✗'; r.b.innerHTML = `<span class="badge err" title="${E(ev.error)}">kept draft</span>`; }
        }
      }

      try {
        const resp = await post('generate/stream', {
          topic: form.topic, data: form.data, mode: form.mode, style: form.style, pages: form.pages ? +form.pages : null,
          urls: form.urls.split('\n').map((s) => s.trim()).filter(Boolean), research: form.research || 'auto',
          date_from: form.date_from || '', date_to: form.date_to || '',
        }, abort.signal);
        const reader = resp.body.getReader(), dec = new TextDecoder();
        let buf = '', result = null;
        for (;;) {
          const { value, done: fin } = await reader.read();
          if (fin) break;
          buf += dec.decode(value, { stream: true });
          let nl;
          while ((nl = buf.indexOf('\n')) >= 0) {
            const raw = buf.slice(0, nl).trim();
            buf = buf.slice(nl + 1);
            if (!raw) continue;
            const ev = JSON.parse(raw);
            if (ev.type === 'error') { const e = new Error(ev.error); e.code = ev.code; throw e; }
            if (ev.type === 'done') result = ev.result; else onEvent(ev);
          }
        }
        if (!result) throw new Error('The server ended the stream before the document was finished.');

        const sA = step('assemble'); sA.t0 = Date.now(); setRun(sA);
        const nodes = await buildDocument(result);
        AD.insertBlocks(nodes);
        await new Promise((r) => setTimeout(r, 700));                // let pagination and the charts settle
        await save({ topic: form.topic, style: result.style });      // stored for this user: it will appear on the console
        line(sA, `Inserted ${nodes.length} blocks · ${(AD.sheets().length)} page(s)`);
        setDone('assemble');
        bar.style.width = '100%';
        clearInterval(timerId);
        const st = result.stats;
        const sum = el('div', { className: 'prog-sum' });
        sum.innerHTML = `<b>✓ Done in ${(st.ms / 1000).toFixed(1)} s</b><div>${E(st.words)} words · ${result.sections.length} sections · ${(result.figures || []).length} figure(s) · ${(result.references || []).length} reference(s)</div>` +
          (st.unverified_numbers ? `<div>⚠ <b>${st.unverified_numbers}</b> number(s) in the text were not found in your data or sources. They are highlighted in yellow in the document: please check them (click a highlight to dismiss it).</div>` : '<div>All numbers in the text come from your data or the sources you gave.</div>') +
          ((result.references || []).length ? `<div>📚 ${(result.references || []).length} reference(s) listed on their own page${result.research && result.research.used ? ' · researched on the internet on ' + E(result.research.retrieved) : ''}.</div>`
            : '<div class="muted">No sources were supplied or found, so there is no reference list. Add article URLs, or turn web research on.</div>') +
          (result.disclaimer && result.disclaimer.level !== 'standard' ? `<div>⚠ ${E(cap(result.disclaimer.text.replace(/^Disclaimer:\s*/i, '')))}</div>` : '');
        const again = el('button', { className: 'ghost', textContent: 'Generate another' }), fin = el('button', { className: 'primary', textContent: 'Close' });
        card.replaceChild(sum, card.querySelector('.gen-row'));
        card.append(el('div', { className: 'gen-row' }, [fin, again]));
        fin.onclick = close;
        again.onclick = () => { abort = null; showForm(form); };
        abort = null;
      } catch (e) {
        clearInterval(timerId);
        const cancelled = e.name === 'AbortError';
        const box = el('div', { className: 'gen-err', textContent: cancelled ? 'Cancelled.' : '⚠ ' + e.message });
        const back = el('button', { className: 'primary', textContent: 'Back' }), x = el('button', { className: 'ghost', textContent: 'Close' });
        card.replaceChild(box, card.querySelector('.gen-row'));
        card.append(el('div', { className: 'gen-row' }, [back, x]));
        abort = null;
        back.onclick = () => showForm(form);
        x.onclick = close;
      }
    }
    if (opts && opts.auto) run(opts.auto); else showForm();
  }

  // ====================================================================== saving: every document is stored for its owner
  const store = { id: null, timer: null, saving: false, dirty: false, loading: false };
  const setState = (t, kind) => { const e = document.getElementById('saveState'); if (e) { e.textContent = t; e.dataset.state = kind || ''; } };
  const serialize = () => AD.sheets().map((s) => { const f = s.querySelector(':scope > .flow'); return f ? [...f.children].map((c) => c.outerHTML).join('') : ''; }).join('');
  async function save(extra) {
    const st = AD.stats();
    if (!store.id && st.words < 5) return;                       // nothing worth saving yet
    if (store.saving) { store.dirty = true; return; }
    const title = ((document.querySelector('#page-wrapper .flow h1') || {}).textContent || '').trim().slice(0, 200) || 'Untitled';
    store.saving = true;
    setState('Saving…', 'saving');
    try {
      const r = await fetch(`${API}/api/ai/documents/${store.id ? store.id + '/' : ''}`, {
        method: store.id ? 'PUT' : 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title, content: serialize(), words: st.words, pages: st.pages, ...(extra && extra.type !== 'input' ? extra : {}) }),
      });
      if (r.status === 401 || r.status === 403) { window.location.replace('/auth'); return; }
      if (!r.ok) throw new Error('save failed');
      const d = await r.json();
      if (!store.id) { store.id = d.id; history.replaceState(null, '', '?doc=' + d.id); }   // the address now points at this document
      setState('✓ Saved', 'saved');
    } catch (e) { setState('⚠ Not saved', 'error'); }
    finally { store.saving = false; if (store.dirty) { store.dirty = false; scheduleSave(); } }
  }
  function scheduleSave() {
    if (store.loading || (!store.id && AD.stats().words < 5)) return;
    clearTimeout(store.timer);
    setState('Unsaved changes…', 'dirty');
    store.timer = setTimeout(save, 1800);
  }
  AD.saveNow = save;
  new MutationObserver(scheduleSave).observe(document.getElementById('page-wrapper'), { childList: true, subtree: true, characterData: true });

  // reopen a saved document: /editor?doc=<id>. Stored HTML is cleaned before it is put back on the page.
  const cleanHtml = (html) => {
    const t = document.createElement('template');
    t.innerHTML = html;
    t.content.querySelectorAll('script,iframe,object,embed,link,style,meta,form').forEach((n) => n.remove());
    t.content.querySelectorAll('*').forEach((n) => [...n.attributes].forEach((a) => {
      const v = a.value.trim().toLowerCase();
      if (a.name.startsWith('on') || (['href', 'src', 'xlink:href'].includes(a.name) && v.startsWith('javascript:'))) n.removeAttribute(a.name);
    }));
    return t.content;
  };
  const wanted = new URLSearchParams(location.search).get('doc');
  if (wanted) {
    store.loading = true;
    setState('Loading…', 'saving');
    fetch(`${API}/api/ai/documents/${encodeURIComponent(wanted)}/`, { credentials: 'include' }).then(async (r) => {
      if (r.status === 401 || r.status === 403) { window.location.replace('/auth'); return; }
      if (!r.ok) { setState('⚠ Document not found', 'error'); return; }
      const d = await r.json();
      store.id = d.id;
      AD.loadContent(cleanHtml(d.content));
      document.title = `${d.title} – ReportLoom AI`;
      setState('✓ Saved', 'saved');
    }).catch(() => setState('⚠ Could not load', 'error')).finally(() => setTimeout(() => { store.loading = false; }, 1200));
  }

  window.openAIGenerate = openGenerate;

  // Coming from the console page: generate straight away with what was entered there
  try {
    const raw = sessionStorage.getItem('ad_autogen');
    if (raw) { sessionStorage.removeItem('ad_autogen'); setTimeout(() => openGenerate({ auto: JSON.parse(raw) }), 300); }
  } catch (e) { /* no handoff */ }
})();

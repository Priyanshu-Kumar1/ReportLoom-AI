// ReportLoom editor core: page sheets + pagination, zoom, side panels, fonts, LaTeX equations,
// and fixes for controls that did nothing. Loaded after editor.js / NavigationPanel.js / components.
(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const area = $('#editor-area'), wrapper = $('#page-wrapper'), page = $('#page');
  if (!area || !wrapper || !page) return;
  const AD = (window.AD = window.AD || {});

  const SIZES = { A4: [794, 1123], Letter: [816, 1056], Legal: [816, 1344] };
  const layout = { size: 'A4', landscape: false, margin: 72, bodyFont: 'Times New Roman', headingFont: 'Times New Roman', lineHeight: 1.5 };
  let zoom = 1, userZoomed = false, paginating = false;

  // Some component scripts increment counters that were never initialised (ids became "…-NaN").
  if (typeof counts !== 'undefined') Object.assign(counts, { bulletList: 0, numberedList: 0, quote: 0, horizontalLine: 0 });
  try { document.execCommand('defaultParagraphSeparator', false, 'p'); } catch (e) { /* unsupported */ }

  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  // ------------------------------------------------------------------ selection memory
  // Ribbon selects steal focus, so remember the last selection made inside the document.
  let lastSel = null;
  const inDoc = (n) => !!n && wrapper.contains(n.nodeType === 3 ? n.parentNode : n);
  function saveSel() {
    const s = getSelection();
    if (!s || !s.rangeCount) return null;
    const r = s.getRangeAt(0);
    return { sc: r.startContainer, so: r.startOffset, ec: r.endContainer, eo: r.endOffset };
  }
  function restoreSel(o = lastSel) {
    if (!o || !document.contains(o.sc) || !document.contains(o.ec)) return false;
    try {
      const r = document.createRange();
      r.setStart(o.sc, o.so);
      r.setEnd(o.ec, o.eo);
      const s = getSelection();
      s.removeAllRanges();
      s.addRange(r);
      return true;
    } catch (e) { return false; }
  }
  // Before any formatting command: keep a valid current selection, else restore the remembered one, and
  // give the document focus back (clicking a ribbon select moves focus away from it).
  function prepareEdit() {
    const s = getSelection();
    const cur = s && s.rangeCount && inDoc(s.anchorNode) ? saveSel() : lastSel;
    if (!cur || !document.contains(cur.sc)) return false;
    const node = cur.sc.nodeType === 3 ? cur.sc.parentNode : cur.sc;
    const flow = node.closest ? node.closest('.flow') : null;
    if (flow && document.activeElement !== flow) flow.focus({ preventScroll: true });
    return restoreSel(cur);
  }
  document.addEventListener('selectionchange', () => {
    const s = getSelection();
    if (s && s.rangeCount && inDoc(s.anchorNode) && !paginating) lastSel = saveSel();
  });
  // keep the text selection when a ribbon button is pressed
  document.addEventListener('mousedown', (e) => {
    if (e.target.closest('#ribbonContainer button, #floatingToolbar button, .sidebar-toggle, #sidePanel button')) e.preventDefault();
  });

  // ------------------------------------------------------------------ sheets and pagination
  const dims = () => { const [w, h] = SIZES[layout.size]; return layout.landscape ? [h, w] : [w, h]; };
  const sheets = () => [page, ...$$(':scope > .sheet', wrapper)];

  function flowOf(sheet) {
    let f = $(':scope > .flow', sheet);
    if (!f) {
      f = document.createElement('div');
      f.className = 'flow';
      f.contentEditable = 'true';
      f.spellcheck = true;
      sheet.prepend(f);
    }
    return f;
  }
  function sizeSheet(s) {
    const [w, h] = dims();
    s.style.width = w + 'px';
    s.style.height = h + 'px';
  }
  function newSheet() {
    const s = document.createElement('div');
    s.className = 'sheet';
    wrapper.appendChild(s);
    sizeSheet(s);
    return s;
  }
  function normalizeFlow(flow) {
    [...flow.childNodes].forEach((n) => {
      if (n.nodeType === 3 && n.textContent.trim()) {
        const p = document.createElement('p');
        flow.replaceChild(p, n);
        p.appendChild(n);
      } else if (n.nodeType === 3) flow.removeChild(n);
    });
  }
  function overflows(flow) {
    const last = flow.lastElementChild;
    if (!last) return false;
    const mb = parseFloat(getComputedStyle(last).marginBottom) || 0;
    return last.offsetTop + last.offsetHeight + mb > flow.clientHeight - layout.margin + 1;
  }

  const observer = new MutationObserver(() => schedule());
  const observe = () => observer.observe(wrapper, { childList: true, subtree: true, characterData: true });

  function paginate() {
    if (paginating) return;
    paginating = true;
    observer.disconnect();
    const keepSel = saveSel() || lastSel;
    const z = wrapper.style.zoom;
    wrapper.style.zoom = '1';                       // measure at 100% so offsets are not scaled
    try {
      const all = sheets();
      const flows = all.map(flowOf);
      flows.forEach(normalizeFlow);
      const blocks = flows.flatMap((f) => [...f.children]);
      blocks.forEach((b) => b.remove());
      let i = 0, cur = flows[0], forceNew = false;
      for (const b of blocks) {
        if (forceNew && cur.children.length) { i++; cur = flows[i] || (flows[i] = flowOf(newSheet())); }
        forceNew = false;
        cur.appendChild(b);
        if (b.classList.contains('page-break')) { forceNew = true; continue; }
        if (overflows(cur) && cur.children.length > 1) {
          cur.removeChild(b);
          const prev = cur.lastElementChild;
          const carry = prev && /^H[1-6]$/.test(prev.tagName) && cur.children.length > 1 ? prev : null;  // keep headings with their text
          if (carry) cur.removeChild(carry);
          i++; cur = flows[i] || (flows[i] = flowOf(newSheet()));
          if (carry) cur.appendChild(carry);
          cur.appendChild(b);
        }
      }
      for (let k = flows.length - 1; k > i; k--) flows[k].parentElement.remove();   // drop unused trailing sheets
      renumberEquations();
      pageNumbers();
    } finally {
      wrapper.style.zoom = z;
      if (keepSel) restoreSel(keepSel);
      observe();
      paginating = false;
    }
    window.dispatchEvent(new CustomEvent('ad:paginated'));
  }
  function pageNumbers() {
    const all = sheets();
    all.forEach((s, i) => {
      let n = $(':scope > .page-no', s);
      if (!n) { n = document.createElement('div'); n.className = 'page-no'; n.contentEditable = 'false'; s.appendChild(n); }
      n.textContent = `${i + 1} / ${all.length}`;
    });
  }

  let timer = null;
  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const multi = sheets().length > 1;
      if (multi || sheets().some((s) => overflows(flowOf(s)))) paginate();
      refreshPanels();
    }, 300);
  }

  function applySize() {
    const sel = $('#pageSizeSelect');
    if (sel && SIZES[sel.value]) layout.size = sel.value;
    const [w, h] = dims();
    wrapper.style.width = w + 'px';
    wrapper.style.setProperty('--margin', layout.margin + 'px');
    wrapper.style.setProperty('--body-font', `'${layout.bodyFont}', serif`);
    wrapper.style.setProperty('--heading-font', `'${layout.headingFont}', serif`);
    wrapper.style.setProperty('--lh', String(layout.lineHeight));
    sheets().forEach(sizeSheet);
    if (typeof window.drawRulers === 'function') { try { window.drawRulers(); } catch (e) { /* ruler is cosmetic */ } }
    alignRulers();
    paginate();
    if (!userZoomed) fitWidth(true);
    refreshPanels();
    if (sel) sel.value = layout.size;
  }
  window.updatePageSize = applySize;

  function alignRulers() {
    const ry = $('#rulerY'), rx = $('#rulerX');
    if (ry && ry.parentElement !== wrapper) wrapper.appendChild(ry);   // so both rulers scale with the page
    if (rx && rx.parentElement !== wrapper) wrapper.appendChild(rx);
    if (ry) { ry.style.left = '-22px'; ry.style.top = page.offsetTop + 'px'; }
    if (rx) { rx.style.left = page.offsetLeft + 'px'; rx.style.top = '0px'; }
  }

  // ------------------------------------------------------------------ zoom
  const STEPS = [0.25, 0.33, 0.5, 0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4];
  function setZoom(z, anchor) {
    const old = zoom;
    zoom = clamp(Math.round(z * 100) / 100, 0.25, 4);
    window.editorZoom = zoom;
    wrapper.style.zoom = String(zoom);
    if (anchor) {                                    // keep the point under the pointer fixed
      const k = zoom / old;
      area.scrollLeft = (area.scrollLeft + anchor.x) * k - anchor.x;
      area.scrollTop = (area.scrollTop + anchor.y) * k - anchor.y;
    }
    const label = $('#zoomLabel');
    if (label) label.textContent = Math.round(zoom * 100) + '%';
    area.dispatchEvent(new CustomEvent('ad:zoom', { detail: zoom }));
  }
  function fitWidth(auto) {
    const w = dims()[0];
    const z = (area.clientWidth - (area.clientWidth < 700 ? 16 : 56)) / w;
    setZoom(auto ? Math.min(1, z) : Math.min(2, z));
    if (!auto) userZoomed = true;
    area.scrollLeft = 0;
  }
  const stepZoom = (dir, anchor) => {
    const next = dir > 0 ? STEPS.find((s) => s > zoom + 0.001) || 4 : [...STEPS].reverse().find((s) => s < zoom - 0.001) || 0.25;
    userZoomed = true;
    setZoom(next, anchor);
  };
  window.zoomIn = () => stepZoom(1, { x: area.clientWidth / 2, y: area.clientHeight / 2 });
  window.zoomOut = () => stepZoom(-1, { x: area.clientWidth / 2, y: area.clientHeight / 2 });
  window.zoomReset = () => { userZoomed = true; setZoom(1); };
  window.zoomFit = () => fitWidth(false);

  // Ctrl + wheel and trackpad pinch (browsers report pinch as ctrl+wheel). Only over the page area, so the
  // rest of the site keeps normal browser zoom.
  area.addEventListener('wheel', (e) => {
    if (!(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    const r = area.getBoundingClientRect();
    userZoomed = true;
    setZoom(zoom * Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0022)), { x: e.clientX - r.left, y: e.clientY - r.top });
  }, { passive: false });
  let overArea = false;
  area.addEventListener('mouseenter', () => (overArea = true));
  area.addEventListener('mouseleave', () => (overArea = false));
  document.addEventListener('keydown', (e) => {
    if (!(e.ctrlKey || e.metaKey) || !(overArea || area.contains(document.activeElement))) return;
    if (e.key === '+' || e.key === '=') { e.preventDefault(); window.zoomIn(); }
    else if (e.key === '-') { e.preventDefault(); window.zoomOut(); }
    else if (e.key === '0') { e.preventDefault(); window.zoomReset(); }
  });
  // touch pinch
  let pinch = null;
  const dist = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
  area.addEventListener('touchstart', (e) => { if (e.touches.length === 2) pinch = { d: dist(e.touches), z: zoom }; }, { passive: true });
  area.addEventListener('touchmove', (e) => {
    if (pinch && e.touches.length === 2) {
      e.preventDefault();
      userZoomed = true;
      const r = area.getBoundingClientRect();
      setZoom(pinch.z * dist(e.touches) / pinch.d, { x: (e.touches[0].clientX + e.touches[1].clientX) / 2 - r.left, y: (e.touches[0].clientY + e.touches[1].clientY) / 2 - r.top });
    }
  }, { passive: false });
  area.addEventListener('touchend', () => (pinch = null));

  function fitHeight() {                              // the editor fills what is left of the window
    const c = $('#container');
    if (!c) return;
    c.style.height = Math.max(320, window.innerHeight - c.getBoundingClientRect().top - 8) + 'px';
  }
  // the toolbar can change height (wrapping, tabs, fonts loading): keep the workspace exactly below it
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(() => fitHeight());
    ['#navbar', '.ribbon-layout'].forEach((s) => { const n = $(s); if (n) ro.observe(n); });
  }
  let rz = null;
  window.addEventListener('resize', () => {
    clearTimeout(rz);
    rz = setTimeout(() => { fitHeight(); if (!userZoomed) fitWidth(true); }, 120);
  });

  // ------------------------------------------------------------------ fonts and formatting
  const SYSTEM_FONTS = new Set(['Arial', 'Verdana', 'Tahoma', 'Trebuchet MS', 'Georgia', 'Times New Roman', 'Courier New', 'Impact', 'Segoe UI', 'Lucida Console']);
  const loadedFonts = new Set();
  function loadFont(f) {                              // one stylesheet per font, so several fonts can coexist
    if (!f || SYSTEM_FONTS.has(f) || loadedFonts.has(f)) return;
    loadedFonts.add(f);
    const l = document.createElement('link');
    l.rel = 'stylesheet';
    l.href = 'https://fonts.googleapis.com/css2?family=' + encodeURIComponent(f).replace(/%20/g, '+') + '&display=swap';
    document.head.appendChild(l);
  }
  const blockAtCaret = () => {
    const s = getSelection();
    let n = s && s.rangeCount ? s.anchorNode : null;
    n = n && n.nodeType === 3 ? n.parentNode : n;
    const flow = n && n.closest ? n.closest('.flow') : null;
    if (!flow) return null;
    while (n && n.parentNode !== flow) n = n.parentNode;
    return n;
  };
  const selectionIsRange = () => { const s = getSelection(); return !!(s && s.rangeCount && !s.isCollapsed && inDoc(s.anchorNode)); };
  window.applyFontFamily = (font) => {
    loadFont(font);
    prepareEdit();
    if (selectionIsRange()) document.execCommand('fontName', false, font);
    else { const b = blockAtCaret(); if (b) b.style.fontFamily = `'${font}', serif`; else { layout.bodyFont = font; applySize(); } }
    schedule();
  };
  window.applyFontSizePx = (px) => {
    prepareEdit();
    if (selectionIsRange()) {
      document.execCommand('styleWithCSS', false, false);
      document.execCommand('fontSize', false, '7');
      $$('font[size="7"]', wrapper).forEach((f) => {
        const span = document.createElement('span');
        span.style.fontSize = px;
        if (f.getAttribute('face')) span.style.fontFamily = `'${f.getAttribute('face')}', serif`;   // keep the font chosen earlier
        if (f.getAttribute('color')) span.style.color = f.getAttribute('color');
        span.innerHTML = f.innerHTML;
        f.replaceWith(span);
      });
    } else { const b = blockAtCaret(); if (b) b.style.fontSize = px; }
    schedule();
  };
  window.execCmd = (cmd) => { prepareEdit(); document.execCommand(cmd, false, null); schedule(); };
  window.execCmdArg = (cmd, val) => { prepareEdit(); document.execCommand(cmd, false, val); schedule(); };
  window.setLineSpacing = (v) => {
    prepareEdit();
    const b = blockAtCaret();
    (selectionIsRange() ? $$('.flow > *', wrapper).filter((n) => getSelection().containsNode(n, true)) : b ? [b] : []).forEach((n) => (n.style.lineHeight = v));
    schedule();
  };
  window.clearFormatting = () => { prepareEdit(); document.execCommand('removeFormat'); const b = blockAtCaret(); if (b) { b.style.fontFamily = b.style.fontSize = b.style.lineHeight = ''; } schedule(); };

  // ribbon tabs: show which one is active
  const _openMenu = window.openMenu;
  window.openMenu = (tab) => {
    if (typeof _openMenu === 'function') _openMenu(tab);
    $$('.menu-tab').forEach((t) => t.classList.toggle('active', t.textContent.trim().toLowerCase() === tab));
    fitHeight();
  };

  // ------------------------------------------------------------------ LaTeX equations (KaTeX)
  let katexP = null;
  function ensureKatex() {
    if (window.katex) return Promise.resolve();
    if (katexP) return katexP;
    katexP = new Promise((res, rej) => {
      const l = document.createElement('link');
      l.rel = 'stylesheet';
      l.href = 'https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.9/katex.min.css';
      document.head.appendChild(l);
      const s = document.createElement('script');
      s.src = 'https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.9/katex.min.js';
      s.onload = res;
      s.onerror = () => { katexP = null; rej(new Error('KaTeX failed to load')); };
      document.head.appendChild(s);
    });
    return katexP;
  }
  function renderMath(el) {
    const target = $('.eq-math', el) || el;
    const display = el.classList.contains('eq-block');
    target.textContent = display ? el.dataset.latex : '$' + el.dataset.latex + '$';   // shown until KaTeX is ready
    ensureKatex().then(() => {
      try { window.katex.render(el.dataset.latex, target, { displayMode: display, throwOnError: true }); el.classList.remove('eq-error'); }
      catch (e) { target.textContent = el.dataset.latex; el.classList.add('eq-error'); el.title = String(e.message || e); }
    }).catch(() => { /* offline: the raw LaTeX stays visible */ });
  }
  function mathEl(latex, display, numbered) {
    latex = String(latex).replace(/\\(?:tag|label)\*?\{[^}]*\}/g, '').trim();   // numbering is automatic: no double (1)(1)
    const el = document.createElement(display ? 'div' : 'span');
    el.className = display ? 'eq-block' : 'eq';
    el.contentEditable = 'false';
    el.dataset.latex = latex;
    if (display) {
      el.dataset.numbered = numbered ? '1' : '0';
      el.innerHTML = '<span class="eq-math"></span><span class="eq-num"></span>';
    }
    renderMath(el);
    return el;
  }
  function renumberEquations() {
    let n = 0;
    $$('.eq-block', wrapper).forEach((b) => { const num = $('.eq-num', b); if (num) num.textContent = b.dataset.numbered === '1' ? `(${++n})` : ''; });
  }
  // Text with $inline$ math and optional highlighted unverified numbers -> DocumentFragment
  AD.makeInline = (text, flag = []) => {
    const frag = document.createDocumentFragment();
    const re = /\$([^$\n]{1,200}?)\$/g;
    // $0.01$ and $x_i$ are math; "$5 and $10" is money (its inner text has spaces at the edges)
    const mathLike = (s) => s === s.trim() && (/[\\^_{}=+*/<>]|[A-Za-z]/.test(s) || /^\d[\d.,]*\d$|^\d$/.test(s));
    const flagRe = flag.length ? new RegExp('(?<![\\w.])(' + flag.map((f) => f.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')(?![\\w])', 'g') : null;
    const addText = (t) => {
      if (!flagRe) { frag.append(t); return; }
      let last = 0, m;
      flagRe.lastIndex = 0;
      while ((m = flagRe.exec(t))) {
        frag.append(t.slice(last, m.index));
        const mk = document.createElement('mark');
        mk.className = 'unverified';
        mk.title = 'Not found in your data or sources. Please verify. (click to dismiss)';
        mk.textContent = m[0];
        frag.append(mk);
        last = m.index + m[0].length;
      }
      frag.append(t.slice(last));
    };
    let last = 0, m;
    while ((m = re.exec(text))) {
      if (!mathLike(m[1])) continue;
      addText(text.slice(last, m.index));
      frag.append(mathEl(m[1], false, false));
      last = m.index + m[0].length;
    }
    addText(text.slice(last));
    return frag;
  };
  AD.mathEl = mathEl;
  wrapper.addEventListener('click', (e) => {          // click a highlighted number to dismiss the warning
    const mk = e.target.closest && e.target.closest('mark.unverified');
    if (mk) { mk.replaceWith(document.createTextNode(mk.textContent)); }
  });

  function openEquationPanel(existing) {
    const cp = $('#configPanel'), pc = $('#panelContent');
    if (!cp || !pc) return;
    const isDisplay = existing ? existing.classList.contains('eq-block') : true;
    pc.innerHTML = `
      <h3>Equation (LaTeX)</h3>
      <textarea id="eqInput" rows="3" spellcheck="false" placeholder="e.g. E = mc^2   or   \\frac{a}{b}"></textarea>
      <div class="chips" id="eqChips"></div>
      <div id="eqPreview" class="eq-preview">Preview</div>
      <label class="row"><input type="radio" name="eqMode" value="display" ${isDisplay ? 'checked' : ''}> Display (own line)</label>
      <label class="row"><input type="radio" name="eqMode" value="inline" ${isDisplay ? '' : 'checked'}> Inline (in a sentence)</label>
      <label class="row"><input type="checkbox" id="eqNum" ${!existing || existing.dataset.numbered === '1' ? 'checked' : ''}> Number it, (1), (2)…</label>
      <button id="eqGo">${existing ? 'Update equation' : 'Insert equation'}</button>`;
    cp.style.display = 'block';
    const input = $('#eqInput', pc), prev = $('#eqPreview', pc);
    input.value = existing ? existing.dataset.latex : '';
    const chips = [['a/b', '\\frac{a}{b}'], ['√', '\\sqrt{x}'], ['x²', 'x^{2}'], ['xᵢ', 'x_{i}'], ['Σ', '\\sum_{i=1}^{n} x_i'], ['∫', '\\int_{a}^{b} f(x)\\,dx'],
      ['lim', '\\lim_{x \\to \\infty}'], ['α β', '\\alpha \\beta'], ['matrix', '\\begin{bmatrix} a & b \\\\ c & d \\end{bmatrix}']];
    $('#eqChips', pc).innerHTML = chips.map(([l, t]) => `<button type="button" data-t="${esc(t)}">${esc(l)}</button>`).join('');
    $('#eqChips', pc).onclick = (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      const s = input.selectionStart;
      input.setRangeText(b.dataset.t, s, input.selectionEnd, 'end');
      input.focus();
      draw();
    };
    const draw = () => {
      ensureKatex().then(() => {
        try { window.katex.render(input.value || '\\;', prev, { displayMode: true, throwOnError: true }); prev.classList.remove('eq-error'); }
        catch (e) { prev.textContent = 'Invalid LaTeX: ' + String(e.message).replace(/^KaTeX parse error: /, ''); prev.classList.add('eq-error'); }
      }).catch(() => (prev.textContent = 'Preview needs an internet connection (KaTeX)'));
    };
    input.oninput = draw;
    draw();
    input.focus();
    $('#eqGo', pc).onclick = () => {
      const latex = input.value.trim();
      if (!latex) { input.focus(); return; }
      const display = $('input[name="eqMode"]:checked', pc).value === 'display';
      const numbered = $('#eqNum', pc).checked;
      const el = mathEl(latex, display, numbered);
      if (existing) {
        if (existing.classList.contains('eq-block') === display) { existing.dataset.latex = latex; existing.dataset.numbered = numbered ? '1' : '0'; renderMath(existing); }
        else existing.replaceWith(el);
      } else insertEquation(el, display);
      cp.style.display = 'none';
      paginate();
    };
  }
  function insertEquation(el, display) {
    restoreSel();
    const s = getSelection();
    const flowNode = s && s.rangeCount ? (s.anchorNode.nodeType === 3 ? s.anchorNode.parentNode : s.anchorNode).closest?.('.flow') : null;
    if (flowNode && !display) {
      const r = s.getRangeAt(0);
      r.deleteContents();
      r.insertNode(el);
      el.after(document.createTextNode('\u200b'));
    } else if (flowNode) {
      const b = blockAtCaret();
      b ? b.after(el) : flowNode.appendChild(el);
    } else {
      const fl = sheets().map(flowOf);
      fl[fl.length - 1].appendChild(el);
    }
  }
  wrapper.addEventListener('dblclick', (e) => {      // double-click an equation to edit its LaTeX
    const eq = e.target.closest && e.target.closest('.eq, .eq-block');
    if (eq) openEquationPanel(eq);
  });

  // ------------------------------------------------------------------ side + config panels
  const side = $('#sidePanel');
  let sideType = null;
  function closeSide() { sideType = null; if (side) { side.classList.remove('open'); side.innerHTML = ''; } $$('.sidebar-toggle').forEach((b) => b.classList.remove('active')); }
  function toggleSide(type) {
    if (!side) return;
    if (sideType === type) { closeSide(); return; }
    sideType = type;
    side.classList.add('open');
    $$('.sidebar-toggle').forEach((b) => b.classList.toggle('active', b.dataset.panel === type));
    renderSide();
  }
  window.closeConfigPanel = () => { const c = $('#configPanel'); if (c) c.style.display = 'none'; };
  window.closeSidePanel = closeSide;

  function docStats() {
    const text = $$('.flow', wrapper).map((f) => f.innerText).join(' ');
    return {
      words: (text.match(/\S+/g) || []).length, chars: text.length, pages: sheets().length,
      figures: $$('figure.doc-fig', wrapper).length, equations: $$('.eq, .eq-block', wrapper).length,
      unverified: $$('mark.unverified', wrapper).length,
    };
  }
  function renderSide() {
    if (!side || !sideType) return;
    const head = (t) => `<div class="side-head"><b>${t}</b><button class="x" data-close>×</button></div>`;
    if (sideType === 'navigation') {
      const items = $$('.flow h1, .flow h2, .flow h3', wrapper).map((h) => ({ h, page: sheets().indexOf(h.closest('.sheet') || page) + 1 }));
      const els = $$('#page .element[id^="heading-"]').map((h) => ({ h, page: 1 }));
      side.innerHTML = head('Navigation') + '<div class="side-body">' +
        (items.length + els.length ? '<ul class="nav-list">' + [...items, ...els].map(({ h, page: p }, i) =>
          `<li class="lvl-${h.tagName === 'H1' ? 1 : h.tagName === 'H3' ? 3 : 2}"><button data-i="${i}">${esc((h.innerText || '').trim().slice(0, 60) || 'Untitled')}<small>p.${p}</small></button></li>`).join('') + '</ul>'
          : '<p class="muted">No headings yet. Headings (H1/H2) will appear here, click one to jump to it.</p>') +
        '<h4>Pages</h4><div class="page-grid">' + sheets().map((s, i) => `<button data-page="${i}">${i + 1}</button>`).join('') + '</div></div>';
      const all = [...items, ...els];
      side.onclick = (e) => {
        if (e.target.closest('[data-close]')) return closeSide();
        const b = e.target.closest('button[data-i]');
        if (b) { all[+b.dataset.i].h.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
        const pg = e.target.closest('button[data-page]');
        if (pg) sheets()[+pg.dataset.page].scrollIntoView({ behavior: 'smooth', block: 'start' });
      };
    } else if (sideType === 'page_layout') {
      const fonts = ['Times New Roman', 'Arial', 'Georgia', 'Verdana', 'Tahoma', 'Courier New', 'Roboto', 'Open Sans', 'Lato', 'Merriweather', 'Lora', 'Source Serif 4', 'Playfair Display'];
      const fopt = (cur) => fonts.map((f) => `<option ${f === cur ? 'selected' : ''}>${f}</option>`).join('');
      side.innerHTML = head('Page layout') + `<div class="side-body">
        <label>Paper size</label>
        <select id="plSize">${Object.entries(SIZES).map(([k, [w, h]]) => `<option value="${k}" ${k === layout.size ? 'selected' : ''}>${k} (${Math.round(w / 3.78)}×${Math.round(h / 3.78)} mm)</option>`).join('')}</select>
        <label>Orientation</label>
        <div class="seg"><button data-o="p" class="${layout.landscape ? '' : 'on'}">Portrait</button><button data-o="l" class="${layout.landscape ? 'on' : ''}">Landscape</button></div>
        <label>Margins</label>
        <select id="plMargin">${[[36, 'Narrow (10 mm)'], [72, 'Normal (19 mm)'], [96, 'Wide (25 mm)']].map(([v, t]) => `<option value="${v}" ${v === layout.margin ? 'selected' : ''}>${t}</option>`).join('')}</select>
        <label>Body font</label><select id="plBody">${fopt(layout.bodyFont)}</select>
        <label>Heading font</label><select id="plHead">${fopt(layout.headingFont)}</select>
        <label>Line spacing</label>
        <select id="plLh">${[1, 1.15, 1.5, 2].map((v) => `<option ${v === layout.lineHeight ? 'selected' : ''}>${v}</option>`).join('')}</select>
        <label class="row"><input type="checkbox" id="plGrid" ${page.classList.contains('grid') ? 'checked' : ''}> Show grid lines</label>
        <p class="muted">${sheets().length} page(s) · ${layout.size} ${layout.landscape ? 'landscape' : 'portrait'}</p></div>`;
      side.onclick = (e) => {
        if (e.target.closest('[data-close]')) return closeSide();
        const o = e.target.closest('button[data-o]');
        if (o) { layout.landscape = o.dataset.o === 'l'; applySize(); }
      };
      side.onchange = (e) => {
        const id = e.target.id;
        if (id === 'plSize') { layout.size = e.target.value; applySize(); }
        else if (id === 'plMargin') { layout.margin = +e.target.value; applySize(); }
        else if (id === 'plBody') { layout.bodyFont = e.target.value; loadFont(layout.bodyFont); applySize(); }
        else if (id === 'plHead') { layout.headingFont = e.target.value; loadFont(layout.headingFont); applySize(); }
        else if (id === 'plLh') { layout.lineHeight = +e.target.value; applySize(); }
        else if (id === 'plGrid') page.classList.toggle('grid', e.target.checked);
      };
    } else if (sideType === 'properties') {
      const el = $('#page .element.selected');
      const st = docStats();
      let html = head('Properties') + '<div class="side-body">';
      if (el) {
        html += `<p><b>${esc(el.id || 'element')}</b></p>
          ${['left', 'top', 'width', 'height'].map((k) => `<label>${{ left: 'X', top: 'Y', width: 'Width', height: 'Height' }[k]} (px)</label><input type="number" data-k="${k}" value="${{ left: el.offsetLeft, top: el.offsetTop, width: el.offsetWidth, height: el.offsetHeight }[k]}">`).join('')}
          <div class="seg"><button data-act="front">Bring to front</button><button data-act="back">Send to back</button></div>
          <div class="seg"><button data-act="dup">Duplicate</button><button data-act="del" class="danger">Delete</button></div><hr>`;
      } else html += '<p class="muted">Select an object on the page to edit its position and size.</p><hr>';
      html += `<h4>Document</h4><table class="stats"><tr><td>Pages</td><td>${st.pages}</td></tr><tr><td>Words</td><td>${st.words}</td></tr>
        <tr><td>Characters</td><td>${st.chars}</td></tr><tr><td>Figures</td><td>${st.figures}</td></tr><tr><td>Equations</td><td>${st.equations}</td></tr>
        <tr><td>Numbers to verify</td><td>${st.unverified}</td></tr></table>`;
      if (st.unverified) html += '<button data-act="clearmarks">Dismiss all verify highlights</button>';
      side.innerHTML = html + '</div>';
      side.onclick = (e) => {
        if (e.target.closest('[data-close]')) return closeSide();
        const a = e.target.closest('button[data-act]');
        if (!a) return;
        const act = a.dataset.act;
        if (act === 'front') { window._activeElement = el; window.bringToFront(); }
        else if (act === 'back') { window._activeElement = el; window.sendToBack(); }
        else if (act === 'del') deleteElement(el);
        else if (act === 'dup') duplicateElement(el);
        else if (act === 'clearmarks') $$('mark.unverified', wrapper).forEach((m) => m.replaceWith(document.createTextNode(m.textContent)));
        renderSide();
      };
      side.onchange = (e) => {
        const k = e.target.dataset.k;
        if (k && el) { el.style[k] = Math.max(0, +e.target.value) + 'px'; }
      };
    }
  }
  function refreshPanels() { if (sideType === 'navigation' || sideType === 'properties') renderSide(); }
  document.addEventListener('click', () => { if (sideType === 'properties') setTimeout(renderSide, 0); });

  const _toggle = window.togglePanel;
  window.togglePanel = (type) => {
    if (type === 'navigation' || type === 'page_layout' || type === 'properties') { window.closeConfigPanel(); return toggleSide(type); }
    if (type === 'equation') return openEquationPanel();
    if (typeof _toggle === 'function') _toggle(type);
    const cp = $('#configPanel');
    if (cp) cp.style.display = 'block';
    const ct = $('#chartType');                       // free-text chart type -> a real choice
    if (ct) {
      const s = document.createElement('select');
      s.id = 'chartType';
      s.innerHTML = '<option value="bar">Bar</option><option value="line">Line</option><option value="pie">Pie</option><option value="doughnut">Doughnut</option>';
      ct.replaceWith(s);
    }
  };
  const upload = $('#imageUpload');
  if (upload) upload.addEventListener('change', () => { if (upload.files[0] && typeof window.insertImage === 'function') { window.insertImage(); upload.value = ''; } });

  window.addPageBreak = () => {
    const pb = document.createElement('div');
    pb.className = 'page-break';
    pb.contentEditable = 'false';
    insertBlock(pb);
    paginate();
  };
  function insertBlock(node) {
    restoreSel();
    const b = blockAtCaret();
    if (b) b.after(node);
    else { const fl = sheets().map(flowOf); fl[fl.length - 1].appendChild(node); }
  }

  // ------------------------------------------------------------------ element helpers (images, tables, charts, text boxes)
  function deleteElement(el) {
    if (!el) return;
    if (typeof removeFromOutline === 'function') removeFromOutline(el.id);
    el.remove();
  }
  function duplicateElement(el) {
    if (!el) return;
    if (el.id.startsWith('textbox') && typeof window.addTextbox === 'function') {
      window.addTextbox();
      const n = $$('#page .element[id^="textbox"]').pop(), p = $('p', el), np = $('p', n);
      if (np && p) np.innerText = p.innerText;
      n.style.left = el.offsetLeft + 24 + 'px';
      n.style.top = el.offsetTop + 24 + 'px';
      return;
    }
    const c = el.cloneNode(true);
    $$('.resize-handle, .toolbar-button', c).forEach((x) => x.remove());
    c.id = el.id + '-copy-' + Date.now().toString(36);
    c.classList.remove('selected');
    c.style.left = el.offsetLeft + 24 + 'px';
    c.style.top = el.offsetTop + 24 + 'px';
    page.appendChild(c);
    window.makeDraggable(c);
  }
  // floating toolbar (bring to front / send back / more) for page objects
  function bindToolbar(el) {
    const tb = $('#floatingToolbar');
    if (!tb || el._tb) return;
    el._tb = true;
    const show = () => {
      const er = el.getBoundingClientRect(), ar = area.getBoundingClientRect();
      tb.style.left = er.left - ar.left + area.scrollLeft + 'px';
      tb.style.top = Math.max(0, er.top - ar.top + area.scrollTop - 38) + 'px';
      tb.style.display = 'flex';
      window._activeElement = el;
    };
    el.addEventListener('mouseenter', show);
    el.addEventListener('mouseleave', () => setTimeout(() => { if (!tb.matches(':hover') && !$('.more-menu')) tb.style.display = 'none'; }, 250));
  }
  const _md = window.makeDraggable;
  window.makeDraggable = (el) => {
    if (typeof _md === 'function') _md(el);
    if (typeof window.addResizeHandles === 'function' && !$('.resize-handle', el)) window.addResizeHandles(el);   // images, tables and charts could not be resized
    bindToolbar(el);
    el.addEventListener('click', (e) => { e.stopPropagation(); $$('.element.selected').forEach((x) => x.classList.remove('selected')); el.classList.add('selected'); });
  };
  const tbEl = $('#floatingToolbar');
  if (tbEl) { tbEl.addEventListener('mouseleave', () => { if (!$('.more-menu')) tbEl.style.display = 'none'; }); }
  window.showMore = () => {
    const el = window._activeElement, tb = $('#floatingToolbar');
    if (!el || !tb) return;
    $$('.more-menu').forEach((m) => m.remove());
    const m = document.createElement('div');
    m.className = 'more-menu';
    m.innerHTML = '<button data-a="dup">Duplicate</button><button data-a="del" class="danger">Delete</button>';
    tb.appendChild(m);
    m.onclick = (e) => {
      const a = e.target.closest('button')?.dataset.a;
      if (a === 'dup') duplicateElement(el);
      if (a === 'del') { deleteElement(el); tb.style.display = 'none'; }
      m.remove();
    };
    setTimeout(() => document.addEventListener('mousedown', function f(ev) { if (!m.contains(ev.target)) { m.remove(); document.removeEventListener('mousedown', f); } }), 0);
  };
  window.updateOutlineSidebar = () => refreshPanels();  // the old version replaced the whole sidebar and removed its buttons

  // ------------------------------------------------------------------ public API for the generator
  AD.insertBlocks = (nodes, opts = {}) => {
    const fl = sheets().map(flowOf);
    const last = fl[fl.length - 1];
    const hasContent = fl.some((f) => (f.innerText || '').trim().length > 0 || $('figure,img,.eq-block', f));
    if (hasContent && opts.separate !== false) { const pb = document.createElement('div'); pb.className = 'page-break'; pb.contentEditable = 'false'; last.appendChild(pb); }
    else if (!hasContent) fl.forEach((f) => (f.innerHTML = ''));
    nodes.forEach((n) => last.appendChild(n));
    paginate();
    nodes[0] && nodes[0].scrollIntoView({ behavior: 'smooth', block: 'start' });
  };
  AD.loadContent = (frag) => {                       // put a saved document back on the pages
    const fl = sheets().map(flowOf);
    fl.forEach((f) => (f.innerHTML = ''));
    fl[0].appendChild(frag);
    paginate();
    renumberEquations();
  };
  AD.paginate = paginate;
  AD.layout = layout;
  AD.setZoom = setZoom;
  AD.ensureKatex = ensureKatex;
  AD.stats = docStats;
  AD.sheets = sheets;

  // ------------------------------------------------------------------ custom text cursor
  // The browser's caret takes the text colour, so it vanishes on same-coloured backgrounds. We draw our own:
  // a dark core with a white halo is readable on any colour. If it cannot be positioned the native caret is restored.
  const caret = document.createElement('div');
  caret.id = 'ad-caret';
  document.body.appendChild(caret);
  let caretRaf = 0;
  function placeCaret() {
    cancelAnimationFrame(caretRaf);
    caretRaf = requestAnimationFrame(() => {
      const s = getSelection();
      const ae = document.activeElement;
      const editing = s && s.rangeCount && s.isCollapsed && ae && ae.isContentEditable && inDoc(s.anchorNode);
      if (!editing) { caret.style.display = 'none'; document.documentElement.classList.remove('ad-caret-fallback'); return; }
      const r = s.getRangeAt(0);
      let rect = r.getClientRects()[0];
      if (!rect || (!rect.height && !rect.width)) {                     // empty line: use the line's box
        let n = s.anchorNode;
        n = n.nodeType === 3 ? n.parentElement : n;
        const b = n.getBoundingClientRect(), cs = getComputedStyle(n);
        const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.4;
        rect = { left: b.left + (parseFloat(cs.paddingLeft) || 0), top: b.top + (parseFloat(cs.paddingTop) || 0), height: lh };
      }
      if (!rect || !isFinite(rect.left) || !rect.height) { caret.style.display = 'none'; document.documentElement.classList.add('ad-caret-fallback'); return; }
      document.documentElement.classList.remove('ad-caret-fallback');
      caret.style.cssText = `display:block;left:${rect.left}px;top:${rect.top}px;height:${rect.height}px`;
      caret.classList.remove('blink'); void caret.offsetWidth; caret.classList.add('blink');   // solid while typing, blinks when idle
    });
  }
  ['selectionchange', 'input', 'keyup', 'mouseup', 'focusin', 'focusout'].forEach((ev) => document.addEventListener(ev, placeCaret, true));
  window.addEventListener('resize', placeCaret);                  // `resize` fires on the window, not the document
  area.addEventListener('scroll', placeCaret);
  area.addEventListener('ad:zoom', placeCaret);
  window.addEventListener('ad:paginated', placeCaret);

  // ------------------------------------------------------------------ toolbar mirrors what is under the cursor
  const CMD_BY_TITLE = { Bold: 'bold', Italic: 'italic', Underline: 'underline', Strikethrough: 'strikeThrough', Subscript: 'subscript',
    Superscript: 'superscript', 'Align Left': 'justifyLeft', Center: 'justifyCenter', 'Align Right': 'justifyRight', Justify: 'justifyFull',
    Bullets: 'insertUnorderedList', 'Numbered List': 'insertOrderedList' };
  const firstFont = (ff) => String(ff || '').split(',')[0].replace(/["']/g, '').trim();
  function syncToolbar() {
    const s = getSelection();
    if (!s || !s.rangeCount || !inDoc(s.anchorNode)) return;
    let n = s.anchorNode;
    n = n.nodeType === 3 ? n.parentElement : n;
    if (!n) return;
    const cs = getComputedStyle(n);
    const fs = $('#fontSelector');
    if (fs) {                                      // show the font in use, written in that font
      const name = firstFont(cs.fontFamily);
      let opt = [...fs.options].find((o) => o.value.toLowerCase() === name.toLowerCase());
      if (!opt && name) { opt = new Option(name, name); fs.add(opt, 0); }
      if (opt) { fs.value = opt.value; fs.style.fontFamily = `'${opt.value}', serif`; fs.title = 'Font: ' + opt.value; }
    }
    const sz = $('#homeRibbon select[title^="Font size"]');
    if (sz) {
      const px = Math.round(parseFloat(cs.fontSize)) + 'px';
      if (![...sz.options].some((o) => o.value === px)) {
        const o = new Option(String(parseInt(px, 10)), px);
        const after = [...sz.options].find((x) => parseInt(x.value, 10) > parseInt(px, 10));
        sz.add(o, after || null);
      }
      sz.value = px;
    }
    $$('#ribbonContainer button[title]').forEach((b) => {
      const cmd = CMD_BY_TITLE[b.title.replace(/\s*\(.*\)$/, '')];
      if (!cmd) return;
      let on = false;
      try { on = document.queryCommandState(cmd); } catch (e) { /* unsupported */ }
      b.classList.toggle('on', !!on);
    });
  }
  let syncRaf = 0;
  document.addEventListener('selectionchange', () => { cancelAnimationFrame(syncRaf); syncRaf = requestAnimationFrame(syncToolbar); });

  // ------------------------------------------------------------------ init
  const f1 = flowOf(page);
  if (!f1.children.length) f1.innerHTML = '<p><br></p>';
  alignRulers();
  observe();
  applySize();
  window.openMenu('home');
  fitHeight();
  setZoom(zoom);
  ensureKatex().catch(() => { /* equations still work as raw LaTeX when offline */ });
  setTimeout(() => { fitHeight(); if (!userZoomed) fitWidth(true); }, 400);   // after webfonts / layout settle
})();

// AnalyDocs editor core: page sheets + pagination, zoom, side panels, fonts, LaTeX equations,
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


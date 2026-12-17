'use client'

import './editor.css'
import './editor-ui.css'

import Image from 'next/image'

import { useEffect, useState } from 'react'
import {
  Type, Edit2, List, Minus, MessageSquare, Image as FeatherImageico, BarChart2, Grid, AlignLeft, AlignCenter, AlignRight, AlignJustify
} from 'react-feather'
import {
  ListOrdered, Quote, Superscript, Subscript, Grid as LucideGrid, ListTree, Sigma, Undo2, Redo2, ZoomIn, ZoomOut,
  Maximize2, SeparatorHorizontal, Eraser, Highlighter,
} from 'lucide-react'

import FontSelector from "@/components/FontSelector";
import { useRequireAuth, logout } from '../lib/auth'

declare global {
  interface Window {
    updatePageSize?: () => void
    openMenu?: (menu: string) => void
    execCmd?: (cmd: string) => void
    execCmdArg?: (cmd: string, arg: string) => void
    toggleGridLines?: () => void
    drawRulers?: () => void
    addTextbox?: () => void
    togglePanel?: (type: string) => void
    toggleCategory?: (id: string) => void
    addHeading?: () => void
    addBulletList?: () => void
    addNumberedList?: () => void
    addHorizontalLine?: () => void
    addRichText?: () => void
    addQuote?: () => void
    bringToFront?: () => void
    sendToBack?: () => void
    showMore?: () => void
    openAIGenerate?: (opts?: { auto?: unknown }) => void
    zoomIn?: () => void
    zoomOut?: () => void
    zoomReset?: () => void
    zoomFit?: () => void
    applyFontFamily?: (font: string) => void
    applyFontSizePx?: (px: string) => void
    setLineSpacing?: (v: string) => void
    clearFormatting?: () => void
    addPageBreak?: () => void
    closeConfigPanel?: () => void
  }
}

// Scripts load strictly in this order (dynamically added scripts are otherwise async and can run out of order).
// Note the exact case of NavigationPanel.js: a lowercase path only works on case-insensitive file systems.
const SCRIPTS: { src: string; module?: boolean }[] = [
  { src: 'https://cdn.jsdelivr.net/npm/chart.js' },
  { src: '/editor.js' },
  { src: '/resize.js' },
  { src: '/NavigationPanel.js' },
  { src: '/allComponents.js', module: true },
  { src: '/dragSelection.js' },
  { src: '/editor-ui.js' },
  { src: '/ai.js' },
]

export default function EditorPage() {
  const [isClient, setIsClient] = useState(false)
  const { ready, username } = useRequireAuth()      // nothing below is shown or loaded until the server confirms the login

  useEffect(() => {
    setIsClient(true)
  }, [])

  useEffect(() => {
    if (!isClient || !ready) return
    const added: HTMLScriptElement[] = []
    for (const s of SCRIPTS) {
      const el = document.createElement('script')
      el.src = s.src
      el.async = false            // keep execution order
      if (s.module) el.type = 'module'
      document.body.appendChild(el)
      added.push(el)
    }
    return () => { added.forEach((el) => el.parentNode?.removeChild(el)) }
  }, [isClient, ready])

  if (!isClient || !ready) return <div className="boot-splash">Checking your session…</div>

  return (
    <>
      <div id="navbar">
        <a href="/console" className="logo" title="Back to the console">
          <Image src="/assets/logo-light.svg" id="logo" alt="ReportLoom AI logo" width={140} height={36} />
        </a>
        <div className='page-size'>
          Page Size:
          <select id="pageSizeSelect" onChange={() => window.updatePageSize?.()} defaultValue="A4">
            <option value="A4">A4 (210×297mm)</option>
            <option value="Letter">Letter (216×279mm)</option>
            <option value="Legal">Legal (216×356mm)</option>
          </select>
        </div>
        <div className="zoom-bar" role="group" aria-label="Zoom">
          <button onClick={() => window.zoomOut?.()} title="Zoom out (Ctrl + scroll down)" aria-label="Zoom out"><ZoomOut size={16} /></button>
          <button id="zoomLabel" onClick={() => window.zoomReset?.()} title="Reset to 100%">100%</button>
          <button onClick={() => window.zoomIn?.()} title="Zoom in (Ctrl + scroll up, or pinch)" aria-label="Zoom in"><ZoomIn size={16} /></button>
          <button onClick={() => window.zoomFit?.()} title="Fit page to width" aria-label="Fit width"><Maximize2 size={16} /></button>
        </div>
        <button className="gen-btn" onClick={() => window.openAIGenerate?.()} title="Generate a complete document with AI">
          ✨ Generate
        </button>
        <span id="saveState" className="save-state" aria-live="polite"></span>
        <div className="user-chip" title={`Signed in as ${username}`}>
          <span className="avatar">{username.charAt(0).toUpperCase()}</span>
          <button className="link-btn" onClick={() => logout()}>Log out</button>
        </div>
      </div>

      <div className="ribbon-layout">
        <div id="menuBar">
          <div className="menu-tab" onClick={() => window.openMenu?.('home')}>Home</div>
          <div className="menu-tab" onClick={() => window.openMenu?.('insert')}>Insert</div>
          <div className="menu-tab" onClick={() => window.openMenu?.('format')}>Format</div>
        </div>

        <div id="ribbonContainer">
          <div
            id="homeRibbon"
            className="ribbon"
            style={{
              display: 'flex',
              gap: '20px',
              alignItems: 'flex-start',
              padding: '10px 20px',
              borderBottom: '1px solid #ddd',
            }}
          >
            {/* FONT GROUP */}
            <div className="rg rg-font" style={{ display: 'grid', gap: '8px', borderRight: '1px solid #e5e7eb', paddingRight: '20px', gridTemplateColumns: 'repeat(6, 40px)',
                gridTemplateRows: 'repeat(2, 34px)', placeItems: 'center' }}>
                <button className='ribbon-element' onClick={() => window.execCmd?.('bold')} title="Bold (Ctrl+B)">𝐁</button>
                <button className='ribbon-element' onClick={() => window.execCmd?.('italic')} title="Italic (Ctrl+I)">𝑖</button>
                <button className='ribbon-element' onClick={() => window.execCmd?.('underline')} title="Underline (Ctrl+U)">U̲</button>
                <button className='ribbon-element' onClick={() => window.execCmd?.('strikeThrough')} title="Strikethrough">abc</button>
                <button className='ribbon-element' onClick={() => window.execCmd?.('subscript')} title="Subscript">
                  <Subscript size={15} />
                </button>
                <button className='ribbon-element' onClick={() => window.execCmd?.('superscript')} title="Superscript">
                  <Superscript size={15} />
                </button>
              <FontSelector className="ribbon-element font-selector" onFontChange={(f) => window.applyFontFamily?.(f)} style={{ gridColumn: "span 4", width: "100%", minWidth: "176px", height: "34px", fontSize: "13px", padding: "0 6px", borderRadius: "8px" }} />
              <div className='ribbon-element' style={{ fontSize: 'small', gridColumn: 'span 2', height: '34px', width: '100%' }}>
                <select
                  defaultValue="14px"
                  onChange={(e) => window.applyFontSizePx?.(e.target.value)}
                  title="Font size (applies to the selected text)"
                >
                  {[8, 10, 12, 14, 16, 18, 20, 24, 28, 32, 36].map((n) => (
                    <option key={n} value={`${n}px`}>{n}</option>
                  ))}
                </select>
              </div>
            </div>

            {/* PARAGRAPH GROUP */}
            <div style={{ display: 'grid', gap: '8px', borderRight: '1px solid #ccc', paddingRight: '20px', gridTemplateColumns: 'repeat(4, 30px)',
                gridTemplateRows: 'repeat(2, 30px)', placeItems: 'center' }}>
              <button className='ribbon-element' onClick={() => window.execCmd?.('justifyLeft')} title="Align Left">
                <AlignLeft size={15} />
              </button>
              <button className='ribbon-element' onClick={() => window.execCmd?.('justifyCenter')} title="Center">
                <AlignCenter size={15} />
              </button>
              <button className='ribbon-element' onClick={() => window.execCmd?.('justifyRight')} title="Align Right">
                <AlignRight size={15} />
              </button>
              <button className='ribbon-element' onClick={() => window.execCmd?.('justifyFull')} title="Justify">
                <AlignJustify size={15} />
              </button>
              <button className='ribbon-element' onClick={() => window.execCmdArg?.('insertUnorderedList', '')} title="Bullets">
                <List size={15} />
              </button>
              <button className='ribbon-element' onClick={() => window.execCmdArg?.('insertOrderedList', '')} title="Numbered List">
                <ListOrdered size={15} />
              </button>
              <button className='ribbon-element' onClick={() => window.execCmd?.('outdent')} title="Decrease Indent">⇤</button>
              <button className='ribbon-element' onClick={() => window.execCmd?.('indent')} title="Increase Indent">⇥</button>
            </div>

            {/* STYLE PRESETS */}
            <div style={{ display: 'grid', gap: '8px', borderRight: '1px solid #ccc', paddingRight: '20px', gridTemplateColumns: 'repeat(3, 34px)',
                gridTemplateRows: 'repeat(2, 30px)', placeItems: 'center' }}>
              <button className='ribbon-element' title="Normal Text" onClick={() => window.execCmdArg?.('formatBlock', 'p')}>T</button>
              <button className='ribbon-element' title="Heading 1" onClick={() => window.execCmdArg?.('formatBlock', 'h1')}>H1</button>
              <button className='ribbon-element' title="Heading 2" onClick={() => window.execCmdArg?.('formatBlock', 'h2')}>H2</button>
              <button className='ribbon-element' title="Heading 3" onClick={() => window.execCmdArg?.('formatBlock', 'h3')}>H3</button>
              <button className='ribbon-element' title="Quote block" onClick={() => window.execCmdArg?.('formatBlock', 'blockquote')}><Quote size={14} /></button>
            </div>

            {/* PAGE TOOLS */}
            <div style={{ display: 'grid', gap: '8px' , gridTemplateColumns: 'repeat(3, auto)',
                gridTemplateRows: 'repeat(2, 30px)', placeItems: 'center' }}>
              <button className='ribbon-element' onClick={() => window.toggleGridLines?.()} title="Toggle Grid Lines">
                <LucideGrid size={15} /> Grid
              </button>
              <label htmlFor="unitSelect" style={{ fontSize: '12px' }}>Units</label>
              <select
                id="unitSelect"
                onChange={() => window.drawRulers?.()}
                defaultValue="mm"
                title="Ruler Units"
              >
                <option value="mm">mm</option>
                <option value="cm">cm</option>
                <option value="in">inches</option>
                <option value="px">pixels</option>
              </select>
            </div>
          </div>


          <div
            id="insertRibbon"
            className="ribbon"
            style={{
              display: 'none',
              gap: '20px',
              alignItems: 'flex-start',
            }}
          >
            {/* Text Components */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(3, 30px)',
                gridTemplateRows: 'repeat(2, 30px)',
                gap: '10px',
                borderRight: '1px solid #ccc',
                paddingRight: '20px',
                placeItems: 'center',
              }}
            >
              <button title="Textbox" onClick={() => window.addTextbox?.()}>
                <Type size={15} />
              </button>
              <button title="Heading" onClick={() => window.addHeading?.()}>
                <Edit2 size={15} />
              </button>
              <button title="Bullet List" onClick={() => window.addBulletList?.()}>
                <List size={15} />
              </button>
              <button title="Numbered List" onClick={() => window.addNumberedList?.()}>
                <ListOrdered size={15} />
              </button>
              <button title="Horizontal Line" onClick={() => window.addHorizontalLine?.()}>
                <Minus size={15} />
              </button>
              <button title="Quote" onClick={() => window.addQuote?.()}>
                <Quote size={15} />
              </button>
            </div>

            {/* Media & Charts */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(2, 30px)',
                gridTemplateRows: 'repeat(2, 30px)',
                gap: '10px',
                borderRight: '1px solid #ccc',
                paddingRight: '20px',
                placeItems: 'center',
              }}
            >
              <button title="Image" onClick={() => window.togglePanel?.('image')}>
                <FeatherImageico size={15} />
              </button>
              <button title="Chart" onClick={() => window.togglePanel?.('chart')}>
                <BarChart2 size={15} />
              </button>
            </div>

            {/* Tables, equations, page breaks */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(3, 30px)',
                gridTemplateRows: 'repeat(2, 30px)',
                gap: '10px',
                placeItems: 'center',
              }}
            >
              <button title="Insert Table" onClick={() => window.togglePanel?.('table')}>
                <Grid size={15} />
              </button>
              <button title="Insert equation (LaTeX)" onClick={() => window.togglePanel?.('equation')}>
                <Sigma size={15} />
              </button>
              <button title="Page break" onClick={() => window.addPageBreak?.()}>
                <SeparatorHorizontal size={15} />
              </button>
            </div>
          </div>


          <div id="formatRibbon" className="ribbon" style={{ display: 'none', gap: '16px', alignItems: 'center' }}>
            <button title="Undo (Ctrl+Z)" onClick={() => window.execCmd?.('undo')}><Undo2 size={15} /></button>
            <button title="Redo (Ctrl+Y)" onClick={() => window.execCmd?.('redo')}><Redo2 size={15} /></button>
            <label className="ribbon-label" title="Text colour">
              <input type="color" defaultValue="#111111" onChange={(e) => window.execCmdArg?.('foreColor', e.target.value)} />
              Text
            </label>
            <label className="ribbon-label" title="Highlight colour">
              <input type="color" defaultValue="#fff59d" onChange={(e) => window.execCmdArg?.('hiliteColor', e.target.value)} />
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 2 }}><Highlighter size={11} /> Mark</span>
            </label>
            <label className="ribbon-label" title="Line spacing">
              <select defaultValue="1.5" onChange={(e) => window.setLineSpacing?.(e.target.value)}>
                {['1', '1.15', '1.5', '2', '2.5'].map((v) => <option key={v} value={v}>{v}</option>)}
              </select>
              Spacing
            </label>
            <button title="Clear formatting" onClick={() => window.clearFormatting?.()}><Eraser size={15} /></button>
            <button onClick={() => window.execCmd?.('justifyLeft')}>⬅️ Left</button>
            <button onClick={() => window.execCmd?.('justifyCenter')}>↔️ Center</button>
            <button onClick={() => window.execCmd?.('justifyRight')}>➡️ Right</button>
          </div>
        </div>
      </div>

      <div id="container">
        <div id="sidebar">
          <div className='sidebar-toggle-menu'>
            <div className='category-btn-layout'>
              <button className='sidebar-toggle' data-panel="navigation" title="Navigation: headings and pages" onClick={() => window.togglePanel?.('navigation')}>
                <ListTree size={15} /> <span>Navigation Panel</span>
              </button>
              <button className='sidebar-toggle' data-panel="page_layout" title="Page layout: size, margins, fonts" onClick={() => window.togglePanel?.('page_layout')}>
                <svg xmlns="http://www.w3.org/2000/svg" height="15px" viewBox="0 -960 960 960" width="15px" fill="currentColor"><path d="M240-80q-33 0-56.5-23.5T160-160v-640q0-33 23.5-56.5T240-880h320l240 240v480q0 33-23.5 56.5T720-80H240Zm280-520v-200H240v640h480v-440H520ZM240-800v200-200 640-640Z"/></svg>
                <span>Page Layout</span>
              </button>
              <button className='sidebar-toggle' data-panel="properties" title="Properties: selected object and document stats" onClick={() => window.togglePanel?.('properties')}>
                <MessageSquare size={15} /> <span>Properties</span>
              </button>
            </div>
          </div>
        </div>

        <aside id="sidePanel" className="side-panel" aria-label="Side panel"></aside>

        <div id="editor-wrapper">
          <div id="editor-area">
            <div id="rulerY" className="ruler"></div>
            <div id="page-wrapper">
              <div id="rulerX" className="ruler"></div>
              <div id="page"></div>
            </div>
            <div id="floatingToolbar">
              <button onClick={() => window.execCmd?.('bold')} title="Bold">
                <b>𝐁</b>
              </button>
              <button onClick={() => window.execCmd?.('italic')} title="Italic">
                <i>𝑖</i>
              </button>
              <button onClick={() => window.bringToFront?.()} title="Bring to Front">
                ⬆️
              </button>
              <button onClick={() => window.sendToBack?.()} title="Send to Back">
                ⬇️
              </button>
              <button onClick={() => window.showMore?.()} title="More">
                ⋮
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* shared panel used by Image / Chart / Table / Equation (these elements were missing, so those buttons did nothing) */}
      <div id="configPanel" className="config-panel">
        <button className="panel-close" onClick={() => window.closeConfigPanel?.()} aria-label="Close panel">×</button>
        <div id="panelContent"></div>
      </div>
      <input type="file" id="imageUpload" accept="image/*" hidden />
      <div id="selectionBox"></div>
    </>
  )
}

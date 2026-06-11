"""Turn uploaded data files into plain text the generator can read.

Supported: .csv .txt .md .json .xlsx .docx .pdf. Files are only READ (never executed), size and page limits apply,
and nothing is stored: the text is returned to the caller and that is all.
"""
import csv
import io
import json
import os

MAX_FILES = 5
MAX_BYTES = 5 * 1024 * 1024
MAX_CHARS_PER_FILE = 8000
MAX_PDF_PAGES = 25
MAX_SHEET_ROWS = 300
ALLOWED = {".csv", ".txt", ".md", ".json", ".xlsx", ".docx", ".pdf"}


class Unsupported(Exception):
    pass


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):          # UTF-16 only when it announces itself: it accepts almost any bytes
        try:
            return raw.decode("utf-16")
        except UnicodeError:
            pass
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _xlsx(raw: bytes) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets[:3]:
        out.append(f"[Sheet: {ws.title}]")
        w = io.StringIO()
        cw = csv.writer(w)
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= MAX_SHEET_ROWS:
                break
            if any(c is not None for c in row):
                cw.writerow(["" if c is None else c for c in row])
        out.append(w.getvalue().strip())
    return "\n".join(out)


def _docx(raw: bytes) -> str:
    import docx

    d = docx.Document(io.BytesIO(raw))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables[:5]:
        for row in t.rows:
            parts.append(", ".join(c.text.strip() for c in row.cells))
    return "\n".join(parts)


def _pdf(raw: bytes) -> str:
    import pypdf

    r = pypdf.PdfReader(io.BytesIO(raw))
    return "\n".join((p.extract_text() or "") for p in r.pages[:MAX_PDF_PAGES])


def extract(name: str, raw: bytes) -> str:
    ext = os.path.splitext(name.lower())[1]
    if ext not in ALLOWED:
        raise Unsupported(f"{ext or 'this file type'} is not supported (use CSV, XLSX, DOCX, PDF, TXT, MD or JSON)")
    if len(raw) > MAX_BYTES:
        raise Unsupported(f"larger than {MAX_BYTES // 1024 // 1024} MB")
    if ext in (".csv", ".txt", ".md"):
        text = _decode(raw)
    elif ext == ".json":
        try:
            text = json.dumps(json.loads(_decode(raw)), ensure_ascii=False, indent=1)
        except ValueError:
            text = _decode(raw)
    elif ext == ".xlsx":
        text = _xlsx(raw)
    elif ext == ".docx":
        text = _docx(raw)
    else:
        text = _pdf(raw)
    text = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip()
    if not text:
        raise Unsupported("no readable text found in it")
    return text[:MAX_CHARS_PER_FILE]


def extract_many(files) -> dict:
    """files: iterable of (name, bytes). Returns {"text": combined text, "files": [{name, ok, chars | error}]}."""
    report, blocks = [], []
    for i, (name, raw) in enumerate(files):
        base = os.path.basename(name)[:80]
        if i >= MAX_FILES:
            report.append(dict(name=base, ok=False, error=f"only the first {MAX_FILES} files are used"))
            continue
        try:
            text = extract(base, raw)
            blocks.append(f"[File: {base}]\n{text}")
            report.append(dict(name=base, ok=True, chars=len(text)))
        except Unsupported as e:
            report.append(dict(name=base, ok=False, error=str(e)))
        except Exception:  # noqa: BLE001 - a corrupt file must not break the request
            report.append(dict(name=base, ok=False, error="could not be read (the file may be damaged or password-protected)"))
    return dict(text="\n\n".join(blocks), files=report)

"""Serve the exported Next.js site from Django, so one small service holds both pages and API (hosted demo only).

Enabled by setting SITE_DIR to the export folder. /auth -> auth.html, /editor?doc=.. -> editor.html.
"""
import mimetypes
import os

from django.conf import settings
from django.http import FileResponse, Http404


def serve_site(request, path=""):
    rel = path.strip("/")
    if rel.startswith(("api/", "admin")):
        raise Http404()
    root = os.path.realpath(settings.SITE_DIR)
    candidates = [rel, rel + ".html", os.path.join(rel, "index.html")] if rel else ["index.html"]
    for c in candidates:
        full = os.path.realpath(os.path.join(root, c))
        if full.startswith(root + os.sep) and os.path.isfile(full):       # never leave the site folder
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            resp = FileResponse(open(full, "rb"), content_type=ctype)
            if "/_next/static/" in full.replace("\\", "/"):
                resp["Cache-Control"] = "public, max-age=31536000, immutable"
            return resp
    notfound = os.path.join(root, "404.html")
    if os.path.isfile(notfound):
        return FileResponse(open(notfound, "rb"), content_type="text/html", status=404)
    raise Http404()

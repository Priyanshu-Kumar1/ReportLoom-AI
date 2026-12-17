# ReportLoom AI

An AI-assisted report and document writer. Describe a topic and ReportLoom AI researches it, plans an IEEE-style structure, writes each section with citations, builds charts from real data, and drops the result into a paginated rich-text editor you can keep editing.

## Features

- **Generate document** – topic in, structured report out, with a live step-by-step progress view (research, outline, writing, charts, grounding checks).
- **Research and grounding** – pulls web and market data, and checks the written claims against the collected sources.
- **Charts** – data charts inserted into the document.
- **Editor** – page sheets with pagination, zoom, side panels, fonts, LaTeX equations, autocomplete.
- **Model router** – fast and quality tiers over llama.cpp servers, or a hosted OpenAI-compatible API (`https://` endpoint plus key).
- **Accounts and projects** – cookie-based JWT login, saved documents per user.

Quality modes: *Fast* is available. *Balanced* and *Thorough* are shown as "coming soon".

## Architecture

| Part | Tech | Folder |
|---|---|---|
| API | Django 5, DRF, cookie JWT, SQLite (local) or Postgres | `backend/` |
| AI pipeline | research, router, grounding, charts | `backend/ai/` |
| Website | Next.js 15 static export + vanilla JS editor | `frontend/` |
| Model servers | llama.cpp launch helpers | `gpu/` |
| Demo deploy files | Dockerfile and start script | `deploy/` |

If `SITE_DIR` is set, Django also serves the exported website, so one container runs everything.

## Run locally

Backend:

```powershell
cd backend
pip install -r requirements.txt
$env:LOCAL_DEV = "1"
python manage.py migrate
python manage.py create_demo_user
python manage.py runserver 8000
```

Frontend:

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:3000 and sign in with the demo account created by `create_demo_user` (see `backend/authentication/management/commands/create_demo_user.py`).

### Models

Point the router at your model servers:

- `AI_FAST_URLS=http://127.0.0.1:8010,http://127.0.0.1:8011` (see `gpu/launch_fast_models.py`)
- or a hosted API: `AI_FAST_URLS=https://<host>`, `AI_API_KEY=...`, `AI_API_MODEL=...`

Settings are read from environment variables; nothing secret is stored in the repo.

## Tests

```powershell
cd backend
$env:LOCAL_DEV = "1"
python -m pytest ai/tests_pipeline.py ai/tests_research.py -q
python manage.py test ai.test_api ai.test_hosted
```

## Notes

- Live demo hosting is limited by free-tier CPU and memory; the AI features need a running model server.
- Git history in this repository starts in December 2026 when the project was put under version control.

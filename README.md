# BriefReady


BriefReady turns scattered client notes into a reviewable project brief. It combines deterministic extraction with optional Gemini analysis, keeps unknown details marked **To be confirmed**, and stores projects locally in SQLite.

## Stack

- React + Vite and Tailwind CSS
- Python Flask REST API
- Pydantic request validation
- Regex extraction and structured question/brief templates
- SQLite
- Gemini API (optional; rules-based workflow works without a key)

## Run locally

Requirements: Node.js 18+ and Python 3.10+.

1. Backend: `cd backend`, create a virtual environment, install `pip install -r requirements.txt`, then optionally create `.env` and add `GEMINI_API_KEY`.
2. Start the API with `python run.py` (default `http://localhost:5000`).
3. Frontend: in another terminal, `cd frontend`, run `npm install` then `npm run dev`.

The API creates `backend/briefready.db` automatically. Input text is sent to Google Gemini only when a key is configured and AI analysis is enabled. Do not paste sensitive personal data. This MVP is local and single-user; it does not include authentication.

## Workflow

Create a project from client notes → review/edit extracted items → answer focused open questions → generate, edit, print, or download a Markdown brief. Every field without evidence remains **To be confirmed**. Extraction source and fallback mode are visible.

## API

- `GET /api/health`
- `GET /api/projects`
- `POST /api/projects` `{name, raw_text}`
- `GET /api/projects/:id`
- `POST /api/projects/:id/analyze` `{use_ai}`
- `PATCH /api/projects/:id/requirements/:requirementId`
- `POST /api/projects/:id/answers` `{question_id, answer}`
- `POST /api/projects/:id/briefs` `{content}`
- `DELETE /api/projects/:id`

## Configuration

Set `GEMINI_API_KEY` and optionally `GEMINI_MODEL` in `backend/.env`. Set `VITE_API_URL` if the API is not at `http://localhost:5000`.

## Deploy the backend on Render

The repository includes a `render.yaml` Blueprint for the Flask API. In Render, create a new Blueprint instance from this repository and set `FRONTEND_URL` to the deployed Vercel origin. Add `GEMINI_API_KEY` only if Gemini analysis is needed. The API health check is `/api/health`.

Render's default filesystem is ephemeral. The Free web-service plan cannot attach a persistent disk, so SQLite data can be lost when the service spins down, restarts, or redeploys. A paid service can use a persistent disk mounted at `/var/data` with `DATABASE_PATH=/var/data/briefready.db`. For a multi-instance production app, use a managed database instead of SQLite.


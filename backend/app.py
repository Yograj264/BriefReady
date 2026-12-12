import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS
from pydantic import BaseModel, ValidationError, field_validator

load_dotenv()
app = Flask(__name__)
frontend_origin = os.getenv("FRONTEND_URL", "*").strip() or "*"
CORS(app, resources={r"/api/*": {"origins": frontend_origin}})
DB_PATH = Path(os.getenv("DATABASE_PATH", str(Path(__file__).with_name("briefready.db")))).expanduser()
UNKNOWN = "To be confirmed"


class ProjectInput(BaseModel):
    name: str
    raw_text: str

    @field_validator("name", "raw_text")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("This field cannot be empty")
        return value.strip()


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, raw_text TEXT NOT NULL,
            requirements TEXT NOT NULL DEFAULT '[]', questions TEXT NOT NULL DEFAULT '[]',
            answers TEXT NOT NULL DEFAULT '{}', brief TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'rules', updated_at TEXT NOT NULL
        )""")


def stamp():
    return datetime.now(timezone.utc).isoformat()


FIELDS = [
    ("goal", "Project goal", r"(?:goal|objective|looking to|want to|need to)\s*(?:is|:|to)?\s*([^\n.;]+)"),
    ("audience", "Target audience", r"(?:audience|for)\s*(?:is|:)?\s*([^\n.;]+)"),
    ("deliverables", "Deliverables", r"(?:deliverables?|need|create|build|design)\s*(?:are|is|:|to)?\s*([^\n.;]+)"),
    ("deadline", "Timeline", r"(?:deadline|due|launch|by)\s*(?:is|:|on)?\s*([^\n.;]+)"),
    ("budget", "Budget", r"(?:budget|spend|cost)\s*(?:is|:|of)?\s*([^\n.;]+)"),
    ("tone", "Tone & style", r"(?:tone|style|feel)\s*(?:is|:|should be)?\s*([^\n.;]+)"),
    ("channels", "Channels", r"(?:channels?|platforms?)\s*(?:are|is|:|include)?\s*([^\n.;]+)"),
]


def extract(text):
    found = []
    for key, label, pattern in FIELDS:
        match = re.search(pattern, text, re.I)
        value = match.group(1).strip(" ,") if match else UNKNOWN
        found.append({"id": key, "label": label, "value": value, "status": "confirmed" if match else "unknown", "source": "Client notes" if match else "Not found in notes"})
    return found


def make_questions(requirements):
    prompts = {"goal": "What would make this project successful?", "audience": "Who should this reach?", "deliverables": "What exactly should be delivered?", "deadline": "When do you need this?", "budget": "What budget range should we plan around?", "tone": "What should the brand or experience feel like?", "channels": "Where will this appear?"}
    return [{"id": r["id"], "requirement_id": r["id"], "question": prompts[r["id"]], "answer": ""} for r in requirements if r["status"] == "unknown"]


def as_project(row):
    item = dict(row)
    for key in ("requirements", "questions", "answers"):
        item[key] = json.loads(item[key])
    return item


@app.get("/api/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/api/projects")
def list_projects():
    with db() as con:
        rows = con.execute("SELECT id,name,raw_text,requirements,questions,answers,brief,source,updated_at FROM projects ORDER BY updated_at DESC").fetchall()
    return jsonify([as_project(r) for r in rows])


@app.post("/api/projects")
def create_project():
    try:
        body = ProjectInput.model_validate(request.get_json(force=True))
    except (ValidationError, Exception) as e:
        return jsonify({"error": str(e)}), 400
    pid, now = str(uuid.uuid4()), stamp()
    with db() as con:
        con.execute("INSERT INTO projects(id,name,raw_text,updated_at) VALUES(?,?,?,?)", (pid, body.name, body.raw_text, now))
    return jsonify(get_project_row(pid)), 201


def get_project_row(pid):
    with db() as con:
        row = con.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    return as_project(row) if row else None


@app.get("/api/projects/<pid>")
def get_project(pid):
    project = get_project_row(pid)
    return (jsonify(project), 200) if project else (jsonify({"error": "Project not found"}), 404)


@app.post("/api/projects/<pid>/analyze")
def analyze(pid):
    project = get_project_row(pid)
    if not project:
        return jsonify({"error": "Project not found"}), 404
    reqs, source = extract(project["raw_text"]), "rules"
    if request.get_json(silent=True) and request.json.get("use_ai") and os.getenv("GEMINI_API_KEY"):
        try:
            from google import genai
            client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
            prompt = "Extract project requirements as JSON object with keys goal,audience,deliverables,deadline,budget,tone,channels. Use null when absent. Do not infer. Notes:\n" + project["raw_text"]
            response = client.models.generate_content(model=os.getenv("GEMINI_MODEL", "gemini-2.0-flash"), contents=prompt, config={"response_mime_type": "application/json"})
            data = json.loads(response.text)
            for r in reqs:
                value = data.get(r["id"])
                if value:
                    r.update(value=str(value), status="confirmed", source="Gemini + client notes")
            source = "gemini"
        except Exception:
            source = "rules (AI fallback)"
    questions = make_questions(reqs)
    with db() as con:
        con.execute("UPDATE projects SET requirements=?,questions=?,source=?,updated_at=? WHERE id=?", (json.dumps(reqs), json.dumps(questions), source, stamp(), pid))
    return jsonify(get_project_row(pid))


@app.patch("/api/projects/<pid>/requirements/<rid>")
def update_requirement(pid, rid):
    project = get_project_row(pid)
    if not project: return jsonify({"error": "Project not found"}), 404
    body = request.get_json(silent=True) or {}
    reqs = project["requirements"]
    target = next((r for r in reqs if r["id"] == rid), None)
    if not target: return jsonify({"error": "Requirement not found"}), 404
    target["value"] = str(body.get("value", "")).strip() or UNKNOWN
    target["status"] = "unknown" if target["value"] == UNKNOWN else "confirmed"
    target["source"] = "Edited by you"
    questions = make_questions(reqs)
    with db() as con: con.execute("UPDATE projects SET requirements=?,questions=?,updated_at=? WHERE id=?", (json.dumps(reqs), json.dumps(questions), stamp(), pid))
    return jsonify(get_project_row(pid))


@app.post("/api/projects/<pid>/answers")
def answer(pid):
    project = get_project_row(pid)
    if not project: return jsonify({"error": "Project not found"}), 404
    body = request.get_json(silent=True) or {}
    qid, value = body.get("question_id"), str(body.get("answer", "")).strip()
    if not value: return jsonify({"error": "Answer cannot be empty"}), 400
    reqs = project["requirements"]
    target = next((r for r in reqs if r["id"] == qid), None)
    if target:
        target.update(value=value, status="confirmed", source="Client answer")
    questions = make_questions(reqs)
    with db() as con: con.execute("UPDATE projects SET requirements=?,questions=?,updated_at=? WHERE id=?", (json.dumps(reqs), json.dumps(questions), stamp(), pid))
    return jsonify(get_project_row(pid))


def render_brief(project):
    lines = [f"# {project['name']} — Project brief", "", "> Prepared with BriefReady · Review all details marked To be confirmed.", "", "## Project overview", project["raw_text"], "", "## Requirements"]
    for r in project["requirements"]:
        lines += [f"### {r['label']}", r["value"], ""]
    lines += ["## Open questions"]
    open_q = project["questions"]
    lines += ([f"- {q['question']}" for q in open_q] if open_q else ["- All current requirements are confirmed."])
    lines += ["", "## Notes", "- Confirm scope, approvals, and success measures before work begins.", ""]
    return "\n".join(lines)


@app.post("/api/projects/<pid>/briefs")
def save_brief(pid):
    project = get_project_row(pid)
    if not project: return jsonify({"error": "Project not found"}), 404
    content = (request.get_json(silent=True) or {}).get("content") or render_brief(project)
    with db() as con: con.execute("UPDATE projects SET brief=?,updated_at=? WHERE id=?", (content, stamp(), pid))
    return jsonify(get_project_row(pid))


@app.delete("/api/projects/<pid>")
def delete_project(pid):
    with db() as con: cur = con.execute("DELETE FROM projects WHERE id=?", (pid,))
    return ("", 204) if cur.rowcount else (jsonify({"error": "Project not found"}), 404)


init_db()

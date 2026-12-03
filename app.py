import json
import os
import re
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

from flask import Flask, abort, g, jsonify, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

BASE = Path(__file__).parent
DB_PATH = os.environ.get("DB_PATH", str(BASE / "data" / "jobs.db"))
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "").strip().lower()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")  # admin account is created only when both are set

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
STATUSES = ["Saved", "Applied", "Screening", "Interview", "Offer", "Rejected", "Withdrawn"]
CATEGORIES = ["IT & Software", "Banking & Finance", "Railways", "Defence & Space", "Engineering",
              "Energy & Green Tech", "Manufacturing & Auto", "E-commerce & Retail", "Healthcare",
              "Education & Research", "Other"]


def F(name, label, type="text", required=False, options=None):
    return {"name": name, "label": label, "type": type, "required": required, "options": options or []}


SCHEMA = {
    "jobs": {"label": "Jobs", "fields": [
        F("title", "Job title", required=True), F("company", "Company", "company", True),
        F("category", "Category", "select", True, CATEGORIES),
        F("location", "City or area"), F("state", "State (or Pan-India)"),
        F("job_type", "Job type", "select", True, ["Full-time", "Contract", "Internship", "Apprenticeship"]),
        F("mode", "Work mode", "select", True, ["On-site", "Hybrid", "Remote"]),
        F("qualification", "Qualification"), F("experience", "Experience"), F("salary", "Salary or pay"),
        F("posted", "Posted on", "date"), F("last_date", "Last date to apply", "date"),
        F("apply_url", "Official apply link", "url"), F("description", "Description", "textarea")]},
    "companies": {"label": "Companies", "fields": [
        F("name", "Name", required=True),
        F("type", "Type", "select", True, ["Government", "PSU", "Private", "Startup"]),
        F("sector", "Sector"), F("hq", "Headquarters"), F("website", "Website", "url"),
        F("about", "About", "textarea")]},
    "careers": {"label": "Career opportunities", "fields": [
        F("title", "Career path", required=True), F("category", "Category", "select", True, CATEGORIES),
        F("outlook", "Market outlook", "select", True, ["Established", "Emerging"]),
        F("description", "Description", "textarea", True), F("skills", "Key skills"),
        F("education", "Typical education"), F("routes", "How to enter", "textarea")]},
    "exams": {"label": "Government recruitment exams", "fields": [
        F("name", "Exam or recruitment", required=True), F("body", "Conducting body"), F("sector", "Leads to"),
        F("eligibility", "Typical eligibility", "textarea"), F("stages", "Selection stages"),
        F("website", "Official website", "url")]},
}


# ---------- database ----------
def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db:
        db.close()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    con = connect()
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
      email TEXT UNIQUE NOT NULL, pw_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user', created TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, data TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_kind ON items(kind);
    CREATE TABLE IF NOT EXISTS applications(id INTEGER PRIMARY KEY AUTOINCREMENT,
      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, job_id INTEGER,
      title TEXT NOT NULL, company TEXT NOT NULL, url TEXT, status TEXT NOT NULL, applied_on TEXT,
      notes TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_app_user ON applications(user_id);
    CREATE TABLE IF NOT EXISTS app_events(id INTEGER PRIMARY KEY AUTOINCREMENT,
      application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
      status TEXT NOT NULL, at TEXT NOT NULL);
    """)
    if con.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        seed = json.loads((BASE / "data" / "seed.json").read_text(encoding="utf-8"))
        today = date.today()
        for kind, rows in seed.items():
            for row in rows:
                row = dict(row)
                if kind == "jobs":
                    row["posted"] = (today - timedelta(days=row.pop("posted_days_ago", 3))).isoformat()
                    closes = row.pop("closes_in_days", None)
                    if closes is not None:
                        row["last_date"] = (today + timedelta(days=closes)).isoformat()
                con.execute("INSERT INTO items(kind, data) VALUES (?, ?)", (kind, json.dumps(row, ensure_ascii=False)))
    if ADMIN_EMAIL and ADMIN_PASSWORD:
        h = generate_password_hash(ADMIN_PASSWORD)
        if con.execute("SELECT 1 FROM users WHERE email=?", (ADMIN_EMAIL,)).fetchone():
            con.execute("UPDATE users SET pw_hash=?, role='admin' WHERE email=?", (h, ADMIN_EMAIL))
        else:
            con.execute("INSERT INTO users(name,email,pw_hash,role,created) VALUES ('Administrator',?,?,'admin',?)",
                        (ADMIN_EMAIL, h, now()))
    con.commit()
    con.close()


# ---------- validation ----------
def parse_date(v, label):
    try:
        return date.fromisoformat(str(v)).isoformat()
    except ValueError:
        raise ValueError(f"{label} must be a date like 2026-12-31")


def clean(kind, payload, db):
    out = {}
    for f in SCHEMA[kind]["fields"]:
        v = payload.get(f["name"])
        if v is None or (isinstance(v, str) and not v.strip()):
            if f["required"]:
                raise ValueError(f"{f['label']} is required")
            continue
        v = str(v).strip()[:3000]
        t = f["type"]
        if t == "select" and v not in f["options"]:
            raise ValueError(f"{f['label']} must be one of: {', '.join(f['options'])}")
        if t == "url" and not re.match(r"^https?://", v, re.I):
            raise ValueError(f"{f['label']} must start with http:// or https://")
        if t == "date":
            v = parse_date(v, f["label"])
        if t == "company":
            names = {json.loads(r["data"])["name"] for r in db.execute("SELECT data FROM items WHERE kind='companies'")}
            if v not in names:
                raise ValueError("Company must match an existing company name. Add the company first.")
        out[f["name"]] = v
    return out


def item_out(r):
    return {"id": r["id"], **json.loads(r["data"])}


# ---------- auth helpers ----------
def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    return get_db().execute("SELECT id,name,email,role FROM users WHERE id=?", (uid,)).fetchone()


def login_required(fn):
    @wraps(fn)
    def w(*a, **kw):
        u = current_user()
        if not u:
            return jsonify(error="Please log in"), 401
        g.user = u
        return fn(*a, **kw)
    return w


def admin_required(fn):
    @wraps(fn)
    def w(*a, **kw):
        u = current_user()
        if not u:
            return jsonify(error="Please log in"), 401
        if u["role"] != "admin":
            return jsonify(error="Admin access required"), 403
        g.user = u
        return fn(*a, **kw)
    return w


def user_json(u):
    return {"name": u["name"], "email": u["email"], "role": u["role"]}


# ---------- pages ----------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/admin")
def admin_page():
    return render_template("admin.html")


@app.route("/health")
def health():
    return {"status": "ok"}


# ---------- auth API ----------
@app.route("/api/me")
def me():
    u = current_user()
    return jsonify(user=user_json(u) if u else None, adminEnabled=bool(ADMIN_EMAIL and ADMIN_PASSWORD))


@app.route("/api/register", methods=["POST"])
def register():
    b = request.get_json(silent=True) or {}
    name = str(b.get("name", "")).strip()[:100]
    email = str(b.get("email", "")).strip().lower()[:200]
    pw = str(b.get("password", ""))
    if not name:
        return jsonify(error="Name is required"), 400
    if not EMAIL_RE.match(email):
        return jsonify(error="Enter a valid email address"), 400
    if not 8 <= len(pw) <= 128:
        return jsonify(error="Password must be 8 to 128 characters"), 400
    db = get_db()
    try:
        cur = db.execute("INSERT INTO users(name,email,pw_hash,role,created) VALUES (?,?,?,'user',?)",
                         (name, email, generate_password_hash(pw), now()))
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify(error="An account with this email already exists"), 409
    session.clear()
    session["uid"] = cur.lastrowid
    return jsonify(user={"name": name, "email": email, "role": "user"}), 201


@app.route("/api/login", methods=["POST"])
def login():
    b = request.get_json(silent=True) or {}
    email = str(b.get("email", "")).strip().lower()
    u = get_db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not u or not check_password_hash(u["pw_hash"], str(b.get("password", ""))):
        time.sleep(0.8)  # slows down password guessing
        return jsonify(error="Wrong email or password"), 401
    session.clear()
    session["uid"] = u["id"]
    return jsonify(user=user_json(u))


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify(ok=True)


# ---------- application tracking ----------
def app_json(db, rows):
    ids = [r["id"] for r in rows]
    events = {}
    if ids:
        q = ",".join("?" * len(ids))
        for e in db.execute(f"SELECT * FROM app_events WHERE application_id IN ({q}) ORDER BY id", ids):
            events.setdefault(e["application_id"], []).append({"status": e["status"], "at": e["at"]})
    return [{**{k: r[k] for k in ("id", "job_id", "title", "company", "url", "status", "applied_on", "notes", "created", "updated")},
             "events": events.get(r["id"], [])} for r in rows]


def app_fields(b, partial=False):
    out = {}
    if "status" in b or not partial:
        s = str(b.get("status", "Saved"))
        if s not in STATUSES:
            raise ValueError("Status must be one of: " + ", ".join(STATUSES))
        out["status"] = s
    if "applied_on" in b:
        v = str(b.get("applied_on") or "").strip()
        out["applied_on"] = parse_date(v, "Applied on") if v else None
    if "notes" in b:
        out["notes"] = str(b.get("notes") or "")[:2000]
    return out


@app.route("/api/applications")
@login_required
def list_apps():
    db = get_db()
    rows = db.execute("SELECT * FROM applications WHERE user_id=? ORDER BY updated DESC", (g.user["id"],)).fetchall()
    return jsonify(app_json(db, rows))


@app.route("/api/applications", methods=["POST"])
@login_required
def add_app():
    b = request.get_json(silent=True) or {}
    db = get_db()
    try:
        f = app_fields(b)
        job_id = b.get("job_id")
        if job_id:
            r = db.execute("SELECT * FROM items WHERE id=? AND kind='jobs'", (job_id,)).fetchone()
            if not r:
                return jsonify(error="Job not found"), 404
            if db.execute("SELECT 1 FROM applications WHERE user_id=? AND job_id=?", (g.user["id"], r["id"])).fetchone():
                return jsonify(error="You are already tracking this job"), 409
            j = json.loads(r["data"])
            title, company, url = j["title"], j["company"], j.get("apply_url")
            job_id = r["id"]
        else:
            title = str(b.get("title", "")).strip()[:200]
            company = str(b.get("company", "")).strip()[:200]
            url = str(b.get("url") or "").strip()
            if not title or not company:
                raise ValueError("Job title and company are required")
            if url and not re.match(r"^https?://", url, re.I):
                raise ValueError("Link must start with http:// or https://")
            job_id = None
    except ValueError as e:
        return jsonify(error=str(e)), 400
    t = now()
    cur = db.execute("INSERT INTO applications(user_id,job_id,title,company,url,status,applied_on,notes,created,updated) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (g.user["id"], job_id, title, company, url or None, f["status"], f.get("applied_on"), f.get("notes", ""), t, t))
    db.execute("INSERT INTO app_events(application_id,status,at) VALUES (?,?,?)", (cur.lastrowid, f["status"], t))
    db.commit()
    row = db.execute("SELECT * FROM applications WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify(app_json(db, [row])[0]), 201


@app.route("/api/applications/<int:app_id>", methods=["PUT"])
@login_required
def update_app(app_id):
    db = get_db()
    row = db.execute("SELECT * FROM applications WHERE id=? AND user_id=?", (app_id, g.user["id"])).fetchone()
    if not row:
        abort(404)
    try:
        f = app_fields(request.get_json(silent=True) or {}, partial=True)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    t = now()
    if f:
        sets = ", ".join(f"{k}=?" for k in f) + ", updated=?"
        db.execute(f"UPDATE applications SET {sets} WHERE id=?", [*f.values(), t, app_id])
        if "status" in f and f["status"] != row["status"]:
            db.execute("INSERT INTO app_events(application_id,status,at) VALUES (?,?,?)", (app_id, f["status"], t))
        db.commit()
    row = db.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
    return jsonify(app_json(db, [row])[0])


@app.route("/api/applications/<int:app_id>", methods=["DELETE"])
@login_required
def delete_app(app_id):
    db = get_db()
    cur = db.execute("DELETE FROM applications WHERE id=? AND user_id=?", (app_id, g.user["id"]))
    db.commit()
    if cur.rowcount == 0:
        abort(404)
    return jsonify(ok=True)


# ---------- catalogue API (public read, admin write) ----------
@app.route("/api/schema")
def schema():
    return jsonify(SCHEMA)


@app.route("/api/<kind>")
def list_items(kind):
    if kind not in SCHEMA:
        abort(404)
    rows = get_db().execute("SELECT * FROM items WHERE kind=? ORDER BY id DESC", (kind,)).fetchall()
    return jsonify([item_out(r) for r in rows])


@app.route("/api/admin/stats")
@admin_required
def stats():
    db = get_db()
    count = lambda q, *a: db.execute(q, a).fetchone()[0]
    return jsonify(
        users=count("SELECT COUNT(*) FROM users WHERE role='user'"),
        jobs=count("SELECT COUNT(*) FROM items WHERE kind='jobs'"),
        companies=count("SELECT COUNT(*) FROM items WHERE kind='companies'"),
        applications=count("SELECT COUNT(*) FROM applications"),
        by_status={s: count("SELECT COUNT(*) FROM applications WHERE status=?", s) for s in STATUSES})


@app.route("/api/<kind>", methods=["POST"])
@admin_required
def create_item(kind):
    if kind not in SCHEMA:
        abort(404)
    db = get_db()
    try:
        data = clean(kind, request.get_json(silent=True) or {}, db)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if kind == "jobs":
        data.setdefault("posted", date.today().isoformat())
    cur = db.execute("INSERT INTO items(kind,data) VALUES (?,?)", (kind, json.dumps(data, ensure_ascii=False)))
    db.commit()
    return jsonify(id=cur.lastrowid, **data), 201


@app.route("/api/<kind>/<int:item_id>", methods=["PUT"])
@admin_required
def update_item(kind, item_id):
    if kind not in SCHEMA:
        abort(404)
    db = get_db()
    old = db.execute("SELECT data FROM items WHERE id=? AND kind=?", (item_id, kind)).fetchone()
    if not old:
        abort(404)
    try:
        data = clean(kind, request.get_json(silent=True) or {}, db)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    db.execute("UPDATE items SET data=? WHERE id=?", (json.dumps(data, ensure_ascii=False), item_id))
    if kind == "companies":  # keep job references in step with a renamed company
        old_name = json.loads(old["data"])["name"]
        if old_name != data["name"]:
            for r in db.execute("SELECT id,data FROM items WHERE kind='jobs'").fetchall():
                j = json.loads(r["data"])
                if j.get("company") == old_name:
                    j["company"] = data["name"]
                    db.execute("UPDATE items SET data=? WHERE id=?", (json.dumps(j, ensure_ascii=False), r["id"]))
    db.commit()
    return jsonify(id=item_id, **data)


@app.route("/api/<kind>/<int:item_id>", methods=["DELETE"])
@admin_required
def delete_item(kind, item_id):
    if kind not in SCHEMA:
        abort(404)
    db = get_db()
    row = db.execute("SELECT data FROM items WHERE id=? AND kind=?", (item_id, kind)).fetchone()
    if not row:
        abort(404)
    if kind == "companies":
        name = json.loads(row["data"])["name"]
        for r in db.execute("SELECT data FROM items WHERE kind='jobs'"):
            if json.loads(r["data"]).get("company") == name:
                return jsonify(error="Delete or move this company's jobs first"), 400
    db.execute("DELETE FROM items WHERE id=?", (item_id,))
    db.commit()
    return jsonify(ok=True)


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=True)

"""
Flask API — Automated Evaluation & Plagiarism Detection System
═══════════════════════════════════════════════════════════════
Endpoints:

  POST /api/auth/login
  POST /api/auth/register
  GET  /api/dashboard/stats
  POST /api/evaluation/local
  POST /api/evaluation/classroom      ← Google Classroom + Drive (real implementation)
  GET  /api/evaluation/:id/status
  GET  /api/classroom/auth-status     ← Check Google OAuth token
  POST /api/classroom/revoke          ← Revoke Google OAuth token
  GET  /api/reports
  GET  /api/reports/:id
  PATCH /api/reports/:id
  GET  /api/analytics/summary
  GET  /api/health

MongoDB stores:
  - users        (auth)
  - sessions     (one per evaluation batch)
  - submissions  (one per uploaded file)
  - reports      (raw engine output — what the frontend reads)
  - results      (normalized numeric scores — analytics only)

Run:
  pip install -r requirements.txt
  python app.py
"""

import io
import os
import re
import json
import threading
import hashlib
from pathlib import Path
from datetime import datetime

from flask import Flask, jsonify, request
from flask_cors import CORS
from pymongo import MongoClient, DESCENDING
from bson import ObjectId
from dotenv import load_dotenv
from werkzeug.utils import secure_filename

from core_pipeline import evaluate_assignment, reset_session_cache

load_dotenv()


# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ─────────────────────────────────────────────────────────────────────────────
LOCAL_SUBMISSIONS_DIR = Path(os.getenv("LOCAL_SUBMISSIONS_DIR", "local_submissions"))
CLASSROOM_DIR         = Path(os.getenv("CLASSROOM_DIR",         "classroom_submissions"))
RESULTS_DIR           = Path(os.getenv("RESULTS_DIR",           "results"))
CREDENTIALS_DIR       = Path("credentials")
MONGO_URI             = os.getenv("MONGO_URI",       "mongodb://localhost:27017")
DB_NAME               = os.getenv("DB_NAME",         "evaluation_system")
ALLOWED_ORIGINS       = os.getenv("ALLOWED_ORIGINS", "*")
MAX_FILE_MB           = int(os.getenv("MAX_FILE_MB", "20"))
PORT                  = int(os.getenv("PORT",         "8000"))

LOCAL_JSON     = RESULTS_DIR / "result_local.json"
CLASSROOM_JSON = RESULTS_DIR / "result_classroom.json"

CLIENT_SECRET_FILE = CREDENTIALS_DIR / "google_credentials.json"
TOKEN_FILE         = CREDENTIALS_DIR / "token.json"

ALLOWED_EXTENSIONS = {".txt", ".pdf", ".docx", ".png", ".jpg", ".jpeg"}

GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.student-submissions.students.readonly",
    "https://www.googleapis.com/auth/classroom.rosters.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]

# Drive MIME types we can evaluate directly
SUPPORTED_DRIVE_MIME = {
    "application/pdf":                                                          ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/plain":                                                               ".txt",
    "image/png":                                                                ".png",
    "image/jpeg":                                                               ".jpg",
}

# Google Workspace types exported to PDF before download
EXPORT_DRIVE_MIME = {
    "application/vnd.google-apps.document":     ("application/pdf", ".pdf"),
    "application/vnd.google-apps.presentation": ("application/pdf", ".pdf"),
}

for d in [LOCAL_SUBMISSIONS_DIR, CLASSROOM_DIR, RESULTS_DIR, CREDENTIALS_DIR]:
    d.mkdir(exist_ok=True)


# ─────────────────────────────────────────────────────────────────────────────
# APP & DB
# ─────────────────────────────────────────────────────────────────────────────
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_MB * 1024 * 1024
CORS(app, resources={r"/api/*": {"origins": "*"}}, supports_credentials=False)

client          = MongoClient(MONGO_URI)
db              = client[DB_NAME]
users_col       = db["users"]
sessions_col    = db["sessions"]
submissions_col = db["submissions"]
reports_col     = db["reports"]
results_col     = db["results"]

# Mutex: protects in-memory cross-student cache across threads
_eval_lock = threading.Lock()


# ─────────────────────────────────────────────────────────────────────────────
# INDEXES
# ─────────────────────────────────────────────────────────────────────────────
def ensure_indexes():
    users_col.create_index("username", unique=True)
    users_col.create_index("email",    unique=True)

    sessions_col.create_index("created_at")
    sessions_col.create_index("source")

    submissions_col.create_index("session_id")
    submissions_col.create_index("status")
    submissions_col.create_index(
        [("session_id", 1), ("original_name", 1)],
        unique=True, name="unique_file_per_session"
    )
    # Classroom-specific — sparse so local submissions are unaffected
    submissions_col.create_index("google_submission_id", sparse=True)
    submissions_col.create_index("drive_file_id",        sparse=True)

    reports_col.create_index("Student ID")
    reports_col.create_index("session_id")
    reports_col.create_index("Plagiarism risk level")
    reports_col.create_index("Final decision")
    reports_col.create_index("Metadata.processed_at")

    results_col.create_index("student_id")
    results_col.create_index("session_id")
    results_col.create_index("plagiarism_risk_level")
    results_col.create_index("final_decision")
    results_col.create_index("academic_score")
    results_col.create_index("cross_student_similarity")
    results_col.create_index(
        [("student_id", 1), ("session_id", 1), ("metadata_file", 1)],
        unique=True, name="unique_result"
    )


ensure_indexes()


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS — GENERAL
# ─────────────────────────────────────────────────────────────────────────────
def allowed(filename: str) -> bool:
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def serialize(doc: dict) -> dict:
    """Make a MongoDB doc JSON-serialisable."""
    if doc and "_id" in doc:
        doc["_id"] = str(doc["_id"])
    return doc


def hash_password(pw: str) -> str:
    return hashlib.sha256(pw.encode()).hexdigest()


def parse_score(score_str: str) -> float:
    try:
        return float(str(score_str).split("/")[0].strip())
    except Exception:
        return 0.0


def parse_percent(value: str) -> float:
    try:
        return float(str(value).replace("%", "").strip())
    except Exception:
        return 0.0


def get_token() -> str | None:
    auth = request.headers.get("Authorization", "")
    return auth.removeprefix("Bearer ").strip() or None


def get_current_user() -> dict | None:
    token = get_token()
    if not token:
        return None
    return users_col.find_one({"token": token})


def normalize_for_analytics(raw: dict, session_id: str, source: str,
                              submission_id: str = None) -> dict:
    """
    Convert raw engine output (formatted strings) into typed numeric document
    for the results collection. Used only for analytics — NOT returned to frontend.
    """
    plagiarism = raw.get("Plagiarism", {})
    cross_str  = raw.get("Cross-student similarity", "No significant match")
    cross_val  = (
        parse_percent(cross_str.replace("%", ""))
        if "No significant match" not in cross_str
        else 0.0
    )
    return {
        "student_id":               raw.get("Student ID"),
        "session_id":               session_id,
        "submission_id":            submission_id,
        "source":                   source,
        "ocr_confidence":           parse_score(raw.get("OCR confidence", "0 / 1.0")),
        "plagiarism": {
            "lexical":             parse_score(plagiarism.get("Lexical",               "0 / 100")),
            "structural":          parse_score(plagiarism.get("Structural",            "0 / 100")),
            "research_repository": parse_percent(plagiarism.get("Research repository", "0.0 %")),
        },
        "cross_student_similarity": cross_val,
        "most_similar_student":     raw.get("Most similar student", "N/A"),
        "academic_score":           parse_score(raw.get("Academic score", "0 / 10")),
        "plagiarism_risk_level":    raw.get("Plagiarism risk level", "LOW"),
        "ai_prediction":            raw.get("AI prediction",         "UNCERTAIN"),
        "final_decision":           raw.get("Final decision",        "ACCEPT"),
        "metadata_file":            raw.get("Metadata", {}).get("file", ""),
        "reviewer_note":            None,
        "created_at":               datetime.utcnow(),
        "updated_at":               datetime.utcnow(),
    }


def save_report(raw: dict, session_id: str) -> str:
    """Store raw engine output in reports collection. Returns inserted _id as string."""
    doc = dict(raw)
    doc["session_id"]        = session_id
    doc["created_at"]        = datetime.utcnow()
    doc["reviewer_note"]     = None
    doc["reviewer_decision"] = None
    res = reports_col.insert_one(doc)
    return str(res.inserted_id)


def save_normalized(raw: dict, session_id: str, source: str = "local",
                    submission_id: str = None, report_id: str = None) -> None:
    """Store normalized numeric doc in results collection (analytics)."""
    doc = normalize_for_analytics(raw, session_id, source=source,
                                   submission_id=submission_id)
    doc["report_id"] = report_id
    results_col.update_one(
        {
            "student_id":    doc["student_id"],
            "session_id":    session_id,
            "metadata_file": doc["metadata_file"],
        },
        {"$set": doc},
        upsert=True
    )


def create_session(name: str, source: str) -> str:
    res = sessions_col.insert_one({
        "name":       name,
        "source":     source,
        "status":     "active",
        "created_at": datetime.utcnow(),
    })
    return str(res.inserted_id)


# ─────────────────────────────────────────────────────────────────────────────
# CORE: run evaluation batch
# ─────────────────────────────────────────────────────────────────────────────
def run_evaluation_batch(file_paths: list[Path], submission_ids: list[str],
                          session_id: str, source: str) -> list[dict]:
    """
    Evaluates each file, stores raw output in reports + normalized in results.
    reset_session_cache() must be called by the caller before this function.
    Must be called inside _eval_lock.
    """
    raw_results = []

    for i, (file_path, sub_id) in enumerate(zip(file_paths, submission_ids), start=1):
        student_id = f"LOCAL_{i:03d}" if source == "local" else f"CLASS_{i:03d}"

        submissions_col.update_one(
            {"_id": ObjectId(sub_id)},
            {"$set": {"status": "processing", "student_id": student_id}}
        )

        try:
            raw = evaluate_assignment(str(file_path), student_id)

            report_id = save_report(raw, session_id)
            save_normalized(raw, session_id, source=source,
                            submission_id=sub_id, report_id=report_id)

            submissions_col.update_one(
                {"_id": ObjectId(sub_id)},
                {"$set": {
                    "status":       "evaluated",
                    "student_id":   raw.get("Student ID", student_id),
                    "report_id":    report_id,
                    "evaluated_at": datetime.utcnow(),
                }}
            )

            raw["_id"] = report_id
            raw_results.append(raw)

        except Exception as e:
            submissions_col.update_one(
                {"_id": ObjectId(sub_id)},
                {"$set": {"status": "error", "error": str(e)}}
            )

    return raw_results


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS — GOOGLE OAUTH
# ─────────────────────────────────────────────────────────────────────────────
def _get_google_credentials():
    """
    Load saved token or run OAuth flow.
    On first run opens a browser window for faculty to authorise.
    Token saved to credentials/token.json for subsequent runs.
    """
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not CLIENT_SECRET_FILE.exists():
        raise FileNotFoundError(
            f"Google OAuth credentials not found at {CLIENT_SECRET_FILE}. "
            "Download from Google Cloud Console → APIs & Services → Credentials."
        )

    creds = None

    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), GOOGLE_SCOPES)

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN_FILE.write_text(creds.to_json())
        except Exception:
            creds = None   # force full re-auth if refresh fails

    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file(
            str(CLIENT_SECRET_FILE), GOOGLE_SCOPES
        )
        creds = flow.run_local_server(port=0)
        TOKEN_FILE.write_text(creds.to_json())

    return creds


def _build_google_services(creds):
    from googleapiclient.discovery import build
    classroom = build("classroom", "v1", credentials=creds, cache_discovery=False)
    drive     = build("drive",     "v3", credentials=creds, cache_discovery=False)
    return classroom, drive


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS — CLASSROOM FETCH
# ─────────────────────────────────────────────────────────────────────────────
def _fetch_turned_in_submissions(classroom_svc, course_id: str,
                                  coursework_id: str) -> list:
    """Fetch all TURNED_IN submissions with automatic pagination."""
    submissions = []
    page_token  = None

    while True:
        resp = classroom_svc.courses().courseWork().studentSubmissions().list(
            courseId=course_id,
            courseWorkId=coursework_id,
            states=["TURNED_IN"],
            pageToken=page_token,
        ).execute()

        submissions.extend(resp.get("studentSubmissions", []))
        page_token = resp.get("nextPageToken")

        if not page_token:
            break

    return submissions


def _get_student_email(classroom_svc, course_id: str, user_id: str) -> str:
    """Return student email as identifier, falls back to user_id."""
    try:
        profile = classroom_svc.courses().students().get(
            courseId=course_id, userId=user_id
        ).execute()
        return profile.get("profile", {}).get("emailAddress", user_id)
    except Exception:
        return user_id


def _extract_drive_attachments(submission: dict) -> list:
    """Pull Drive file attachments from a student submission."""
    files = []
    for att in submission.get("assignmentSubmission", {}).get("attachments", []):
        df = att.get("driveFile")
        if df:
            files.append({
                "file_id":   df.get("id"),
                "title":     df.get("title", "untitled"),
                "mime_type": df.get("mimeType", ""),
            })
    return files


def _safe_filename(title: str) -> str:
    safe = re.sub(r"[^\w\-_\. ]", "_", title)
    return safe.strip()[:100]


def _stream_to_disk(request_obj, dest_path: Path) -> None:
    from googleapiclient.http import MediaIoBaseDownload
    buf  = io.BytesIO()
    dl   = MediaIoBaseDownload(buf, request_obj)
    done = False
    while not done:
        _, done = dl.next_chunk()
    dest_path.write_bytes(buf.getvalue())


def _download_drive_file(drive_svc, file_id: str, title: str,
                          mime_type: str, dest_dir: Path):

    try:
        # Always fetch real metadata
        file_meta = drive_svc.files().get(
            fileId=file_id,
            fields="mimeType,name"
        ).execute()

        real_mime = file_meta.get("mimeType")
        filename  = _safe_filename(file_meta.get("name", title))

        # If it's a Google Doc/Slides/etc → export to PDF
        if real_mime and real_mime.startswith("application/vnd.google-apps"):
            dest_path = dest_dir / (filename + ".pdf")
            req = drive_svc.files().export_media(
                fileId=file_id,
                mimeType="application/pdf"
            )
            _stream_to_disk(req, dest_path)
            return dest_path, "application/pdf"

        # Otherwise download normally
        dest_path = dest_dir / filename
        req = drive_svc.files().get_media(fileId=file_id)
        _stream_to_disk(req, dest_path)

        return dest_path, real_mime

    except Exception as e:
        print("Drive download error:", e)
        return None


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES — AUTH
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/auth/login", methods=["POST"])
def login():
    """POST { username, password } → { token, user }"""
    body     = request.get_json(force=True, silent=True) or {}
    username = body.get("username", "").strip()
    password = body.get("password", "")

    if not username or not password:
        return jsonify({"error": "username and password required"}), 400

    user = users_col.find_one({"username": username})
    if not user or user.get("password_hash") != hash_password(password):
        return jsonify({"error": "Invalid credentials"}), 401

    users_col.update_one({"_id": user["_id"]},
                          {"$set": {"last_login": datetime.utcnow()}})

    return jsonify({
        "token": user.get("token"),
        "user":  {"username": user["username"], "role": user.get("role", "faculty")}
    })


@app.route("/api/auth/register", methods=["POST"])
def register():
    """POST { username, email, password } → { token, user }"""
    body     = request.get_json(force=True, silent=True) or {}
    username = body.get("username", "").strip()
    email    = body.get("email",    "").strip()
    password = body.get("password", "")

    if not username or not email or not password:
        return jsonify({"error": "username, email and password required"}), 400
    if users_col.find_one({"username": username}):
        return jsonify({"error": "Username already taken"}), 409
    if users_col.find_one({"email": email}):
        return jsonify({"error": "Email already registered"}), 409

    token = hashlib.sha256(
        f"{username}{datetime.utcnow().isoformat()}".encode()
    ).hexdigest()

    users_col.insert_one({
        "username":      username,
        "email":         email,
        "password_hash": hash_password(password),
        "role":          "faculty",
        "token":         token,
        "created_at":    datetime.utcnow(),
    })
    return jsonify({
        "token": token,
        "user":  {"username": username, "role": "faculty"}
    }), 201


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES — DASHBOARD
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/dashboard/stats", methods=["GET"])
def dashboard_stats():
    """GET /api/dashboard/stats → { total_submissions, accepted, review_required, high_plagiarism }"""
    return jsonify({
        "total_submissions": reports_col.count_documents({}),
        "accepted":          reports_col.count_documents({"Final decision": "ACCEPT"}),
        "review_required":   reports_col.count_documents({"Final decision": "REVIEW_REQUIRED"}),
        "high_plagiarism":   reports_col.count_documents({"Plagiarism risk level": "HIGH"}),
    })


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES — EVALUATION: LOCAL
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/evaluation/local", methods=["POST"])
def evaluate_local():
    """
    POST /api/evaluation/local
    Multipart form-data: files (one or more)
    Response: { evaluation_id, status, results: EvaluationResult[] }
    """
    file_list = request.files.getlist("files") or request.files.getlist("files[]")

    if not file_list or all(f.filename == "" for f in file_list):
        return jsonify({"error": "No files received"}), 400

    valid_files = [f for f in file_list if f.filename and allowed(f.filename)]
    if not valid_files:
        return jsonify({"error": f"No supported files. Allowed: {ALLOWED_EXTENSIONS}"}), 400

    session_id = create_session(
        name=f"Local {datetime.utcnow().strftime('%Y-%m-%d %H:%M')}",
        source="local"
    )

    file_paths, submission_ids, skipped = [], [], []

    for f in valid_files:
        original_name = secure_filename(f.filename)
        dest_path     = LOCAL_SUBMISSIONS_DIR / original_name

        if submissions_col.find_one({"session_id": session_id,
                                      "original_name": original_name}):
            skipped.append(original_name)
            continue

        f.save(dest_path)
        sub_res = submissions_col.insert_one({
            "session_id":    session_id,
            "source":        "local",
            "original_name": original_name,
            "stored_path":   str(dest_path),
            "size_bytes":    dest_path.stat().st_size,
            "extension":     Path(original_name).suffix.lower(),
            "student_id":    None,
            "status":        "pending",
            "uploaded_at":   datetime.utcnow(),
            "evaluated_at":  None,
            "error":         None,
        })
        file_paths.append(dest_path)
        submission_ids.append(str(sub_res.inserted_id))

    if not file_paths:
        return jsonify({
            "evaluation_id": session_id,
            "status":        "skipped",
            "results":       [],
            "skipped":       skipped,
        }), 200

    with _eval_lock:
        reset_session_cache()
        results = run_evaluation_batch(file_paths, submission_ids, session_id, "local")

    # Persist to result_local.json for main_local.py compatibility
    existing = []
    if LOCAL_JSON.exists():
        try:
            with open(LOCAL_JSON, encoding="utf-8") as jf:
                existing = json.load(jf)
            if not isinstance(existing, list):
                existing = []
        except Exception:
            existing = []
    with open(LOCAL_JSON, "w", encoding="utf-8") as jf:
        json.dump(existing + results, jf, indent=2)

    sessions_col.update_one(
        {"_id": ObjectId(session_id)},
        {"$set": {"status": "completed", "completed_at": datetime.utcnow()}}
    )

    return jsonify({
        "evaluation_id": session_id,
        "status":        "completed",
        "results":       results,
        "skipped":       skipped,
    }), 201


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES — EVALUATION: CLASSROOM (Google Classroom + Drive)
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/evaluation/classroom", methods=["POST"])
def evaluate_classroom():
    """
    POST /api/evaluation/classroom
    Body: { course_id, coursework_id }

    1. Authenticates with Google OAuth2
    2. Fetches all TURNED_IN submissions from Classroom API
    3. Downloads Drive attachments (exports Google Docs → PDF)
    4. Skips already-evaluated submissions
    5. Runs the same evaluation pipeline as local mode
    6. Stores results in reports + results collections
    """
    body          = request.get_json(force=True, silent=True) or {}
    course_id     = body.get("course_id",     "").strip()
    coursework_id = body.get("coursework_id", "").strip()

    if not course_id or not coursework_id:
        return jsonify({"error": "course_id and coursework_id required"}), 400

    # ── Auth ──────────────────────────────────────────────────────
    try:
        creds = _get_google_credentials()
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 503
    except Exception as e:
        return jsonify({"error": f"OAuth error: {e}"}), 503

    classroom_svc, drive_svc = _build_google_services(creds)

    # ── Session ───────────────────────────────────────────────────
    session_id = create_session(
        name=f"Classroom {datetime.utcnow().strftime('%Y-%m-%d %H:%M')}",
        source="classroom"
    )

    # ── Fetch submissions ─────────────────────────────────────────
    try:
        raw_submissions = _fetch_turned_in_submissions(
            classroom_svc, course_id, coursework_id
        )
    except Exception as e:
        return jsonify({"error": f"Classroom API error: {e}"}), 502

    if not raw_submissions:
        sessions_col.update_one(
            {"_id": ObjectId(session_id)},
            {"$set": {"status": "completed", "completed_at": datetime.utcnow()}}
        )
        return jsonify({
            "evaluation_id": session_id,
            "status":        "completed",
            "results":       [],
            "message":       "No TURNED_IN submissions found.",
        })

    # ── Download files + create submission records ─────────────────
    file_paths, submission_ids, skipped, errors = [], [], [], []

    for sub in raw_submissions:
        google_submission_id = sub.get("id")
        user_id              = sub.get("userId")

        # Skip if already evaluated in this session
        already = submissions_col.find_one({
            "session_id":           session_id,
            "google_submission_id": google_submission_id,
            "status":               "evaluated",
        })
        if already:
            skipped.append(google_submission_id)
            continue

        student_label = _get_student_email(classroom_svc, course_id, user_id)
        drive_files   = _extract_drive_attachments(sub)

        if not drive_files:
            skipped.append(google_submission_id)
            continue

        downloaded = False
        for df in drive_files:
            try:
                file_meta = drive_svc.files().get(
                fileId=df["file_id"],
                fields="mimeType,name"
                ).execute()

                real_mime = file_meta.get("mimeType")
                result = _download_drive_file(
                    drive_svc,
                    file_id=df["file_id"],
                    title=file_meta.get("name", df["title"]),
                    mime_type=real_mime,
                    dest_dir=CLASSROOM_DIR,
                )
            except Exception as e:
                errors.append({"submission_id": google_submission_id, "reason": str(e)})
                continue

            if result is None:
                errors.append({
                    "submission_id": google_submission_id,
                    "reason": f"Unsupported MIME type: {df['mime_type']}"
                })
                continue

            local_path, final_mime = result

            sub_res = submissions_col.insert_one({
                # ── Core schema fields ────────────────────────────
                "session_id":    session_id,
                "source":        "classroom",
                "original_name": local_path.name,
                "stored_path":   str(local_path),
                "size_bytes":    local_path.stat().st_size,
                "extension":     local_path.suffix.lower(),
                "student_id":    student_label,
                "report_id":     None,
                "status":        "pending",
                "error":         None,
                "uploaded_at":   datetime.utcnow(),
                "evaluated_at":  None,
                # ── Classroom-specific extensions ─────────────────
                "google_submission_id": google_submission_id,
                "drive_file_id":        df["file_id"],
                "course_id":            course_id,
                "coursework_id":        coursework_id,
                "original_mime_type":   final_mime,
            })

            file_paths.append(local_path)
            submission_ids.append(str(sub_res.inserted_id))
            downloaded = True
            break   # one file per student submission

        if not downloaded and google_submission_id not in skipped:
            skipped.append(google_submission_id)

    if not file_paths:
        sessions_col.update_one(
            {"_id": ObjectId(session_id)},
            {"$set": {"status": "completed", "completed_at": datetime.utcnow()}}
        )
        return jsonify({
            "evaluation_id": session_id,
            "status":        "completed",
            "results":       [],
            "skipped":       skipped,
            "errors":        errors,
            "message":       "No downloadable files found.",
        })

    # ── Run evaluation pipeline (same as local mode) ──────────────
    with _eval_lock:
        reset_session_cache()
        results = run_evaluation_batch(
            file_paths, submission_ids, session_id, source="classroom"
        )

    # Persist to result_classroom.json for main_classroom.py compatibility
    with open(CLASSROOM_JSON, "w", encoding="utf-8") as jf:
        json.dump(results, jf, indent=2)

    sessions_col.update_one(
        {"_id": ObjectId(session_id)},
        {"$set": {"status": "completed", "completed_at": datetime.utcnow()}}
    )

    return jsonify({
        "evaluation_id": session_id,
        "status":        "completed",
        "results":       results,
        "skipped":       skipped,
        "errors":        errors,
    }), 201


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES — GOOGLE CLASSROOM AUTH UTILITIES
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/classroom/auth-status", methods=["GET"])
def classroom_auth_status():
    """Check whether a valid Google OAuth token exists."""
    if not CLIENT_SECRET_FILE.exists():
        return jsonify({"authenticated": False, "reason": "credentials file missing"})
    if not TOKEN_FILE.exists():
        return jsonify({"authenticated": False, "reason": "not yet authorised"})
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), GOOGLE_SCOPES)
        if creds.valid:
            return jsonify({"authenticated": True})
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            TOKEN_FILE.write_text(creds.to_json())
            return jsonify({"authenticated": True})
    except Exception as e:
        return jsonify({"authenticated": False, "reason": str(e)})
    return jsonify({"authenticated": False, "reason": "token invalid"})


@app.route("/api/classroom/revoke", methods=["POST"])
def classroom_revoke():
    """Delete the saved Google token — forces re-auth on next request."""
    if TOKEN_FILE.exists():
        TOKEN_FILE.unlink()
    return jsonify({"ok": True, "message": "Token revoked. Next request will trigger OAuth."})


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES — EVALUATION STATUS
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/evaluation/<evaluation_id>/status", methods=["GET"])
def evaluation_status(evaluation_id):
    """GET /api/evaluation/:id/status → { status, progress }"""
    try:
        session = sessions_col.find_one({"_id": ObjectId(evaluation_id)})
    except Exception:
        return jsonify({"error": "Invalid ID"}), 400
    if not session:
        return jsonify({"error": "Not found"}), 404

    total     = submissions_col.count_documents({"session_id": evaluation_id})
    evaluated = submissions_col.count_documents({"session_id": evaluation_id, "status": "evaluated"})
    errors    = submissions_col.count_documents({"session_id": evaluation_id, "status": "error"})

    return jsonify({
        "status":   session.get("status", "active"),
        "progress": {"total": total, "evaluated": evaluated, "errors": errors},
    })


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES — REPORTS
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/reports", methods=["GET"])
def get_reports():
    """GET /api/reports → EvaluationResult[]"""
    filt = {}
    if v := request.args.get("session_id"): filt["session_id"]           = v
    if v := request.args.get("risk"):       filt["Plagiarism risk level"] = v.upper()
    if v := request.args.get("decision"):   filt["Final decision"]        = v.upper()

    page  = max(int(request.args.get("page",  1)),  1)
    limit = min(int(request.args.get("limit", 50)), 200)
    skip  = (page - 1) * limit

    docs = list(
        reports_col.find(filt)
        .sort("Metadata.processed_at", DESCENDING)
        .skip(skip).limit(limit)
    )

    clean = []
    for doc in docs:
        for key in ("session_id", "reviewer_note", "reviewer_decision", "created_at"):
            doc.pop(key, None)
        clean.append(serialize(doc))

    return jsonify(clean), 200


@app.route("/api/reports/<report_id>", methods=["GET"])
def get_report(report_id):
    """GET /api/reports/:id → EvaluationResult"""
    try:
        doc = reports_col.find_one({"_id": ObjectId(report_id)})
    except Exception:
        return jsonify({"error": "Invalid ID"}), 400
    if not doc:
        return jsonify({"error": "Report not found"}), 404

    for key in ("session_id", "reviewer_note", "reviewer_decision", "created_at"):
        doc.pop(key, None)
    return jsonify(serialize(doc)), 200


@app.route("/api/reports/<report_id>", methods=["PATCH"])
def update_report(report_id):
    """Reviewer override."""
    body         = request.get_json(force=True, silent=True) or {}
    allowed_keys = {"Final decision", "Plagiarism risk level",
                    "reviewer_note", "reviewer_decision"}
    update = {k: v for k, v in body.items() if k in allowed_keys}

    if not update:
        return jsonify({"error": "Nothing to update"}), 400
    try:
        res = reports_col.update_one({"_id": ObjectId(report_id)}, {"$set": update})
    except Exception:
        return jsonify({"error": "Invalid ID"}), 400
    if res.matched_count == 0:
        return jsonify({"error": "Not found"}), 404
    return jsonify({"ok": True, "modified": res.modified_count})


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES — ANALYTICS
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/analytics/summary", methods=["GET"])
def analytics_summary():
    filt  = {}
    if v := request.args.get("session_id"): filt["session_id"] = v

    total = results_col.count_documents(filt)
    if total == 0:
        return jsonify({"ok": True, "total": 0})

    base = [{"$match": filt}] if filt else []

    def dist(field):
        return {d["_id"]: d["count"] for d in results_col.aggregate(
            base + [{"$group": {"_id": f"${field}", "count": {"$sum": 1}}}]
        )}

    avg_raw = list(results_col.aggregate(base + [{"$group": {
        "_id":                None,
        "avg_academic_score": {"$avg": "$academic_score"},
        "avg_lexical":        {"$avg": "$plagiarism.lexical"},
        "avg_structural":     {"$avg": "$plagiarism.structural"},
        "avg_cross_student":  {"$avg": "$cross_student_similarity"},
    }}]))
    averages = (
        {k: round(v, 3) for k, v in avg_raw[0].items() if k != "_id"}
        if avg_raw else {}
    )

    return jsonify({
        "ok":            True,
        "total":         total,
        "risk_dist":     dist("plagiarism_risk_level"),
        "decision_dist": dist("final_decision"),
        "averages":      averages,
    })


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES — HEALTH
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/health", methods=["GET"])
def health():
    try:
        client.admin.command("ping")
        db_ok = True
    except Exception:
        db_ok = False
    return jsonify({
        "ok":        db_ok,
        "service":   "evaluation-api",
        "version":   "3.0.0",
        "database":  "connected" if db_ok else "unreachable",
        "timestamp": datetime.utcnow().isoformat(),
    })


# ─────────────────────────────────────────────────────────────────────────────
# ERROR HANDLERS
# ─────────────────────────────────────────────────────────────────────────────
@app.errorhandler(413)
def file_too_large(e):
    return jsonify({"error": f"File exceeds {MAX_FILE_MB}MB limit"}), 413

@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": "Endpoint not found"}), 404

@app.errorhandler(405)
def method_not_allowed(e):
    return jsonify({"error": "Method not allowed"}), 405

@app.errorhandler(500)
def internal_error(e):
    return jsonify({"error": "Internal server error"}), 500


@app.route("/api/classroom/list-courses", methods=["GET"])
def list_courses():
    creds = _get_google_credentials()
    classroom_svc, _ = _build_google_services(creds)

    courses = classroom_svc.courses().list().execute()
    return jsonify(courses)

@app.route("/api/classroom/list-coursework", methods=["GET"])
def list_coursework():
    creds = _get_google_credentials()
    classroom_svc, _ = _build_google_services(creds)

    work = classroom_svc.courses().courseWork().list(
        courseId="825923457523"
    ).execute()

    return jsonify(work)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, debug=False)
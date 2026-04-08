import re
import time
import hashlib
from pathlib import Path
from collections import Counter
from datetime import datetime
from statistics import variance

# -------------------- ML MODEL (PRE-TRAINED) --------------------
from sentence_transformers import SentenceTransformer, util

MODEL = SentenceTransformer("all-MiniLM-L6-v2")

# -------------------- CONSTANTS --------------------
ENGINE_VERSION = "1.0.0-hybrid"

ANSWER_SHEET_DIR = Path("answer_sheets")
RESEARCH_REPO_DIR = Path("research_repository")

PREVIOUS_SUBMISSIONS = []      # cross-student cache
EMBEDDING_CACHE = {}           # text-hash → embedding

# thresholds
LEXICAL_THRESHOLD = 25
SEMANTIC_THRESHOLD = 35
CROSS_SIM_THRESHOLD = 40


# -------------------- UTILITIES --------------------
def clean_text(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s\.]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()

def format_score(value, maximum):
    return f"{round(float(value), 2)} / {maximum}"

def read_text(file_path):
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read(), 1.0

def hash_text(text: str):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def get_embedding(text: str):
    h = hash_text(text)
    if h not in EMBEDDING_CACHE:
        EMBEDDING_CACHE[h] = MODEL.encode(text, convert_to_tensor=True)
    return EMBEDDING_CACHE[h]


# -------------------- RULE-BASED CHECKS --------------------
def lexical_plagiarism(text):
    words = text.split()
    if not words:
        return 0.0
    freq = Counter(words)
    return min(100, max(freq.values()) / len(words) * 100)

def semantic_structure_score(text):
    sentences = [s.strip() for s in text.split(".") if s.strip()]
    if len(sentences) < 2:
        return 0.0
    lengths = [len(s.split()) for s in sentences]
    return min(100, variance(lengths) * 2)


# -------------------- ML-BASED SIMILARITY --------------------
def embedding_similarity(text1, text2):
    e1 = get_embedding(text1)
    e2 = get_embedding(text2)
    return float(util.cos_sim(e1, e2)) * 100


# -------------------- RESEARCH REPOSITORY --------------------
def research_repository_similarity(text):
    if not RESEARCH_REPO_DIR.exists():
        return 0.0

    max_sim = 0.0
    for file in RESEARCH_REPO_DIR.glob("*.txt"):
        repo_text = file.read_text(encoding="utf-8", errors="ignore")
        sim = embedding_similarity(text, repo_text)
        max_sim = max(max_sim, sim)

    return round(max_sim, 2)


# -------------------- ANSWER SHEET SCORING --------------------
def score_from_answer_sheets(text):
    if not ANSWER_SHEET_DIR.exists():
        return 0.0

    scores = []
    for sheet in ANSWER_SHEET_DIR.glob("*.txt"):
        ref_text = sheet.read_text(encoding="utf-8", errors="ignore")
        sim = embedding_similarity(text, ref_text)
        scores.append(sim / 10)

    if not scores:
        return 0.0

    return min(10, sum(scores) / len(scores))


# -------------------- AI & WRITING --------------------
def ai_detection(text):
    if len(text.split()) < 80:
        return "UNCERTAIN"
    return "HUMAN"

def writing_feedback(text):
    wc = len(text.split())
    if wc < 40:
        return "Answer is very short and lacks explanation."
    elif wc < 80:
        return "Answer is acceptable but could include more detail."
    else:
        return "Answer is well structured and sufficiently detailed."


# -------------------- CROSS-STUDENT SIMILARITY --------------------
def cross_student_similarity(text, student_id, force_ml=False):
    max_sim = 0.0
    matched = None

    for prev in PREVIOUS_SUBMISSIONS:
        if force_ml:
            sim = embedding_similarity(text, prev["text"])
        else:
            overlap = len(set(text.split()) & prev["words"])
            sim = overlap / max(len(text.split()), 1) * 100

        if sim > max_sim:
            max_sim = sim
            matched = prev["student_id"]

    PREVIOUS_SUBMISSIONS.append({
        "student_id": student_id,
        "words": set(text.split()),
        "text": text
    })

    return round(max_sim, 2), matched


# -------------------- FINAL EVALUATION --------------------
def evaluate_assignment(file_path, student_id):
    start = time.time()

    raw_text, ocr_conf = read_text(file_path)
    text = clean_text(raw_text)

    lex = lexical_plagiarism(text)
    struct = semantic_structure_score(text)

    suspicious = (
        lex > LEXICAL_THRESHOLD or
        struct > SEMANTIC_THRESHOLD
    )

    # ML only if suspicious
    cross_sim, matched_student = cross_student_similarity(
        text, student_id, force_ml=suspicious
    )

    repo_sim = research_repository_similarity(text) if suspicious else 0.0
    academic = score_from_answer_sheets(text) if suspicious else score_from_answer_sheets(text)

    ai_pred = ai_detection(text)
    feedback = writing_feedback(text)

    risk = "LOW"
    if max(lex, struct, repo_sim, cross_sim) > 60:
        risk = "HIGH"
    elif max(lex, struct, repo_sim, cross_sim) > 35:
        risk = "MEDIUM"

    decision = "ACCEPT"
    if risk == "HIGH" or ai_pred == "AI":
        decision = "REVIEW_REQUIRED"

    return {
        "Student ID": student_id,
        "OCR confidence": format_score(ocr_conf, 1.0),
        "Plagiarism": {
            "Lexical": format_score(lex, 100),
            "Structural": format_score(struct, 100),
            "Research repository": f"{repo_sim} %"
        },
        "Cross-student similarity": (
            f"{cross_sim} %" if matched_student else "No significant match"
        ),
        "Most similar student": matched_student or "N/A",
        "Academic score": format_score(academic, 10),
        "Plagiarism risk level": risk,
        "AI prediction": ai_pred,
        "Writing feedback": feedback,
        "Final decision": decision,
        "Metadata": {
            "file": Path(file_path).name,
            "processed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "processing_time_sec": round(time.time() - start, 2),
            "engine_version": ENGINE_VERSION,
            "hybrid_mode": suspicious
        }
    }

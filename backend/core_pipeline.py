"""
CORE PIPELINE — Academic Integrity Engine v3.0
===============================================
Drop-in replacement for core_pipeline.py.

app.py imports:
    from core_pipeline import evaluate_assignment, reset_session_cache

AI Detection sources (keys loaded from .env):
    HF_API_KEY      = "hf_xxxx"   → huggingface.co/settings/tokens  (free, rate-limited)
    SAPLING_API_KEY = "your_key"  → sapling.ai/developer             (2k chars/request free)

Install dependencies:
    pip install sentence-transformers pdfplumber python-docx pytesseract Pillow python-dotenv requests
"""

import re
import os
import time
import hashlib
import requests
from pathlib import Path
from collections import Counter, deque
from datetime import datetime
from math import log2
from statistics import mean
from typing import Dict, List, Optional, Tuple

from dotenv import load_dotenv
load_dotenv()

from sentence_transformers import SentenceTransformer, util

# Keys loaded from .env — None if not yet set, detectors skip gracefully
HF_API_KEY      = os.getenv("HF_API_KEY")      or None
SAPLING_API_KEY = os.getenv("SAPLING_API_KEY") or None


# ================================================================
# ENGINE CONFIG
# ================================================================

ENGINE_VERSION = "3.0.0-ensemble"

ANSWER_SHEET_DIR  = Path("answer_sheets")
RESEARCH_REPO_DIR = Path("research_repository")

# ── Cross-student cache ───────────────────────────────────────────
# MUST be cleared at the start of every new evaluation session via
# reset_session_cache(). app.py and main_local.py should call this
# before each batch to prevent similarity leaking across sessions.
PREVIOUS_SUBMISSIONS: List[Dict] = []

# Internal bounded deque for ML-based cross-student similarity
_CROSS_CACHE: deque = deque(maxlen=500)


def reset_session_cache() -> None:
    # Clear all cross-student state before a new evaluation session.
    # Prevents similarity scores from bleeding across batches.
    PREVIOUS_SUBMISSIONS.clear()
    _CROSS_CACHE.clear()


EMBEDDING_CACHE: Dict[str, object] = {}

MODEL = SentenceTransformer("all-MiniLM-L6-v2")

# ── Risk thresholds ───────────────────────────────────────────────
LEXICAL_RISK      = 30
STRUCTURAL_RISK   = 35
HIGH_RISK_SCORE   = 65
MEDIUM_RISK_SCORE = 40

# ── Supported answer sheet formats ───────────────────────────────
SUPPORTED_SHEET_FORMATS = {".txt", ".pdf", ".docx"}


# ================================================================
# UTILITIES
# ================================================================

def clean_text(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9\.\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def get_embedding(text: str):
    h = hash_text(text)
    if h not in EMBEDDING_CACHE:
        EMBEDDING_CACHE[h] = MODEL.encode(text, convert_to_tensor=True)
    return EMBEDDING_CACHE[h]


def cosine_similarity(t1: str, t2: str) -> float:
    return float(util.cos_sim(get_embedding(t1), get_embedding(t2))) * 100


def format_score(v, maxv) -> str:
    return f"{round(float(v), 2)} / {maxv}"


# ================================================================
# FILE EXTRACTION
# ================================================================

def read_text(file_path) -> Tuple[str, float]:
    path = Path(file_path)
    ext  = path.suffix.lower()

    # ── PDF ──────────────────────────────────────────────────────
    if ext == ".pdf":
        try:
            import pdfplumber
            with pdfplumber.open(path) as pdf:
                text = "\n".join(
                    page.extract_text() or "" for page in pdf.pages
                ).strip()
            return text, (1.0 if text else 0.5)
        except Exception:
            return "", 0.0

    # ── DOCX ─────────────────────────────────────────────────────
    if ext == ".docx":
        try:
            from docx import Document
            doc  = Document(str(path))
            text = "\n".join(p.text for p in doc.paragraphs).strip()
            return text, (1.0 if text else 0.5)
        except Exception:
            return "", 0.0

    # ── Images (PNG / JPG) — OCR via pytesseract ─────────────────
    if ext in {".png", ".jpg", ".jpeg"}:
        try:
            import pytesseract
            from PIL import Image
            text = pytesseract.image_to_string(Image.open(path)).strip()
            return text, (0.75 if text else 0.3)
        except Exception:
            return "", 0.0

    # ── Plain text ────────────────────────────────────────────────
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read(), 1.0
    except Exception:
        return "", 0.0


# ================================================================
# STUDENT ID EXTRACTION
# ================================================================

def _extract_student_id(text: str, fallback: str) -> str:
    header = text[:500]

    match = re.search(
        r"student\s*name\s*[:\-]\s*([A-Za-z\s]+?)(?:\s+course\s*:|\n|$)",
        header,
        re.IGNORECASE
    )

    if match:
        value = match.group(1).strip()
        value = re.sub(r"\s+", " ", value)

        if 2 < len(value) < 50:
            return value.title()

    return fallback

# ================================================================
# PLAGIARISM — LEXICAL ENTROPY
# ================================================================

def _lexical_entropy(text: str) -> float:
    """
    Shannon entropy over word distribution.
    Low entropy = repetitive = suspicious.
    Returns 0-100 where higher = more suspicious.
    """
    words = text.split()
    if len(words) < 20:
        return 0.0

    freq    = Counter(words)
    probs   = [c / len(words) for c in freq.values()]
    entropy = -sum(p * log2(p) for p in probs)

    return max(0.0, min(100.0, (1 - entropy / 8) * 100))


# ================================================================
# PLAGIARISM — STRUCTURAL UNIFORMITY
# ================================================================

def _structural_uniformity(text: str) -> float:
    """
    Measures how uniform sentence lengths are.
    Uniform = AI-like or copy-pasted = suspicious.
    Returns 0-100 where higher = more suspicious.
    """
    sentences = [s.strip() for s in text.split(".") if len(s.split()) > 3]
    if len(sentences) < 3:
        return 0.0

    lengths = [len(s.split()) for s in sentences]
    avg     = mean(lengths)
    var     = sum((l - avg) ** 2 for l in lengths) / len(lengths)

    return min(100.0, max(0.0, 100 - var * 1.5))


# ================================================================
# REPOSITORY SIMILARITY
# ================================================================

def _repository_similarity(text: str) -> float:
    if not RESEARCH_REPO_DIR.exists():
        return 0.0

    best = 0.0
    for f in RESEARCH_REPO_DIR.glob("*.txt"):
        sim  = cosine_similarity(text, f.read_text(errors="ignore"))
        best = max(best, sim)
    return round(best, 2)


# ================================================================
# CROSS-STUDENT SIMILARITY
# ================================================================

def _cross_student_similarity(text: str, student_id: str) -> Tuple[float, Optional[str]]:
    """Always uses ML embeddings for accuracy."""
    best  = 0.0
    match = None

    for prev in _CROSS_CACHE:
        sim = cosine_similarity(text, prev["text"])
        if sim > best:
            best  = sim
            match = prev["student_id"]

    _CROSS_CACHE.append({"student_id": student_id, "text": text})

    # Keep PREVIOUS_SUBMISSIONS in sync so app.py's .clear() stays effective
    PREVIOUS_SUBMISSIONS.append({
        "student_id": student_id,
        "words":      set(text.split()),
        "text":       text
    })

    return round(best, 2), match


# ================================================================
# ACADEMIC SCORING
# ================================================================

def _academic_score(text: str) -> float:
    if not ANSWER_SHEET_DIR.exists():
        return 0.0

    scores = []
    for f in ANSWER_SHEET_DIR.iterdir():
        if not f.is_file() or f.suffix.lower() not in SUPPORTED_SHEET_FORMATS:
            continue

        sheet_text, _ = read_text(f)
        if not sheet_text or len(sheet_text.split()) < 5:
            continue

        scores.append(cosine_similarity(text, sheet_text))

    if not scores:
        return 0.0

    return round(min(10.0, mean(scores) / 10), 2)


# ================================================================
# WRITING QUALITY
# ================================================================

def _writing_feedback(text: str) -> str:
    wc = len(text.split())
    if wc < 40:
        return "Answer is very short and lacks explanation."
    if wc < 80:
        return "Answer is acceptable but could include more detail."
    return "Answer is well structured and sufficiently detailed."


# ================================================================
# AI DETECTION — LOCAL HEURISTICS
# ================================================================

# Hedge/filler words humans use far more than AI
_FILLER_WORDS = {
    "basically", "honestly", "literally", "actually", "kind of",
    "sort of", "you know", "i mean", "like", "just", "pretty much",
    "maybe", "probably", "i think", "i guess", "right", "okay",
    "well", "anyway", "stuff", "things", "a bit", "really", "so"
}

# Formal connectives AI overuses
_AI_TRANSITIONS = {
    "furthermore", "moreover", "additionally", "consequently",
    "therefore", "thus", "hence", "nevertheless", "nonetheless",
    "in conclusion", "to summarize", "in summary", "importantly",
    "significantly", "it is worth noting", "notably",
    "it should be noted"
}


def _local_ai_heuristics(text: str) -> Dict:
    """
    5-signal weighted heuristic. Returns internal label + score.
    Internal labels: POSSIBLY_AI | LIKELY_HUMAN | UNCERTAIN
    Mapped to schema values (HUMAN | AI | UNCERTAIN) before leaving module.
    """
    words = text.split()
    if len(words) < 60:
        return {"label": "UNCERTAIN", "score": 0.5}

    sentences = [s.strip() for s in text.split(".") if len(s.split()) > 3]

    # ── Signal 1: Burstiness (uniform lengths = AI-like) ─────────
    if len(sentences) >= 4:
        lengths = [len(s.split()) for s in sentences]
        avg     = mean(lengths)
        var     = sum((l - avg) ** 2 for l in lengths) / len(lengths)
        burst   = max(0.0, min(1.0, 1 - var / 60))
    else:
        burst = 0.5

    # ── Signal 2: Type-token ratio (diverse vocab = AI-like) ─────
    ttr       = len(set(words)) / len(words)
    ttr_score = min(ttr * 1.5, 1.0)

    # ── Signal 3: Casual punctuation (low rate = AI-like) ────────
    casual      = len(re.findall(r"[!?]|--|\.{3}", text))
    punct_rate  = casual / max(len(text), 1)
    punct_score = 1 - min(punct_rate * 200, 1.0)

    # ── Signal 4: Filler words (absent = AI-like) ─────────────────
    filler_hits  = sum(1 for w in words if w in _FILLER_WORDS)
    filler_score = 1 - min((filler_hits / len(words)) * 50, 1.0)

    # ── Signal 5: AI transition density (high = AI-like) ─────────
    lower      = text.lower()
    trans_hits = sum(1 for t in _AI_TRANSITIONS if t in lower)
    transition = min(trans_hits / max(len(sentences), 1), 1.0)

    # ── Weighted combination ──────────────────────────────────────
    ai_score = (
        burst        * 0.30 +
        ttr_score    * 0.25 +
        punct_score  * 0.15 +
        filler_score * 0.15 +
        transition   * 0.15
    )

    if ai_score > 0.65:
        label = "POSSIBLY_AI"
    elif ai_score < 0.35:
        label = "LIKELY_HUMAN"
    else:
        label = "UNCERTAIN"

    return {
        "label": label,
        "score": round(ai_score, 3),
        "signals": {
            "burstiness":      round(burst, 3),
            "vocab_diversity": round(ttr_score, 3),
            "low_punctuation": round(punct_score, 3),
            "no_fillers":      round(filler_score, 3),
            "ai_transitions":  round(transition, 3),
        }
    }


# ================================================================
# AI DETECTION — EXTERNAL APIS
# ================================================================

def _hf_detect(text: str) -> Optional[Dict]:
    """HuggingFace roberta-base-openai-detector. Free, rate-limited."""
    if not HF_API_KEY:
        return None
    try:
        resp = requests.post(
            "https://api-inference.huggingface.co/models/roberta-base-openai-detector",
            headers={"Authorization": f"Bearer {HF_API_KEY}"},
            json={"inputs": text[:512]},
            timeout=10
        )
        if resp.status_code != 200:
            return None

        result = resp.json()
        if not result or not isinstance(result[0], list):
            return None

        scores  = {r["label"]: r["score"] for r in result[0]}
        ai_prob = scores.get("Fake", 0.0)

        return {
            "source":     "HuggingFace",
            "label":      "POSSIBLY_AI" if ai_prob > 0.6 else "LIKELY_HUMAN",
            "confidence": round(ai_prob * 100, 2)
        }
    except Exception as e:
        return {"source": "HuggingFace", "error": str(e)}


def _sapling_detect(text: str) -> Optional[Dict]:
    """Sapling AI. Free: 2,000 chars/request."""
    if not SAPLING_API_KEY:
        return None
    try:
        resp = requests.post(
            "https://api.sapling.ai/api/v1/aidetect",
            json={"key": SAPLING_API_KEY, "text": text[:2000]},
            timeout=10
        )
        if resp.status_code != 200:
            return None

        score = resp.json().get("score", 0.0)
        label = (
            "POSSIBLY_AI"  if score > 0.6 else
            "UNCERTAIN"    if score > 0.4 else
            "LIKELY_HUMAN"
        )
        return {
            "source":     "Sapling",
            "label":      label,
            "confidence": round(score * 100, 2)
        }
    except Exception as e:
        return {"source": "Sapling", "error": str(e)}


def _map_to_schema_label(internal: str) -> str:
    """
    Map internal labels to MongoDB schema enum values.
    Schema allows: "HUMAN" | "AI" | "UNCERTAIN"
    """
    return {
        "POSSIBLY_AI":  "AI",
        "LIKELY_HUMAN": "HUMAN",
        "UNCERTAIN":    "UNCERTAIN",
    }.get(internal, "UNCERTAIN")


def _ensemble_ai_detection(text: str) -> Tuple[str, Dict]:
    """
    Runs local heuristics + all configured API detectors.
    Final verdict = majority vote.

    Returns:
        schema_label — "HUMAN" | "AI" | "UNCERTAIN"  (for MongoDB/frontend)
        detail       — full breakdown stored in Metadata
    """
    results = []

    local = _local_ai_heuristics(text)
    results.append({"source": "LocalHeuristics", "label": local["label"]})

    for detector in [_hf_detect, _sapling_detect]:
        r = detector(text)
        if r and "error" not in r:
            results.append(r)

    ai_votes    = sum(1 for r in results if r["label"] == "POSSIBLY_AI")
    human_votes = sum(1 for r in results if r["label"] == "LIKELY_HUMAN")
    total       = len(results)

    if ai_votes > total / 2:
        internal_verdict = "POSSIBLY_AI"
    elif human_votes > total / 2:
        internal_verdict = "LIKELY_HUMAN"
    else:
        internal_verdict = "UNCERTAIN"

    schema_label = _map_to_schema_label(internal_verdict)

    detail = {
        "votes":         f"{ai_votes} AI / {human_votes} Human / {total - ai_votes - human_votes} Uncertain (of {total})",
        "sources":       results,
        "local_signals": local.get("signals", {}),
        "apis_active":   [
            name for name, key in [
                ("HuggingFace", HF_API_KEY),
                ("Sapling",     SAPLING_API_KEY),
            ] if key
        ]
    }

    return schema_label, detail


# ================================================================
# MAIN ENTRY POINT — called by app.py and main_local.py
# ================================================================

def evaluate_assignment(file_path: str, student_id: str) -> Dict:
    """
    Evaluate a single submission file.
    Returns a dict whose field names match the MongoDB reports schema
    and the React frontend EvaluationResult type exactly.

    Always call reset_session_cache() before processing a new batch.
    """
    start = time.time()

    raw_text, ocr_conf = read_text(file_path)
    text = clean_text(raw_text)

    # ── Guard: empty or unreadable file ──────────────────────────
    if len(text.split()) < 5:
        return {
            "Student ID":               student_id,
            "OCR confidence":           format_score(ocr_conf, 1.0),
            "Plagiarism": {
                "Lexical":              "0.0 / 100",
                "Structural":           "0.0 / 100",
                "Research repository":  "0.0 %",
            },
            "Cross-student similarity": "No significant match",
            "Most similar student":     "N/A",
            "Academic score":           "0.0 / 10",
            "Plagiarism risk level":    "LOW",
            "AI prediction":            "UNCERTAIN",
            "Writing feedback":         "Could not extract readable text from this file.",
            "Final decision":           "REVIEW_REQUIRED",
            "Metadata": {
                "file":                Path(file_path).name,
                "processed_at":        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "processing_time_sec": round(time.time() - start, 3),
                "engine_version":      ENGINE_VERSION,
                "hybrid_mode":         False,
                "ai_detection_detail": {},
                "extraction_error":    True,
            }
        }

    # ── Extract real student identity from document header ────────
    # Uses raw_text (before clean_text) to preserve original casing
    student_id = _extract_student_id(raw_text, student_id)

    # ── Plagiarism signals ────────────────────────────────────────
    lex        = _lexical_entropy(text)
    structural = _structural_uniformity(text)
    suspicious = lex > LEXICAL_RISK or structural > STRUCTURAL_RISK

    repo_sim         = _repository_similarity(text) if suspicious else 0.0
    cross_sim, match = _cross_student_similarity(text, student_id)
    academic         = _academic_score(text)

    # ── AI detection ─────────────────────────────────────────────
    ai_schema_label, ai_detail = _ensemble_ai_detection(text)

    # ── Risk level ────────────────────────────────────────────────
    risk_score = max(lex, structural, repo_sim, cross_sim)

    risk = "LOW"
    if risk_score > HIGH_RISK_SCORE:
        risk = "HIGH"
    elif risk_score > MEDIUM_RISK_SCORE:
        risk = "MEDIUM"

    # Bump to MEDIUM if AI flagged but plagiarism is low
    if ai_schema_label == "AI" and risk == "LOW":
        risk = "MEDIUM"

    decision = "ACCEPT"
    if risk == "HIGH" or ai_schema_label == "AI":
        decision = "REVIEW_REQUIRED"

    cross_display = f"{cross_sim} %" if match else "No significant match"

    return {
        "Student ID":               student_id,
        "OCR confidence":           format_score(ocr_conf, 1.0),
        "Plagiarism": {
            "Lexical":              format_score(lex, 100),
            "Structural":           format_score(structural, 100),
            "Research repository":  f"{repo_sim} %",
        },
        "Cross-student similarity": cross_display,
        "Most similar student":     match or "N/A",
        "Academic score":           format_score(academic, 10),
        "Plagiarism risk level":    risk,
        "AI prediction":            ai_schema_label,
        "Writing feedback":         _writing_feedback(text),
        "Final decision":           decision,
        "Metadata": {
            "file":                Path(file_path).name,
            "processed_at":        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "processing_time_sec": round(time.time() - start, 3),
            "engine_version":      ENGINE_VERSION,
            "hybrid_mode":         suspicious,
            "ai_detection_detail": ai_detail,
        }
    }
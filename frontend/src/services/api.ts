// API Service Layer - connects to Flask backend at :8000
const BASE_URL = "http://localhost:8000/api";

// --- Types matching core_pipeline.py evaluate_assignment() output ---
export interface EvaluationResult {
  _id?: string;
  "Student ID": string;
  "OCR confidence": string;
  "Plagiarism": {
    Lexical: string;
    Structural: string;
    "Research repository": string;
  };
  "Cross-student similarity": string;
  "Most similar student": string;
  "Academic score": string;
  "Plagiarism risk level": "LOW" | "MEDIUM" | "HIGH";
  "AI prediction": "HUMAN" | "UNCERTAIN" | "AI";
  "Writing feedback": string;
  "Final decision": "ACCEPT" | "REVIEW_REQUIRED";
  Metadata: {
    file: string;
    processed_at: string;
    processing_time_sec: number;
    engine_version: string;
    hybrid_mode: boolean;
  };
}

export interface DashboardStats {
  total_submissions: number;
  accepted: number;
  review_required: number;
  high_plagiarism: number;
}

export interface EvaluationResponse {
  evaluation_id: string;
  status: "completed" | "pending" | "skipped";
  results: EvaluationResult[];
  skipped?: string[];
}

interface LoginPayload    { username: string; password: string; }
interface RegisterPayload { username: string; email: string; password: string; }

// ─────────────────────────────────────────────────────────────
// HELPERS
// ─────────────────────────────────────────────────────────────
const getToken = (): string => localStorage.getItem("token") ?? "";

const authHeaders = (): Record<string, string> => ({
  Authorization: `Bearer ${getToken()}`,
});

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      message = body.error ?? body.message ?? message;
    } catch {
      // ignore JSON parse failure
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

// ─────────────────────────────────────────────────────────────
// API METHODS
// ─────────────────────────────────────────────────────────────
export const api = {

  // ── AUTH ──────────────────────────────────────────────────
  login: async (payload: LoginPayload) => {
    const res = await fetch(`${BASE_URL}/auth/login`, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify(payload),
    });
    return handleResponse<{ token: string; user: { username: string; role: string } }>(res);
  },

  register: async (payload: RegisterPayload) => {
    const res = await fetch(`${BASE_URL}/auth/register`, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify(payload),
    });
    return handleResponse<{ token: string; user: { username: string; role: string } }>(res);
  },

  // ── DASHBOARD ─────────────────────────────────────────────
  getDashboardStats: async (): Promise<DashboardStats> => {
    const res = await fetch(`${BASE_URL}/dashboard/stats`, {
      headers: authHeaders(),
    });
    return handleResponse<DashboardStats>(res);
  },

  // ── EVALUATION ────────────────────────────────────────────
  uploadEvaluation: async (files: File[], mode: string): Promise<EvaluationResponse> => {
    const formData = new FormData();
    files.forEach(f => formData.append("files", f));   // "files" matches Flask getlist("files")
    formData.append("mode", mode);

    const endpoint = mode === "classroom" ? "evaluation/classroom" : "evaluation/local";
    const res = await fetch(`${BASE_URL}/${endpoint}`, {
      method:  "POST",
      headers: authHeaders(),                          // no Content-Type — browser sets multipart boundary
      body:    formData,
    });
    return handleResponse<EvaluationResponse>(res);
  },

  // ── REPORTS ───────────────────────────────────────────────
  getReports: async (): Promise<EvaluationResult[]> => {
    const res = await fetch(`${BASE_URL}/reports`, {
      headers: authHeaders(),
    });
    return handleResponse<EvaluationResult[]>(res);
  },

  getReportDetail: async (id: string): Promise<EvaluationResult> => {
    const res = await fetch(`${BASE_URL}/reports/${id}`, {
      headers: authHeaders(),
    });
    return handleResponse<EvaluationResult>(res);
  },

};

// ─────────────────────────────────────────────────────────────
// UTILITIES  (used by Reports.tsx, ReportDetail.tsx etc.)
// ─────────────────────────────────────────────────────────────

/** "6.09 / 100"  →  6.09    "45.3 %"  →  45.3 */
export const parseScore = (s: string): number =>
  parseFloat(s.split("/")[0].replace("%", "").trim());
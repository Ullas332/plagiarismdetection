// ============================================================
//  MongoDB Schema — Evaluation & Plagiarism Detection System
//  Database: evaluation_system
//  Collections: users, sessions, submissions, reports, results
// ============================================================
//
//  Document flow:
//
//    POST /api/evaluation/local
//         ↓
//    submissions  (one per uploaded file — tracks file on disk)
//         ↓  evaluate_assignment() runs
//    reports      (raw engine output — what the React frontend reads)
//    results      (normalized numeric scores — analytics only)
//
//  Relationships:
//    sessions._id (string)   →  submissions.session_id
//                            →  reports.session_id
//                            →  results.session_id
//    submissions._id (string)→  results.submission_id
//    reports._id (string)    →  results.report_id


// ─────────────────────────────────────────────────────────────
//  COLLECTION: users
// ─────────────────────────────────────────────────────────────
db.createCollection("users", {
  validator: {
    $jsonSchema: {
      bsonType: "object",
      required: ["username", "email", "password_hash", "token", "created_at"],
      properties: {
        _id:           { bsonType: "objectId" },
        username:      { bsonType: "string" },
        email:         { bsonType: "string" },
        password_hash: { bsonType: "string", description: "SHA-256 hex of password" },
        role:          { bsonType: "string", enum: ["faculty"] },
        token:         { bsonType: "string", description: "Session token stored on login" },
        created_at:    { bsonType: "date" }
      }
    }
  }
});

db.users.createIndex({ username: 1 }, { unique: true });
db.users.createIndex({ email:    1 }, { unique: true });
db.users.createIndex({ token:    1 });


// ─────────────────────────────────────────────────────────────
//  COLLECTION: sessions
//  One document per evaluation batch triggered by the frontend.
// ─────────────────────────────────────────────────────────────
db.createCollection("sessions", {
  validator: {
    $jsonSchema: {
      bsonType: "object",
      required: ["name", "source", "status", "created_at"],
      properties: {
        _id:          { bsonType: "objectId" },
        name:         { bsonType: "string",
                        description: "Auto-generated: 'Local 2026-02-17 14:30'" },
        source:       { bsonType: "string", enum: ["local", "classroom"] },
        status:       { bsonType: "string",
                        enum: ["active", "completed", "archived"] },
        created_at:   { bsonType: "date" },
        completed_at: { bsonType: "date" }
      }
    }
  }
});

db.sessions.createIndex({ created_at: -1 });
db.sessions.createIndex({ source: 1 });
db.sessions.createIndex({ status: 1 });


// ─────────────────────────────────────────────────────────────
//  COLLECTION: submissions
//  One document per uploaded file. Tracks lifecycle from upload
//  through evaluation. Created by POST /api/evaluation/local.
// ─────────────────────────────────────────────────────────────
db.createCollection("submissions", {
  validator: {
    $jsonSchema: {
      bsonType: "object",
      required: ["session_id", "source", "original_name", "stored_path", "status", "uploaded_at"],
      properties: {
        _id:  { bsonType: "objectId" },

        session_id:    { bsonType: "string",
                         description: "ObjectId of parent session (as string)" },
        source:        { bsonType: "string", enum: ["local", "classroom"] },

        // ── File ────────────────────────────────────────────────
        original_name: { bsonType: "string",
                         description: "Secure filename, e.g. doc1_mapreduce.txt" },
        stored_path:   { bsonType: "string",
                         description: "Absolute disk path" },
        size_bytes:    { bsonType: "int" },
        extension:     { bsonType: "string",
                         description: ".txt | .pdf | .docx | .png | .jpg" },

        // ── Evaluation identity ──────────────────────────────────
        student_id:    { bsonType: ["string", "null"],
                         description: "Assigned during eval, e.g. LOCAL_001" },
        report_id:     { bsonType: ["string", "null"],
                         description: "ObjectId of produced reports doc" },

        // ── Lifecycle ────────────────────────────────────────────
        status:        { bsonType: "string",
                         enum: ["pending", "processing", "evaluated", "error"] },
        error:         { bsonType: ["string", "null"] },

        // ── Timestamps ───────────────────────────────────────────
        uploaded_at:   { bsonType: "date" },
        evaluated_at:  { bsonType: ["date", "null"] }
      }
    }
  }
});

db.submissions.createIndex({ session_id: 1 });
db.submissions.createIndex({ status: 1 });
db.submissions.createIndex({ uploaded_at: -1 });
// One filename per session (prevents re-upload of same file)
db.submissions.createIndex(
  { session_id: 1, original_name: 1 },
  { unique: true, name: "unique_file_per_session" }
);


// ─────────────────────────────────────────────────────────────
//  COLLECTION: reports
//  Raw engine output — EXACTLY what core_pipeline.evaluate_assignment()
//  returns, with _id and session_id added.
//  This is what GET /api/reports and GET /api/reports/:id return.
//  Field names match the frontend EvaluationResult TypeScript type.
// ─────────────────────────────────────────────────────────────
db.createCollection("reports");   // No strict validator — raw engine shape varies slightly

// Sample document structure (informational):
// {
//   _id:                     ObjectId,
//   session_id:              "...",   ← internal, stripped before returning to frontend
//   created_at:              Date,    ← internal, stripped before returning to frontend
//   reviewer_note:           null,    ← internal
//   reviewer_decision:       null,    ← internal
//
//   "Student ID":            "LOCAL_001",
//   "OCR confidence":        "1.0 / 1.0",
//   "Plagiarism": {
//     "Lexical":             "6.09 / 100",
//     "Structural":          "67.96 / 100",
//     "Research repository": "0.0 %"
//   },
//   "Cross-student similarity": "No significant match",
//   "Most similar student":     "N/A",
//   "Academic score":           "2.84 / 10",
//   "Plagiarism risk level":    "HIGH",      // "LOW" | "MEDIUM" | "HIGH"
//   "AI prediction":            "HUMAN",     // "HUMAN" | "AI" | "UNCERTAIN"
//   "Writing feedback":         "...",
//   "Final decision":           "REVIEW_REQUIRED",  // "ACCEPT" | "REVIEW_REQUIRED"
//   "Metadata": {
//     "file":                "doc10_long_detailed.txt",
//     "processed_at":        "2026-02-15 13:53:22",
//     "processing_time_sec": 0.06,
//     "engine_version":      "1.0.0-hybrid",
//     "hybrid_mode":         true
//   }
// }

db.reports.createIndex({ "Student ID": 1 });
db.reports.createIndex({ session_id: 1 });
db.reports.createIndex({ "Plagiarism risk level": 1 });
db.reports.createIndex({ "Final decision": 1 });
db.reports.createIndex({ "Metadata.processed_at": -1 });


// ─────────────────────────────────────────────────────────────
//  COLLECTION: results
//  Normalized numeric version of reports — used ONLY for
//  analytics aggregations. All score strings parsed to floats.
//  NOT returned to the frontend directly.
// ─────────────────────────────────────────────────────────────
db.createCollection("results", {
  validator: {
    $jsonSchema: {
      bsonType: "object",
      required: ["student_id", "session_id", "plagiarism_risk_level", "final_decision"],
      properties: {
        _id:  { bsonType: "objectId" },

        // ── Identity ───────────────────────────────────────────
        student_id:     { bsonType: "string" },
        session_id:     { bsonType: "string" },
        submission_id:  { bsonType: ["string", "null"] },
        report_id:      { bsonType: ["string", "null"],
                          description: "Link back to reports._id" },
        source:         { bsonType: "string", enum: ["local", "classroom"] },

        // ── Numeric scores (all parsed from engine strings) ────
        ocr_confidence: { bsonType: "double", minimum: 0.0, maximum: 1.0 },

        plagiarism: {
          bsonType: "object",
          properties: {
            lexical:             { bsonType: "double", minimum: 0, maximum: 100 },
            structural:          { bsonType: "double", minimum: 0, maximum: 100 },
            research_repository: { bsonType: "double", minimum: 0, maximum: 100 }
          }
        },

        cross_student_similarity: { bsonType: "double", minimum: 0, maximum: 100 },
        most_similar_student:     { bsonType: "string" },
        academic_score:           { bsonType: "double", minimum: 0, maximum: 10 },

        // ── Risk & Decision ────────────────────────────────────
        plagiarism_risk_level: { bsonType: "string", enum: ["LOW", "MEDIUM", "HIGH"] },
        ai_prediction:         { bsonType: "string", enum: ["HUMAN", "AI", "UNCERTAIN"] },
        final_decision:        { bsonType: "string", enum: ["ACCEPT", "REVIEW_REQUIRED"] },

        // ── Reviewer overrides ─────────────────────────────────
        reviewer_note:     { bsonType: ["string", "null"] },

        // ── Lookup key for dedup ───────────────────────────────
        metadata_file:    { bsonType: "string" },

        created_at: { bsonType: "date" },
        updated_at: { bsonType: "date" }
      }
    }
  }
});

db.results.createIndex({ student_id: 1 });
db.results.createIndex({ session_id: 1 });
db.results.createIndex({ plagiarism_risk_level: 1 });
db.results.createIndex({ final_decision: 1 });
db.results.createIndex({ academic_score: 1 });
db.results.createIndex({ cross_student_similarity: -1 });
db.results.createIndex(
  { student_id: 1, session_id: 1, metadata_file: 1 },
  { unique: true, name: "unique_result" }
);
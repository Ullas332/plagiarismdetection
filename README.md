# Plagiarism Detection & Automated Evaluation System

An advanced automated evaluation system designed to review student assignments using hybrid (rule-based and ML-based) approaches. It identifies lexical plagiarism, evaluates structural/semantic similarities, estimates AI usage, and cross-checks against peer submissions and a knowledge repository.

---

## 🏗 System Architecture

The project is divided into three main components and a standalone CLI pipeline:

1. **Core ML Pipeline (`core_pipeline.py`)**  
   The evaluation engine uses `sentence-transformers/all-MiniLM-L6-v2` for generating embeddings. Analyzes incoming text against a local research repository, reference answer sheets, and previous student submissions.

2. **Backend API (`backend/`)**  
   A Python Flask REST API connected to a MongoDB database. It serves the frontend dashboard, manages evaluation sessions, and handles Google Classroom and Google Drive integration via OAuth 2.0.
   - Core file: `app.py`
   - Database schema details: `schema.js`

3. **Frontend Dashboard (`frontend/`)**  
   A modern web interface built with React, Vite, Tailwind CSS, and `shadcn/ui`. Provides users with clear dashboard metrics, risk levels, and specific plagiarism report breakdowns.

4. **Standalone CLI Evaluators (`main_local.py`, `main_classroom.py`)**  
   Command-line execution scripts for running evaluations entirely locally or by fetching via Google Classroom, without needing the web server running.

---

## ✨ Features

- **Multi-Level Plagiarism Checks**: 
  - **Lexical**: Word-frequency overlap.
  - **Structural/Semantic**: Variance in sentence structures.
  - **Cross-student**: Comparison against previously analyzed submissions in the same batch.
  - **Repository Matching**: Deep comparison against an internal `research_repository`.
- **AI writing detection & Feedback generation**: Uses heuristic evaluation metrics to estimate writing patterns and recommend feedback.
- **Google Workspace Integration**: Connects via OAuth to download "TURNED_IN" assignments from Google Classroom and parses Google Docs/Slides into evaluate-able models.
- **Standalone Apps**: Easily bundled into standalone `.exe` programs for faculty using Windows without deep technical setup.

---

## 🚀 Getting Started

### Prerequisites
- Python 3.9+ 
- Node.js 18+
- MongoDB instance (Local or Atlas)

### Backend Setup
1. Navigate to the `backend/` directory (or root if running CLI).
2. Install Python dependencies. *Dependencies include `Flask`, `Flask-CORS`, `pymongo`, `python-dotenv`, `sentence-transformers`, `google-api-python-client`, etc.*
   ```bash
   pip install -r requirements.txt
   ```
   *(Note: Ensure PyTorch and its related tooling are correctly installed for the sentence-transformer models).*
3. Create a `.env` file containing configuration (e.g., `MONGO_URI`, `PORT`).
4. Run the backend server:
   ```bash
   python app.py
   ```

### Frontend Setup
1. Navigate to the `frontend/` directory.
2. Install Node.js dependencies:
   ```bash
   npm install
   ```
3. Run the development server:
   ```bash
   npm run dev
   ```

### Local Evaluator (Standalone)
If you wish to build standalone executable binaries (`.exe`) to run evaluations without setting up Python environments for the end-user:
```bash
python build_evaluators.py
```
This builds `local_evaluator.exe` and `classroom_evaluator.exe` via PyInstaller into an output directory.

---

## 🗄️ Storage & Directories

- **MongoDB Collections**: `users`, `sessions`, `submissions`, `reports`, `results`
- **`local_submissions/`**: Directory where local assignment files should be placed before execution.
- **`classroom_submissions/`**: Download directory for files fetched from Google Drive.
- **`research_repository/`** & **`answer_sheets/`**: Text directories used as baselines for similarity checking.
- **`results/`**: Outputs local JSON dumps (e.g. `result_local.json`).

---

## 🔒 Google Credentials
For Classroom evaluation to work, you must place your Google OAuth credentials in `credentials/google_credentials.json`. The app triggers an automatic local browser flow for obtaining a user token on the first run.

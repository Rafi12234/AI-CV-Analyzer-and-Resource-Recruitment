# AI CV Analyzer & Resource Recruitment

A React + FastAPI module backed by your existing **MySQL database (cv_mapping_db)**. Create position profiles and their output fields, bulk-upload CVs, review documented candidate evidence, and export position-wise Excel files.

## Local setup (Windows)

Prerequisites: MySQL Server 8.0.16+ or 8.4, Python 3.11/3.12, Node.js 20.19+ (or 22.12+), and npm. MySQL Workbench is only the client; ensure the MySQL Server service is running.

1. Clone this repository. If you have already executed the supplied SQL script, do **not** recreate the database. For new installations, run `database/CV_Mapping_Database_Setup.sql` in MySQL Workbench.
2. Open PowerShell in the repository root:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1
   ```
   This creates the virtual environment, installs dependencies, asks for your local MySQL connection, verifies schema version 1.0.0, creates your first owner account if one does not already exist, generates a random application secret, and builds the frontend. There is no default password.
3. Edit `backend/.env`:
   ```dotenv
   GEMINI_API_KEY=key1,key2,key3
   GEMINI_MODEL=gemini-3.5-flash-lite
   GEMINI_PROJECT_ID=your-existing-google-project-id
   GEMINI_RPM=5
   GEMINI_TPM=60000
   GEMINI_RPD=50
   ```
   Set **actual** model availability and project quotas shown in Google AI Studio. The defaults are conservative examples, not guaranteed provider quotas. Keep all credentials in the same authorized project for this deployment. The scheduler will not treat each key as an independent quota. Free-tier daily limits may mean a large batch takes multiple days. Never commit the .env file.
4. Run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```
5. Open **http://127.0.0.1:8000** and sign in with your owner email/password.

### Windows Application Control / prebuilt frontend

If Windows refuses to load Rollup's native `.node` extension or another frontend build binary, do not turn off security controls. Use the verified frontend build from the repository's [GitHub Actions](https://github.com/Rafi12234/AI-CV-Analyzer-and-Resource-Recruitment/actions) run matching your checked-out commit. Download the artifact named `cv-mapping-frontend` (sign in to GitHub), then extract its contents directly into `frontend/dist`. Check that `frontend/dist/index.html` and `frontend/dist/assets/` exist. No local npm install or build is required when using these static files. For a fresh install, run `powershell -ExecutionPolicy Bypass -File .\setup.ps1 -BackendOnly` before extracting; if your existing setup already verified the database and created the owner, skip setup and launch with `start.ps1`. Node.js is not required on the prebuilt-only path. Backend native dependencies may still require administrator-approved installation on a managed Windows machine.

For development, run the backend and Vite in separate terminals (after setup):
```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
```powershell
cd frontend
npm run dev
```
Open http://127.0.0.1:5173. Rebuild with `npm run build` after frontend changes for single-origin serving.

Linux/macOS: use `python -m venv backend/.venv`, `backend/.venv/bin/pip install -r backend/requirements.txt`, run `python -m app.setup_local` from backend with the venv active, then `npm ci && npm run build` in frontend. Launch Uvicorn from backend using the venv.

## Workflow

1. **Positions**: create a job's requirements and custom output fields. The initial editable field suggestions include name, phone, email, education, experience and skills. Add or remove fields without changing the database schema. Editing a position publishes a new version.
2. **Upload CVs**: select positions, upload up to 500 PDF/DOCX files, choose document classification and affirm authorization. The file hash prevents duplicate work within the batch.
3. **Processing & results**: worker automatically claims persisted jobs, extracts local text (optional Tesseract OCR for scans), requests structured Gemini evidence for selected positions, validates fields and source quotes, and saves all position comparisons.
4. **Review**: review all CVs, including unclear or unassessed ones. Review each field/criterion with document evidence and correct information. The system does not automatically hire, reject, or conceal applicants.
5. **Excel**: download the selected position or entire batch with dynamic columns. Choose whether to include pending reviews. A full export including pending data also has an all-uploaded-CVs sheet.

## Data and scheduling

- SQLAlchemy Core + PyMySQL, pooled/pre-ping connections and parameterized queries, directly using your preinstalled SQL schema and views. Prisma Client Python is archived/unmaintained; SQLAlchemy is the maintained native Python alternative.
- Worker is started within FastAPI by default; browser closure does not interrupt jobs. Database leases and atomic commits prevent late/stale writes; unfinished jobs are recoverable after a backend restart. One active worker/request is the default. For a separate process, set `WORKER_ENABLED=false` in the API environment, run `python -m app.worker` separately.
- All configured keys share project quotas. Under lock the scheduler checks request/token estimates and daily usage, excludes disabled/cooling credentials, chooses eligible healthy keys by error/latency/idle time, and retries transient failures with backoff. HTTP 429 pauses the project; it never switches keys to evade quotas. Invalid credentials are disabled; exhausted jobs can be manually retried from the batch page. Missing keys cause jobs to wait. Restart after altering credentials. Actual rate availability and latency vary; no guarantee of zero delay.
- Gemini's free service is for fully synthetic or truly anonymized, non-confidential testing. Do not upload identifiable real CVs or proprietary client data in free mode. API terms: https://ai.google.dev/gemini-api/terms. Rate limits: https://ai.google.dev/gemini-api/docs/rate-limits. For real CV processing, use an approved paid service, verify privacy/retention/consent, and then configure `GEMINI_SERVICE_TIER=paid_approved` and `REAL_CV_PROCESSING_APPROVED=true`. Contact details are extracted locally and redacted from AI requests when detected; local contact extraction is heuristic and reviewable.
- The original documents are kept in private `backend/storage`; MySQL holds metadata, extraction cache, job and mapping state. Use persistent storage and encrypted backups; archive or purge under an authorized retention workflow. Keep production database credentials least-privileged, enable TLS and secure cookies, restrict upload/request size at the reverse proxy, configure APP_ORIGINS, and add distributed login rate limiting. Local setup does not provide internet-facing production hardening by itself.
- For scanned PDFs, install Tesseract and its English traineddata. If the scan cannot be read, the file is marked failed rather than fabricating a result. Encrypted PDFs are not accepted. A CV or position configuration too large for configured limits fails safely; adjust actual quota settings or reduce the document.
- No API secrets, user password, real data, or example owner credentials are tracked in Git. Data-specific validation is necessary before deployment.

## Verification
```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q
```
The test suite covers document parsing, structured evidence validation, credentials/cooldown selection, response error handling, field types, session tokens and Excel exports. In a disposable MySQL database, opt into the integration test with `RUN_MYSQL_TESTS=1`; never run the test against a production or populated database. The test uses a mocked Gemini response and the real schema.

API docs: http://127.0.0.1:8000/docs. Health endpoint: /api/health.
